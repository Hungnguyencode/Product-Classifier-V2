"""The paid function's own code, run locally: chunked media in, one progress item per arm, records and prefix out."""
import importlib
import json
import sys
from contextlib import nullcontext
from types import ModuleType, SimpleNamespace

from product_classifier.runtime_v2 import QwenV2Adapter, Runtime
from verification.perf import arms, bench_io

from .test_bench_io import Queue, entry


class Progress(list):
    put = list.append


def stub(name, **attributes):
    module = ModuleType(name)
    module.__dict__.update(attributes)
    return module


def test_bench_function_runs_every_arm_on_the_queued_media(tmp_path, monkeypatch):
    app = importlib.import_module("verification.perf.modal_bench_app")
    cuda = SimpleNamespace(reset_peak_memory_stats=lambda _i: None, max_memory_allocated=lambda _i: 1,
                           max_memory_reserved=lambda _i: 2, empty_cache=lambda: None,
                           get_device_name=lambda _i: "stub", device=lambda _d: nullcontext())
    usage = SimpleNamespace(ru_utime=1.0, ru_stime=1.0, ru_maxrss=2048)
    runtime = Runtime((QwenV2Adapter("processor", "model", SimpleNamespace(cuda=cuda), 0),), "helpers", (0,))
    seen = []

    def run_arm(kind, rows, fetch, factory, work, **kwargs):
        seen.append((work.name, len(rows), fetch("https://example.invalid/a")[0]))
        worker = factory(None).workers[0]
        return {"rows": [], "seconds": 1.0, "prompt": worker.system_prompt}

    monkeypatch.setitem(sys.modules, "torch", stub("torch", cuda=cuda))
    monkeypatch.setitem(sys.modules, "resource", stub("resource", RUSAGE_SELF=0, getrusage=lambda _w: usage))
    monkeypatch.setitem(sys.modules, "product_classifier.fast_v2.setup",
                        stub("product_classifier.fast_v2.setup", fast_load=lambda *a, **k: ({"torch": "x"}, runtime)))
    monkeypatch.setattr(arms, "run_arm", run_arm)
    monkeypatch.setattr(app, "_require_cached_weights", lambda: None)
    queue = Queue()
    manifest = bench_io.send_media(queue, [entry("https://example.invalid/a", b"pixels" * 100)])
    packaged = QwenV2Adapter.system_prompt
    plan = {"setup": "parallel", "precision": "bf16", "warmup_rows": 1, "rows": [{"title": "t"}] * 3,
            "manifest": manifest, "snapshot_sha256": "a" * 64,
            "arms": [{"name": "rc26", "kind": "fast", "batch_size": 12, "system_prompt": "the old prompt"},
                     {"name": "rc27", "kind": "fast", "batch_size": 12, "system_prompt": packaged}]}
    progress = Progress()
    result = json.loads(app.bench.local(queue, plan, progress))
    assert [name for name, _, _ in seen] == ["warm", "warm-1", "warm-2", "rc26", "rc27"]
    assert all(data == b"pixels" * 100 for _, _, data in seen)
    saved = [json.loads(item) for item in progress]
    assert [item["name"] for item in saved] == ["rc26", "rc27"] and {item["input_sha256"] for item in saved} == {"a" * 64}
    reports = result["arms"]
    assert reports["rc26"]["response_prefix"] == "" and reports["rc27"]["response_prefix"] == '{"classification":"'
    assert reports["rc27"]["records"] == [] and reports["rc27"]["peak_rss_mib"] == 2.0
