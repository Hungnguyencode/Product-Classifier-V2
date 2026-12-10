"""Ephemeral Modal app for the A/B benchmark (NOT the production app, never deployed).

Reuses the production worker image and the existing weights Volume. HF/Transformers run offline, so a missing
weight raises an error instead of downloading. One container runs every arm on identical frozen media, which arrives
in small chunks through a temporary Queue.
"""

import gc
import hashlib
import json
import os
import subprocess
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import modal

from product_classifier import modal_app_entry as entry

TIMEOUT_MIN = int(os.environ.get("PC_BENCH_TIMEOUT_MIN", "20"))
GPU = os.environ.get("PC_BENCH_GPU", "T4")
STARTUP_S = int(os.environ.get("PC_BENCH_STARTUP_S", "600"))  # Billed too: part of the worst-case cost.
# (request, hard limit). Without a limit Modal bills CPU/RAM bursts and the worst-case price is unbounded.
# Earlier benchmarks peaked near 13.6 GiB process RSS, so the hard limit must sit well above that.
CPU_CORES, MEMORY_MIB = (2.0, 4.0), (8192, 24576)
CACHE = Path("/c05-models")
_HERE = Path(__file__).resolve().parent
image = (entry.image
         .env({"HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1"})
         .add_local_file(_HERE / "arms.py", "/root/verification/perf/arms.py")
         .add_local_file(_HERE / "bench_io.py", "/root/verification/perf/bench_io.py")
         .add_local_file(_HERE / "metrics.py", "/root/verification/perf/metrics.py"))  # Namespace packages: no __init__.
app = modal.App(f"{entry.NAME}-bench")


def _rss_mib():
    try:
        line = next(l for l in Path("/proc/self/status").read_text().splitlines() if l.startswith("VmRSS:"))
        return int(line.split()[1]) / 1024
    except (OSError, StopIteration, ValueError):
        return None


def _sampler(stop, samples, start):
    while not stop.is_set():
        try:
            out = subprocess.run(["nvidia-smi", "--query-gpu=utilization.gpu,memory.used", "--format=csv,noheader,nounits"],
                                 capture_output=True, text=True, timeout=5, check=True).stdout.split(",")
            samples.append({"seconds": time.perf_counter() - start, "utilization_pct": int(out[0]),
                            "device_memory_mib": int(out[1]), "rss_mib": _rss_mib()})
        except Exception:
            return
        stop.wait(1)


def _require_cached_weights():
    from product_classifier.runtime_v2 import CLIP_REV, OCR_FILES, QWEN_REV

    hub = CACHE / "hf" / "hub"
    missing = [name for name, rev in (("models--Qwen--Qwen3.5-4B", QWEN_REV), ("models--openai--clip-vit-base-patch32", CLIP_REV))
               if not (hub / name / "snapshots" / rev).is_dir()]
    missing += [name for name, _ in OCR_FILES.values() if not (CACHE / "helpers" / name).is_file()]
    if missing:
        raise RuntimeError("Weights are not in the Volume (no download is attempted): " + ", ".join(missing))


@app.function(image=image, gpu=GPU, cpu=CPU_CORES, memory=MEMORY_MIB, timeout=TIMEOUT_MIN * 60, startup_timeout=STARTUP_S,
              retries=0, max_containers=1, min_containers=0, scaledown_window=2, single_use_containers=True,
              volumes={CACHE.as_posix(): entry.cache})
def bench(media, plan: dict, progress=None) -> str:
    """``media``: Queue holding the chunks of plan["manifest"].

    plan = {"rows", "manifest", "snapshot_sha256", "setup": "sequential"|"parallel", "arms": [{"name", "kind": v2|fast, "batch_size", "batch_wait_ms",
    "max_new_tokens", "clip_gpu", "router": "off"|"shadow", "cache_from": name, "system_prompt"}],
    "warmup_rows"}. ``progress`` (a Queue) receives each finished arm, so a cancelled run keeps them."""
    import resource
    import torch
    from product_classifier.fast_v2 import batching
    from product_classifier.fast_v2.batching import TOKEN_STATS, BatchedQwenV2Adapter, reset_token_stats
    from product_classifier.fast_v2.classifier import FastClassifierV2
    from product_classifier.fast_v2.router import RouterConfig
    from product_classifier.runtime_v2 import MODEL_REVISIONS, Runtime, RuntimeConfig, load_helpers, load_runtime
    from product_classifier.fast_v2.precision import linear_attention_backend
    from verification.perf.arms import run_arm
    from verification.perf.bench_io import Recorder, receive_media

    began = time.perf_counter()
    _require_cached_weights()
    sha, rows = plan["snapshot_sha256"], plan["rows"]
    arriving = ThreadPoolExecutor(1)  # Assembled while the models load.
    media_assets = arriving.submit(receive_media, media, plan["manifest"])
    assets = {}

    def fetch(alias):
        if alias not in assets:
            raise FileNotFoundError("Frozen media missing")
        return assets[alias]

    work = Path(tempfile.mkdtemp(prefix="pc-bench-"))
    job = {"qwen_devices": [0], "input_sha256": sha, "resume_runtime": None}
    config = RuntimeConfig(str(work / "models"), (0,), allow_single_fallback=False)
    timings = {"container_entry_to_function": time.perf_counter() - began}
    tick = time.perf_counter()
    if plan["setup"] == "parallel":
        from product_classifier.fast_v2.setup import fast_load
        deps, runtime = fast_load(work, job, config, helper_cache=CACHE / "helpers", timings=timings,
                                  precision=plan.get("precision", "nf4"))
    else:  # Production sequential order, every stage timed (weight hash verification included).
        from contextlib import contextmanager
        from product_classifier import runtime_v2
        from product_classifier.production_worker import prepare_runtime

        @contextmanager
        def stage(name):
            t = time.perf_counter()
            try:
                yield
            finally:
                timings[name] = timings.get(name, 0.0) + time.perf_counter() - t

        with stage("prepare_total"):
            deps = prepare_runtime(work, job, helper_cache=CACHE / "helpers", verify_hf_cache=True, stage=stage)
        original_qwen, original_helpers = runtime_v2._load_qwen, runtime_v2.load_helpers

        def timed(name, function):
            def wrapper(*a, **k):
                with stage(name):
                    return function(*a, **k)
            return wrapper

        runtime_v2._load_qwen, runtime_v2.load_helpers = timed("qwen_load", original_qwen), timed("helpers_load", original_helpers)
        try:
            runtime = load_runtime(config)
        finally:
            runtime_v2._load_qwen, runtime_v2.load_helpers = original_qwen, original_helpers
    timings["setup_total"] = time.perf_counter() - tick
    assets.update(media_assets.result())
    arriving.shutdown()
    timings["media_ready_after_start"] = time.perf_counter() - began
    factory = lambda _config: runtime
    gpu_helpers = None
    run_arm("v2", rows[:1], fetch, factory, work / "warm", dataset_sha=sha)  # Untimed CUDA/kernel warm-up.

    def arm_setup(spec, helpers):
        workers = runtime.workers
        if spec.get("system_prompt"):  # Policy A/B: same weights, only the prompt differs.
            from copy import copy

            workers = tuple(copy(worker) for worker in workers)
            for worker in workers:
                worker.system_prompt = spec["system_prompt"]
        options = {k: spec[k] for k in ("batch_size", "batch_wait_ms", "max_new_tokens", "arrival_wait_ms",
                                        "classify_threads", "precision") if k in spec}
        options.pop("batch_size", None)
        if spec.get("router") == "shadow":
            options["router"] = RouterConfig(mode="shadow")
        return Runtime(workers, helpers, runtime.devices), options

    # Full batches with every distinct prompt before anything is timed, so no arm pays the kernel compile alone.
    warmed = set()
    for spec in plan["arms"] if plan.get("warmup_rows") else []:
        if spec.get("system_prompt") not in warmed:
            warmed.add(spec.get("system_prompt"))
            arm_runtime, options = arm_setup(spec, runtime.helpers)
            tick = time.perf_counter()
            run_arm(spec["kind"], rows[:plan["warmup_rows"]], fetch, lambda _c, r=arm_runtime: r,
                    work / f"warm-{len(warmed)}", dataset_sha=sha, batch_size=spec.get("batch_size", 8),
                    fast_options=options)
            timings[f"warmup_{len(warmed)}"] = time.perf_counter() - tick

    reports, caches = {}, {}
    recorder = Recorder(batching, BatchedQwenV2Adapter, FastClassifierV2).__enter__()  # Container dies after.
    for spec in plan["arms"]:
        name, kind = spec["name"], spec["kind"]
        helpers = runtime.helpers
        if spec.get("clip_gpu"):
            if gpu_helpers is None:
                gpu_helpers = load_helpers(RuntimeConfig(str(work / "models"), (0,), clip_device="cuda:0"), torch)
            helpers = gpu_helpers
        arm_runtime, options = arm_setup(spec, helpers)
        cache = caches.get(spec.get("cache_from"))
        usage = resource.getrusage(resource.RUSAGE_SELF)
        reset_token_stats()
        recorder.take()  # Drop warm-up outputs.
        torch.cuda.reset_peak_memory_stats(0)
        report = run_arm(kind, rows, fetch, lambda _c, r=arm_runtime: r, work / name, dataset_sha=sha,
                         batch_size=spec.get("batch_size", 8), sample_gpu=_sampler,
                         fast_options=options, cache_path=cache)
        after = resource.getrusage(resource.RUSAGE_SELF)
        used = getattr(arm_runtime.workers[0], "system_prompt", None)  # Evidence of what this arm really ran.
        forced = getattr(arm_runtime.workers[0], "forced_start", None)
        report.update(prompt_sha256=hashlib.sha256(used.encode()).hexdigest() if used else None,
                      response_prefix=forced() if forced else "", records=recorder.take(),
                      spec={k: v for k, v in spec.items() if k != "system_prompt"}, tokens=dict(TOKEN_STATS), cpu_seconds=(after.ru_utime + after.ru_stime) - (usage.ru_utime + usage.ru_stime),
                      peak_rss_mib=after.ru_maxrss / 1024,
                      vram_peak_bytes={"allocated": torch.cuda.max_memory_allocated(0), "reserved": torch.cuda.max_memory_reserved(0)})
        caches[name] = str(work / name / "fast" / "features.sqlite3") if kind == "fast" else None
        reports[name] = report
        if progress is not None:
            progress.put(json.dumps({"input_sha256": sha, "timings": timings, "name": name, "report": report,
                                     "container_seconds": time.perf_counter() - began,
                                     "gpu": torch.cuda.get_device_name(0)}, default=str))
        gc.collect()
        torch.cuda.empty_cache()
    def cgroup(name):  # The container's real memory limit/peak (cgroup v2, then v1), not ru_maxrss.
        for base in ("/sys/fs/cgroup/", "/sys/fs/cgroup/memory/"):
            for file in (name, {"memory.max": "memory.limit_in_bytes", "memory.peak": "memory.max_usage_in_bytes"}[name]):
                try:
                    return (Path(base) / file).read_text().strip()
                except OSError:
                    continue
        return "unavailable"

    return json.dumps({"cgroup_memory_max": cgroup("memory.max"), "cgroup_memory_peak": cgroup("memory.peak"),
                       "input_sha256": sha, "timings": timings, "container_seconds": time.perf_counter() - began,
                       "gpu": torch.cuda.get_device_name(0), "packages": deps,
                       "linear_attention": linear_attention_backend(), "model_revisions": MODEL_REVISIONS,
                       "arms": reports}, default=str)
