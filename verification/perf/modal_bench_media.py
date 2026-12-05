"""Ephemeral Modal T4 run for the media-scheduling and first-pass benchmarks (never deployed).

    python -m verification.perf.modal_bench_media PAYLOAD.json OUT.json --mode media|tokens \
        --usd-per-hour 0.80 --budget-usd 0.21 --timeout-minutes 16
Payload: {"rows": [...], "hosts": [...]}. Weights come from the existing Volume; HF is offline (no download).
"""

import argparse
import hashlib
import importlib
import json
import os
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import modal

from verification.perf.modal_bench_app import CACHE, _HERE, _require_cached_weights, _sampler, entry
from verification.perf.modal_bench_app import image as base_image

TIMEOUT_MIN = int(os.environ.get("PC_BENCH_TIMEOUT_MIN", "16"))
image = base_image.add_local_file(_HERE / "media_bench.py", "/root/verification/perf/media_bench.py")
app = modal.App(f"{entry.NAME}-bench-media")


def _cgroup(name):
    for base, alt in (("/sys/fs/cgroup/", name), ("/sys/fs/cgroup/memory/", {"memory.max": "memory.limit_in_bytes",
                                                                           "memory.peak": "memory.max_usage_in_bytes"}[name])):
        try:
            return (Path(base) / alt).read_text().strip()
        except OSError:
            continue
    return "unavailable"


@app.function(image=image, gpu="T4", cpu=2.0, memory=8192, timeout=TIMEOUT_MIN * 60, startup_timeout=600, retries=0,
              max_containers=1, min_containers=0, scaledown_window=2, single_use_containers=True,
              volumes={CACHE.as_posix(): entry.cache})
def bench(payload: bytes, mode: str) -> str:
    import resource
    import torch
    from PIL import Image
    from product_classifier.engine_v2 import EngineConfig
    from product_classifier.fast_v2 import FastConfig
    from product_classifier.fast_v2.setup import fast_load
    from product_classifier.production_recovery import RecoveryMedia
    from product_classifier.runtime_v2 import RuntimeConfig
    from verification.perf.media_bench import media_arm, run_engine, token_arm

    began = time.perf_counter()
    _require_cached_weights()
    sha = hashlib.sha256(payload).hexdigest()
    data = json.loads(payload)
    rows, hosts = data["rows"], set(data["hosts"])
    work = Path(tempfile.mkdtemp(prefix="pc-media-"))
    timings = {}
    config = RuntimeConfig(str(work / "models"), (0,), allow_single_fallback=False)
    _, runtime = fast_load(work, {"qwen_devices": [0], "input_sha256": sha, "resume_runtime": None}, config,
                           helper_cache=CACHE / "helpers", timings=timings)
    timings["setup_total"] = time.perf_counter() - began
    blank = {0: {"artworks": [{"image": Image.new("RGB", (64, 64), "white"), "source": "design"}], "errors": []}}
    run_engine(work / "warm", [{"provider": "", "title": "warm", "product_type": "", "size": "", "thumbnail": "",
                                "designs": "x"}], lambda i, _r: blank[0], FastConfig(), runtime, sha, 120)
    arms, extra = {}, {}
    mem = {"before": _cgroup("memory.peak")}
    if mode == "media":
        for name, workers, adaptive in (("v13_4w", 4, False), ("new_24w", 24, True)):
            arms[name] = media_arm(name, rows, hosts, runtime, sha, work, media_workers=workers, adaptive=adaptive,
                                   first_pass=0, sampler=_sampler)
            mem[f"after_{name}"] = _cgroup("memory.peak")
            for phase in ("phase1", "phase2"):
                samples = arms[name].get(phase, {}).pop("gpu_samples", [])
                if samples:
                    arms[name][phase]["gpu_mean_pct"] = sum(s["utilization_pct"] for s in samples) / len(samples)
    else:
        media = RecoveryMedia(hosts)
        loaded, failed = {}, []

        def get(i):
            for attempt in range(3):
                got = media.load_row(i, rows[i])
                if got["artworks"]:
                    return i, got
                time.sleep(5)
            return i, None

        with ThreadPoolExecutor(8) as pool:
            for i, got in pool.map(get, range(len(rows))):
                (loaded.__setitem__(i, got) if got else failed.append(i))
        keep = sorted(loaded)
        sub = [rows[i] for i in keep]
        remap = {new: loaded[old] for new, old in enumerate(keep)}
        extra = {"prefetched": len(keep), "prefetch_failed": len(failed)}
        for name, fp in (("fp0", 0), ("fp96", 96), ("fp0_repeat", 0)):
            arms[name] = token_arm(name, sub, remap, runtime, sha, work, first_pass=fp, sampler=None)
    usage = resource.getrusage(resource.RUSAGE_SELF)
    return json.dumps({"mode": mode, "input_sha256": sha, "gpu": torch.cuda.get_device_name(0), "setup": timings,
                       "container_seconds": time.perf_counter() - began, "cgroup_memory_max": _cgroup("memory.max"),
                       "cgroup_memory_peak_bytes": mem | {"final": _cgroup("memory.peak")},
                       "cpu_seconds": usage.ru_utime + usage.ru_stime, "peak_rss_mib": usage.ru_maxrss / 1024,
                       "vram_peak_bytes": torch.cuda.max_memory_allocated(0), **extra, "arms": arms}, default=str)


def main(argv=None):
    cli = argparse.ArgumentParser()
    cli.add_argument("payload", type=Path)
    cli.add_argument("out", type=Path)
    cli.add_argument("--mode", choices=("media", "tokens"), required=True)
    cli.add_argument("--usd-per-hour", type=float, required=True)
    cli.add_argument("--budget-usd", type=float, required=True)
    cli.add_argument("--timeout-minutes", type=int, required=True)
    args = cli.parse_args(argv)
    if args.timeout_minutes / 60 * args.usd_per_hour > args.budget_usd:
        raise SystemExit("Worst case (timeout x rate) exceeds the budget")
    os.environ["PC_BENCH_TIMEOUT_MIN"] = str(args.timeout_minutes)
    payload = args.payload.read_bytes()
    mod = importlib.import_module("verification.perf.modal_bench_media")
    began, result, error = time.monotonic(), None, None
    with mod.app.run():
        call = mod.bench.spawn(payload, args.mode)
        deadline = began + args.timeout_minutes * 60 + 30
        try:
            while result is None and time.monotonic() < deadline:
                try:
                    result = json.loads(call.get(timeout=10))
                except TimeoutError:
                    continue
        except BaseException as exc:
            error = f"{type(exc).__name__}: {exc}"
        finally:
            if result is None:
                call.cancel(terminate_containers=True)
    spent = (time.monotonic() - began) / 3600 * args.usd_per_hour
    report = dict(result or {"stop": "STOP: " + (error or "timeout; cancelled")}, estimated_spend_usd=spent)
    args.out.write_text(json.dumps(report, indent=1), encoding="utf-8")
    print(json.dumps({"stop": report.get("stop"), "estimated_spend_usd": spent}))
    return 0 if result else 1


if __name__ == "__main__":
    raise SystemExit(main())
