"""Controlled V2 synthetic benchmark and local C05 smoke preparation."""

import argparse
import base64
import hashlib
import json
import os
import platform
import subprocess
import sys
import time
from collections import Counter, defaultdict
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from threading import Event, Thread

from product_classifier.config import V1Config
from product_classifier.engine_v2 import ACTIVE, ClassificationEngine, EngineConfig
from product_classifier.media import MediaLoader
from product_classifier.policy_v2 import POLICY_VERSION, PROMPT_SHA256
from product_classifier.profile_v2 import ExecutionProfile, summarize
from product_classifier.runtime_v2 import MODEL_REVISIONS, RuntimeConfig, load_runtime

from verification.c04.benchmark import failure_report, gpu_samples, initialize_cuda_stats, provision, save
from verification.c06.corpus import freeze, make_smoke
from verification.g1b.locks import PACKAGES
from verification.g1b.verify import check_host, install_pins, snapshot_fetch

ARMS = {"single": ((0,), "cpu"), "dual": ((0, 1), "cpu"), "hybrid": ((0,), "cuda:1")}
EXTRA_PACKAGES = ("torch", "torchvision", "tokenizers", "safetensors", "omegaconf", "hf-xet")
THREAD_ENV = ("OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS", "NUMEXPR_NUM_THREADS")


def config_for(arm, model_dir, digest):
    devices, clip = ARMS[arm]
    return EngineConfig(RuntimeConfig(str(model_dir), devices, clip_device=clip, allow_single_fallback=False),
                        feature_cache_size=0, classification_cache_size=0, media_revision=digest)


def runtime_versions():
    packages = {name: version(name) for name in PACKAGES}
    if packages != PACKAGES:
        raise RuntimeError("Runtime packages differ from the reviewed pins")
    for name in EXTRA_PACKAGES:
        try:
            packages[name] = version(name)
        except PackageNotFoundError:
            packages[name] = None
    return packages


def workload(snapshot, expected_sha):
    data = snapshot.read_bytes()
    if hashlib.sha256(data).hexdigest() != expected_sha:
        raise ValueError("Synthetic snapshot changed between arms")
    frozen = json.loads(data)
    if frozen["scope"] != "synthetic":
        raise ValueError("C06 runs with generated synthetic media only")
    assets = {alias: (base64.b64decode(payload, validate=True), mime)
              for alias, (payload, mime) in frozen["assets"].items()}
    loader = MediaLoader(V1Config())
    loader.fetch_bytes = snapshot_fetch(assets)
    return frozen["rows"], loader


def validate_results(rows, results):
    if [row["row_index"] for row in results] != list(range(len(rows))):
        raise RuntimeError("Missing, duplicate or out-of-order result index")
    counts = Counter()
    for row in results:
        if row["status"] == "completed" and row["classification"] in ("PER", "FIX"):
            counts[row["classification"]] += 1
        elif row["status"] == "failed" and row["classification"] is None:
            counts["failed"] += 1
        else:
            raise RuntimeError("Result violates the V2 label and status contract")
    return {label: counts[label] for label in ("PER", "FIX", "failed")}


def track_devices(torch, devices):
    return [dict(cuda_index=device, name=torch.cuda.get_device_name(device),
                 uuid=str(getattr(torch.cuda.get_device_properties(device), "uuid", "")),
                 peak_allocated_bytes=torch.cuda.max_memory_allocated(device),
                 peak_reserved_bytes=torch.cuda.max_memory_reserved(device)) for device in devices]


def utilization(samples, start, end):
    grouped = defaultdict(list)
    for sample in samples:
        if start <= sample["seconds"] <= end and sample["utilization_pct"] is not None:
            grouped[sample["uuid"]].append(sample)
    return {uuid: {"physical_index": values[0]["physical_index"], "samples": len(values),
                   "mean_utilization_pct": sum(item["utilization_pct"] for item in values) / len(values),
                   "idle_sample_pct": sum(item["utilization_pct"] == 0 for item in values) * 100 / len(values),
                   "sampled_peak_memory_mib": max((item["device_memory_mib"] for item in values
                                                   if item["device_memory_mib"] is not None), default=None)}
            for uuid, values in grouped.items()}


def arm_run(arm, snapshot, work, model_dir, expected_sha, profile, samples):
    import resource  # Kaggle runs Linux, where ru_maxrss is KiB.
    import cv2
    import torch

    packages = runtime_versions()
    rows, loader = workload(snapshot, expected_sha)
    config = config_for(arm, model_dir, expected_sha)
    devices = (0,) if arm == "single" else (0, 1)
    visible = [torch.cuda.get_device_name(index) for index in range(torch.cuda.device_count())]
    if len(visible) != 2 or any("T4" not in name for name in visible):
        raise RuntimeError("C06 requires exactly two visible Tesla T4 GPUs in every arm")
    start = time.perf_counter()
    origin = profile.origin / 1e9
    stop = Event()
    monitor = Thread(target=gpu_samples, args=(stop, samples, origin), daemon=True)
    monitor.start()
    try:
        with profile.span("setup"):
            initialize_cuda_stats(torch, devices)
            runtime = load_runtime(config.runtime)
            if runtime.devices != config.runtime.qwen_devices or runtime.fallback:
                raise RuntimeError("Benchmark arm did not obtain its requested Qwen devices")
            for worker in runtime.workers:
                worker.profile = profile
            for device in devices:
                torch.cuda.synchronize(device)
            setup_devices = track_devices(torch, devices)
            for device in devices:
                torch.cuda.reset_peak_memory_stats(device)
        cpu_threads = {
            "logical_cpus": os.cpu_count(),
            "affinity_cpus": len(os.sched_getaffinity(0)),
            "torch_intraop": torch.get_num_threads(), "torch_interop": torch.get_num_interop_threads(),
            "opencv": cv2.getNumThreads(), "env": {key: os.environ.get(key) for key in THREAD_ENV},
        }
        processing_start, process_cpu = time.perf_counter(), time.process_time()
        usage_start = resource.getrusage(resource.RUSAGE_SELF)
        with profile.span("processing"):
            engine = ClassificationEngine(work / "engine", load_row=loader.load_row, config=config,
                                          runtime_factory=lambda _: runtime, profile=profile)
            job = engine.start(rows)
            while (status := engine.status(job))["state"] in ACTIVE:
                time.sleep(0.05)
            if status["state"] != "COMPLETED":
                raise RuntimeError(f"V2 benchmark job ended in {status['state']}: {status['last_error']}")
            for device in devices:
                torch.cuda.synchronize(device)
        end = time.perf_counter()
        cpu_seconds = time.process_time() - process_cpu
        usage = resource.getrusage(resource.RUSAGE_SELF)
        seconds = end - processing_start
        inference_devices = track_devices(torch, devices)
    finally:
        stop.set()
        monitor.join()

    results = engine.results(job)
    events = profile.events()
    return {
        "arm": arm, "status": "completed", "scope": "synthetic", "input_sha256": expected_sha,
        "rows": results, "counts": validate_results(rows, results), "model_revisions": MODEL_REVISIONS,
        "policy": {"version": POLICY_VERSION, "prompt_sha256": PROMPT_SHA256}, "packages": packages,
        "platform": {"python": platform.python_version(), "torch": torch.__version__, "cuda": torch.version.cuda},
        "execution": {"qwen_devices": runtime.devices, "clip_device": config.runtime.clip_device,
                      "rapidocr_device": config.runtime.rapidocr_device, "yunet_device": config.runtime.yunet_device,
                      "cpu_workers": config.cpu_workers, "max_in_flight": config.max_in_flight,
                      "feature_cache_size": config.feature_cache_size,
                      "classification_cache_size": config.classification_cache_size, "visible_gpus": visible},
        "setup_seconds": next((event["end_ns"] - event["start_ns"]) / 1e9 for event in events
                              if event["stage"] == "setup"),
        "processing_seconds": seconds, "wall_seconds": end - start,
        "rows_per_hour": len(rows) * 3600 / seconds,
        "peak_rss_bytes": usage.ru_maxrss * 1024,
        "processing_cpu_seconds": cpu_seconds, "mean_process_cpu_cores": cpu_seconds / seconds,
        "processing_context_switches": {"voluntary": usage.ru_nvcsw - usage_start.ru_nvcsw,
                                        "involuntary": usage.ru_nivcsw - usage_start.ru_nivcsw},
        "cpu_thread_config": cpu_threads,
        "setup_devices": setup_devices, "processing_devices": inference_devices,
        "processing_gpu_utilization": utilization(samples, processing_start - origin, end - origin),
        "profile": summarize(events, runtime.devices),
        "row_errors": dict(Counter(error for row in results for error in row["errors"])),
    }


def differences(left, right):
    before = {row["row_index"]: row for row in left}
    after = {row["row_index"]: row for row in right}
    changes = []
    for index in sorted(before.keys() | after.keys()):
        a, b = before.get(index), after.get(index)
        if a != b:
            fields = sorted(key for key in a.keys() | b.keys() if a.get(key) != b.get(key)
                            or (key in a) != (key in b)) if a is not None and b is not None else []
            changes.append({"row_index": index, "differing_fields": fields, "single": a, "candidate": b})
    return changes


def compare(arms):
    completed = all(arms[arm]["status"] == "completed" for arm in ARMS)
    if not completed:
        return {"status": "failed", "parity": None}
    single = arms["single"]
    controls = ("input_sha256", "scope", "model_revisions", "policy", "packages", "platform", "cpu_thread_config")
    drift = {arm: [key for key in controls if single[key] != arms[arm][key]] for arm in ("dual", "hybrid")}
    parity = {arm: differences(single["rows"], arms[arm]["rows"]) for arm in ("dual", "hybrid")}
    return {"status": "control_mismatch" if any(drift.values()) else "completed", "control_differences": drift,
            "parity": parity, "all_records_identical": not any(parity.values())}


def run(work, row_count):
    digest = None
    host = None
    stage = "check_host"
    arms = {}
    try:
        host = check_host()
        if len(host) != 2 or any("T4" not in gpu["name"] for gpu in host):
            raise RuntimeError("Select the dual T4 accelerator before provisioning")
        stage = "install_pins"
        install_pins(work)
        stage = "provision_models"
        model_dir = work / "models"
        provision(model_dir)
        stage = "freeze_synthetic"
        snapshot = work / "synthetic.json"
        freeze(snapshot, row_count)
        digest = hashlib.sha256(snapshot.read_bytes()).hexdigest()
        stage = "benchmark_arms"
        env = dict(os.environ, HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", PYTHONHASHSEED="0")
        for arm in ARMS:
            folder = work / arm
            folder.mkdir()
            child = subprocess.run([sys.executable, "-m", "verification.c06.benchmark", "_arm", arm,
                                    str(snapshot), str(folder), str(model_dir), digest], env=env)
            path = folder / "arm.json"
            arms[arm] = (json.loads(path.read_bytes()) if path.is_file() else
                         {"status": "failed", "exit_code": child.returncode, "error_type": "MISSING_ARM_REPORT"})
        outcome = compare(arms)
    except Exception as exc:
        outcome = dict(failure_report(stage, exc), stage=stage)
    report = dict(outcome, scope="synthetic", row_count=row_count, input_sha256=digest, host_gpus=host,
                  arms={arm: value["status"] for arm, value in arms.items()})
    save(work / "comparison.json", report)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    gpu = commands.add_parser("gpu")
    gpu.add_argument("work", type=Path)
    gpu.add_argument("--rows", type=int, choices=range(72, 145), default=72, metavar="72–144")
    smoke = commands.add_parser("make-smoke")
    smoke.add_argument("folder", type=Path)
    smoke.add_argument("base_url")
    worker = commands.add_parser("_arm")
    worker.add_argument("arm", choices=ARMS)
    for name in ("snapshot", "work", "model_dir"):
        worker.add_argument(name, type=Path)
    worker.add_argument("sha")
    args = parser.parse_args()
    if args.command == "make-smoke":
        print(make_smoke(args.folder, args.base_url))
    elif args.command == "gpu":
        print(json.dumps(run(args.work.resolve(), args.rows), ensure_ascii=False))
    else:
        profile = ExecutionProfile()
        samples = []
        try:
            report = arm_run(args.arm, args.snapshot, args.work, args.model_dir, args.sha, profile, samples)
        except Exception as exc:
            report = failure_report(args.arm, exc)
        save(args.work / "trace.json", {"events": profile.events(), "gpu_samples": samples})
        save(args.work / "arm.json", report)
        if report["status"] != "completed":
            raise SystemExit(1)


if __name__ == "__main__":
    main()
