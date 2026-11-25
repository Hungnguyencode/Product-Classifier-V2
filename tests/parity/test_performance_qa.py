import base64
import hashlib
import json
import subprocess
import sys
import zlib
from contextlib import nullcontext
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
from urllib.parse import urlsplit

import pytest
from PIL import Image

from product_classifier import production_media
from product_classifier.classifier import image_key
from product_classifier.production import ProductionBackend
from product_classifier.profile_v2 import ExecutionProfile, summarize
from product_classifier.runtime_v2 import QwenV2Adapter, Runtime
from tests.parity.test_engine_v2 import helpers, model, verdict
from tests.parity.test_production_backend import ADMIN, OfflineKaggle
from verification.c04.benchmark import failure_report, initialize_cuda_stats
from verification.c06 import benchmark, build_notebook
from verification.c06.corpus import CASE_NAMES, freeze, make_smoke, product


def test_cuda_allocator_and_exception_diagnostics():
    calls = Mock()
    torch = SimpleNamespace(empty=calls.empty, cuda=calls)
    initialize_cuda_stats(torch, (0, 2))
    assert [(call[0], call.args, call.kwargs) for call in calls.mock_calls] == [
        ("empty", (1,), {"device": "cuda:0"}), ("synchronize", (0,), {}),
        ("reset_peak_memory_stats", (0,), {}), ("empty", (1,), {"device": "cuda:2"}),
        ("synchronize", (2,), {}), ("reset_peak_memory_stats", (2,), {}),
    ]
    try:
        raise RuntimeError("allocator detail")
    except RuntimeError as exc:
        report = failure_report("v2-dual", exc)
    assert report["error_message"] == "allocator detail"
    assert "Traceback" in report["traceback"] and "RuntimeError: allocator detail" in report["traceback"]


def test_profile_overlap_and_idle_time():
    profile = ExecutionProfile()
    for stage, start, end, fields in [
        ("processing", 0, 10, {}), ("worker_row", 1, 8, {"cuda_index": 0}),
        ("qwen_generate", 2, 6, {"cuda_index": 0}), ("qwen_generate", 4, 7, {"cuda_index": 1}),
        ("qwen_generate", 7, 9, {"cuda_index": 1}),
    ]:
        profile.mark(stage, profile.origin + start * 10**9, profile.origin + end * 10**9, **fields)
    report = summarize(profile.events(), (0, 1))
    assert report["max_concurrent_qwen_calls"] == 2
    assert report["qwen_overlap_seconds"] == 2
    assert report["qwen_worker_activity"][0]["worker_row"]["idle_seconds"] == 3
    assert report["qwen_worker_activity"][1]["qwen_generate"] == {
        "busy_seconds": 5, "idle_seconds": 5, "longest_idle_seconds": 4,
    }


def test_qwen_adapter_profiles_each_phase_without_changing_generation():
    class Inputs(dict):
        def to(self, device):
            assert device == "cuda:1"
            return self

    class Generated:
        def __getitem__(self, parts):
            assert parts == (slice(None), slice(5, None))
            return "generated tail"

    processor = SimpleNamespace(apply_chat_template=Mock(return_value=Inputs(input_ids=SimpleNamespace(shape=(1, 5)))),
                                tokenizer=SimpleNamespace(eos_token_id=10), batch_decode=Mock(return_value=[verdict()]))
    qwen = QwenV2Adapter(processor, SimpleNamespace(generate=Mock(return_value=Generated())),
                         SimpleNamespace(cuda=SimpleNamespace(device=lambda _: nullcontext()),
                                         inference_mode=nullcontext), 1)
    qwen.profile = ExecutionProfile()
    assert qwen.generate(Image.new("RGB", (80, 60)), "synthetic context", image_limit=40) == verdict()
    assert [event["stage"] for event in qwen.profile.events()] == [
        "qwen_resize", "qwen_template", "qwen_transfer", "qwen_model", "qwen_decode",
    ]
    (messages,) = processor.apply_chat_template.call_args.args
    assert messages[1]["content"][0]["image"].size == (40, 30)
    assert qwen.model.generate.call_args.kwargs["do_sample"] is False
    processor.batch_decode.assert_called_once_with(
        "generated tail", skip_special_tokens=True, clean_up_tokenization_spaces=False,
    )


def test_unique_synthetic_corpus_and_media_routes(tmp_path):
    path = tmp_path / "snapshot.json"
    freeze(path, 72)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    rows, loader = benchmark.workload(path, digest)
    assert len(rows) == 72 and all(sum(row["title"].startswith(case + " ") for row in rows) == 8
                                   for case in CASE_NAMES)
    media = [loader.load_row(index, row) for index, row in enumerate(rows)
             if not row["title"].startswith("multipage ")]
    images = [image_key(artwork["image"]) for item in media for artwork in item["artworks"]]
    assert len(images) == len(set(images)) == 56
    assert len(media[3]["artworks"]) == 2
    assert media[4]["artworks"][0]["source"] == "thumbnail" and media[4]["errors"]
    assert media[5]["errors"] and media[5]["artworks"] == []
    assert media[7]["errors"] == media[7]["artworks"] == []
    stored = json.loads(path.read_bytes())
    pdfs = [base64.b64decode(content) for content, mime in stored["assets"].values() if mime == "application/pdf"]
    assert len(pdfs) == 8 and len(set(pdfs)) == 8
    assert all(data.startswith(b"%PDF-") and b"/Count 2" in data for data in pdfs)
    with pytest.raises(ValueError, match="snapshot changed"):
        benchmark.workload(path, "0000")


@pytest.mark.parametrize("arm,qwen,clip", [
    ("single", (0,), "cpu"), ("dual", (0, 1), "cpu"), ("hybrid", (0,), "cuda:1"),
])
def test_benchmark_arm_measures_real_dispatch_with_stubs(tmp_path, monkeypatch, arm, qwen, clip):
    def load_row(index, row):
        if index == 2:
            return {"artworks": [], "errors": ["synthetic"]}
        return {"artworks": [{"image": Image.new("RGB", (8, 8), (index, 90, 0)), "source": "design"}],
                "errors": []}

    def classify(image, *_args, **_kwargs):
        if image.getpixel((0, 0))[0] == 1:
            raise RuntimeError("stub inference failed")
        return verdict()

    def runtime(config):
        assert (config.qwen_devices, config.clip_device) == (qwen, clip)
        assert config.rapidocr_device == config.yunet_device == "cpu"
        return Runtime(tuple(model(classify) for _ in qwen), helpers(), qwen, None)

    monkeypatch.setitem(sys.modules, "torch", SimpleNamespace(
        empty=Mock(), __version__="fixture", version=SimpleNamespace(cuda="fixture"),
        get_num_threads=lambda: 3, get_num_interop_threads=lambda: 2,
        cuda=SimpleNamespace(device_count=lambda: 2, get_device_name=lambda _: "Tesla T4",
                             get_device_properties=lambda idx: SimpleNamespace(uuid=str(idx)),
                             synchronize=Mock(), reset_peak_memory_stats=Mock(),
                             max_memory_allocated=lambda _: 10, max_memory_reserved=lambda _: 20),
    ))
    monkeypatch.setitem(sys.modules, "cv2", SimpleNamespace(getNumThreads=lambda: 1))
    monkeypatch.setitem(sys.modules, "resource", SimpleNamespace(
        RUSAGE_SELF=0, getrusage=lambda _: SimpleNamespace(ru_maxrss=4096, ru_nvcsw=0, ru_nivcsw=0),
    ))
    monkeypatch.setattr(benchmark.os, "sched_getaffinity", lambda _: {0, 1}, raising=False)
    monkeypatch.setattr(benchmark, "runtime_versions", lambda: {"torch": "fixture"})
    monkeypatch.setattr(benchmark, "gpu_samples", lambda *_: None)
    monkeypatch.setattr(benchmark, "load_runtime", runtime)
    monkeypatch.setattr(benchmark, "workload", lambda *_: (
        [product(index, "stub") for index in range(3)], SimpleNamespace(load_row=load_row),
    ))
    profile = ExecutionProfile()
    report = benchmark.arm_run(arm, tmp_path / "snapshot", tmp_path, tmp_path, "hash", profile, [])
    assert report["counts"] == {"PER": 0, "FIX": 1, "failed": 2}
    assert report["peak_rss_bytes"] == 4096 * 1024
    assert report["execution"]["feature_cache_size"] == report["execution"]["classification_cache_size"] == 0
    assert len(report["processing_devices"]) == (1 if arm == "single" else 2)
    stages = report["profile"]["stages"]
    assert stages["media"]["calls"] == stages["worker_row"]["calls"] == stages["checkpoint"]["calls"] == 3
    assert stages["helper_lock_wait"]["calls"] == stages["qwen_generate"]["calls"] == 2
    assert sum(report["profile"]["qwen_worker_activity"][index]["qwen_generate"]["busy_seconds"]
               for index in qwen) > 0
    error = next(item for item in profile.events() if "error_message" in item)
    assert error["row_index"] == 1 and "RuntimeError: stub inference failed" in error["traceback"]


def test_comparison_checks_all_public_fields_and_controls():
    controls = dict(input_sha256="check", scope="synthetic", model_revisions={}, policy={}, packages={},
                    platform={}, cpu_thread_config={})
    record = {"row_index": 0, "classification": "FIX", "status": "completed", "confidence": 0.9, "errors": []}
    run = dict(controls, status="completed", rows=[record])
    report = benchmark.compare({"single": run, "dual": run, "hybrid": dict(run, rows=[
        dict(record, errors=["CLIP_ERROR"], confidence=0.8),
    ])})
    assert report["status"] == "completed" and not report["all_records_identical"]
    assert report["parity"]["dual"] == []
    assert report["parity"]["hybrid"][0]["differing_fields"] == ["confidence", "errors"]
    assert benchmark.compare({"single": run, "dual": run, "hybrid": dict(run, input_sha256="other")})[
        "control_differences"]["hybrid"] == ["input_sha256"]
    with pytest.raises(RuntimeError, match="index"):
        benchmark.validate_results([{}], [dict(record, row_index=1)])


def test_benchmark_rejects_wrong_host_before_provisioning(tmp_path, monkeypatch):
    install = Mock()
    monkeypatch.setattr(benchmark, "install_pins", install)
    monkeypatch.setattr(benchmark, "check_host", lambda: [{"name": "Tesla T4"}])
    report = benchmark.run(tmp_path, 72)
    assert report["status"] == "failed" and report["stage"] == "check_host"
    assert "Select the dual T4" in report["traceback"]
    assert json.loads((tmp_path / "comparison.json").read_bytes()) == report
    install.assert_not_called()


def test_notebook_is_reproducible_and_standalone(tmp_path):
    built = build_notebook.notebook_bytes()
    assert built == build_notebook.OUT.read_bytes()
    namespace = {}
    for cell in json.loads(built)["cells"]:
        if cell["cell_type"] == "code":
            exec(compile("".join(cell["source"]), cell["id"], "exec"), namespace)
    assert namespace["RUN_GPU"] is False and "subprocess" not in namespace
    files = json.loads(zlib.decompress(base64.b64decode(namespace["BUNDLE"])))
    assert set(files) == set(build_notebook.source_bundle())
    assert all(path.endswith(".py") and "legacy/" not in path for path in files)
    for relative, source in files.items():
        target = tmp_path / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(source.encode())
    command = [sys.executable, "-X", "utf8", "-m", "verification.c06.benchmark", "--help"]
    assert "make-smoke" in subprocess.run(command, capture_output=True, text=True, cwd=tmp_path, check=True).stdout


def test_generated_c05_smoke_conserves_rows_across_resume(tmp_path, monkeypatch):
    host = "media.example.test"
    source = make_smoke(tmp_path / "smoke", f"https://{host}/test/")
    cli = OfflineKaggle(tmp_path, monkeypatch)
    cli.scope = "COMPLETE"
    monkeypatch.setattr(production_media.ApprovedMedia, "fetch", lambda _, url: (
        (source.parent / "media" / Path(urlsplit(url).path).name).read_bytes(), "image/png",
    ))
    backend = ProductionBackend(tmp_path / "job", replace(ADMIN, media_hosts=(host,), qwen_devices=(0,)), cli=cli)
    assert backend.prepare_file(source)["row_count"] == 6
    backend.submit(max_rows=2)
    assert "product_classifier/profile_v2.py" in cli.payloads[0]["files"]
    backend.poll()
    partial = backend.fetch_results()["result"]
    assert partial["processed"] == 2 and partial["pending"] == 4
    backend.resume()
    assert cli.payloads[1]["job"]["resume_from"]["checkpoint_sha256"] == partial["checkpoint_sha256"]
    backend.poll()
    final = backend.fetch_results()["result"]
    assert final["engine_job_id"] == partial["engine_job_id"]
    assert final["processed"] == 6 and final["pending"] == 0 and final["counts"]["failed"] == 1
    rows = backend.results()
    assert [row["row_index"] for row in rows] == list(range(6))
    assert rows[4]["source_used"] == "thumbnail" and rows[5]["classification"] is None
    assert backend.export(tmp_path / "exports").processed == 6
