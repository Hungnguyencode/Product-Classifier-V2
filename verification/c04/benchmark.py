"""Freeze inputs, prepare pinned public models, and compare three local GPU arms."""

import argparse
import base64
import csv
import hashlib
import json
import platform
import subprocess
import sys
import tempfile
import time
import traceback
from collections import Counter
from importlib.metadata import version
from pathlib import Path
from threading import Event, Thread
from types import SimpleNamespace

from product_classifier import V1Classifier, run_v1
from product_classifier.config import CLIP_ID, MODEL_ID, V1Config
from product_classifier.dataset import Dataset
from product_classifier.engine_v2 import ClassificationEngine, EngineConfig
from product_classifier.media import MediaLoader
from product_classifier.remote_artifacts import checkpoint_rows, json_bytes
from product_classifier.runtime_v2 import (
    CLIP_REV, MODEL_REVISIONS, QWEN_REV, RuntimeConfig, checked_file, load_runtime,
)
from verification.g1b.corpus import load_snapshot, synthetic_snapshot
from verification.g1b.locks import OCR_BASE, OCR_FILES, PACKAGES, YUNET_FILE, YUNET_REPO, YUNET_REV, YUNET_SHA
from verification.g1b.verify import snapshot_fetch

ARMS = ("v1-single", "v2-single", "v2-dual")


def save(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_bytes(json_bytes(data))
    tmp.replace(path)


def freeze(path, manifest=None, approval=None):
    if path.exists():
        raise FileExistsError("Choose a fresh snapshot path")
    with tempfile.TemporaryDirectory() as temporary:
        scope, rows, assets, _ = (load_snapshot(manifest, approval) if manifest
                                  else synthetic_snapshot(Path(temporary)))
    save(path, {
        "scope": scope, "rows": rows,
        "assets": {alias: [base64.b64encode(payload).decode("ascii"), mime]
                   for alias, (payload, mime) in assets.items()},
    })


def provision(model_dir):
    """Explicit provisioning of the public pins, separate from timed runs."""
    import requests
    from huggingface_hub import hf_hub_download, snapshot_download

    model_dir.mkdir(parents=True, exist_ok=True)
    snapshot_download(MODEL_ID, revision=QWEN_REV, allow_patterns=["*.json", "*.jinja", "*.txt", "*.safetensors"])
    snapshot_download(CLIP_ID, revision=CLIP_REV,
                      allow_patterns=["*.json", "*.txt", "pytorch_model.bin", "model.safetensors"])
    source = Path(hf_hub_download(YUNET_REPO, YUNET_FILE, revision=YUNET_REV))
    checked_file(source, YUNET_SHA)
    (model_dir / source.name).write_bytes(source.read_bytes())
    for name, expected in OCR_FILES.values():
        target = model_dir / Path(name).name
        if target.is_file():
            checked_file(target, expected)
            continue
        response = requests.get(OCR_BASE + name, timeout=(10, 60))
        response.raise_for_status()
        if hashlib.sha256(response.content).hexdigest() != expected:
            raise ValueError("RapidOCR artifact checksum mismatch")
        target.write_bytes(response.content)


def gpu_samples(stop, samples, start):
    while not stop.is_set():
        try:
            report = subprocess.run(
                ["nvidia-smi", "--query-gpu=index,uuid,utilization.gpu,memory.used", "--format=csv,noheader,nounits"],
                capture_output=True, text=True, check=True, timeout=5,
            )
        except (OSError, subprocess.SubprocessError):
            return
        for fields in csv.reader(report.stdout.splitlines(), skipinitialspace=True):
            if len(fields) != 4 or not fields[0].isdigit():
                continue
            index, uuid, utilization, memory = fields
            samples.append({"seconds": time.perf_counter() - start, "physical_index": int(index),
                            "uuid": uuid, "utilization_pct": int(utilization) if utilization.isdigit() else None,
                            "device_memory_mib": int(memory) if memory.isdigit() else None})
        stop.wait(1)


def initialize_cuda_stats(torch, devices):
    for device in devices:
        scratch = torch.empty(1, device=f"cuda:{device}")
        torch.cuda.synchronize(device)
        del scratch
        torch.cuda.reset_peak_memory_stats(device)


def failure_report(arm, exc):
    return {"arm": arm, "status": "failed", "error_type": type(exc).__name__,
            "error_message": str(exc), "traceback": traceback.format_exc()}


def arm_run(arm, snapshot, work, model_dir, expected_sha):
    import torch

    data = snapshot.read_bytes()
    dataset_sha = hashlib.sha256(data).hexdigest()
    if dataset_sha != expected_sha:
        raise ValueError("Snapshot changed between benchmark arms")
    frozen = json.loads(data)
    rows = frozen["rows"]
    fetch = snapshot_fetch({key: (base64.b64decode(raw, validate=True), mime)
                            for key, (raw, mime) in frozen["assets"].items()})
    packages = {name: version(name) for name in PACKAGES}
    if packages != PACKAGES:
        raise ValueError("Use the reviewed G1b package versions for all benchmark arms")
    devices = (0, 1) if arm == "v2-dual" else (0,)
    config = RuntimeConfig(str(model_dir), devices, allow_single_fallback=False)
    legacy = arm == "v1-single"
    if torch.cuda.device_count() < len(devices):
        raise RuntimeError("Missing CUDA device")
    setup = time.perf_counter()
    initialize_cuda_stats(torch, devices)
    runtime = load_runtime(config, legacy=legacy)
    setup_seconds = time.perf_counter() - setup
    setup_peaks = {device: torch.cuda.max_memory_allocated(device) for device in devices}
    for device in devices:
        torch.cuda.reset_peak_memory_stats(device)
    media = MediaLoader(V1Config())
    media.fetch_bytes = fetch
    media_timings = []

    def load(index, row):
        tick = time.perf_counter()
        result = media.load_row(index, row)
        if legacy:
            media_timings.append(time.perf_counter() - tick)
        return result

    start = time.perf_counter()
    stop = Event()
    samples = []
    monitor = Thread(target=gpu_samples, args=(stop, samples, start), daemon=True)
    monitor.start()
    try:
        if legacy:
            dataset = Dataset(Path("frozen"), dataset_sha, rows, rows)
            classifier = V1Classifier(runtime.workers[0], ocr=runtime.helpers[0],
                                      face=runtime.helpers[1], clip=runtime.helpers[2])
            run_v1(dataset, work / "v1", classifier, media=SimpleNamespace(load_row=load),
                   completion_order=iter)
            checkpoint = (work / "v1/results.jsonl").read_bytes()
            results = checkpoint_rows(checkpoint, rows, dataset_sha, V1Config().run_signature)
            timings = {"media_seconds": sum(media_timings)}
        else:
            engine = ClassificationEngine(work / "v2", load_row=load, runtime_factory=lambda config: runtime,
                                          config=EngineConfig(config, media_revision=dataset_sha))
            job = engine.start(rows)
            while (state := engine.status(job))["state"] in ("STARTING", "RUNNING"):
                time.sleep(0.1)
            if state["state"] != "COMPLETED":
                raise RuntimeError("V2 benchmark job failed")
            results, timings = engine.results(job), state["timings"]
        if len(results) != len(rows):
            raise RuntimeError("Benchmark arm did not return all rows")
        for device in devices:
            torch.cuda.synchronize(device)
        seconds = time.perf_counter() - start
    finally:
        stop.set()
        monitor.join()
    totals = Counter(row["classification"] or "failed" for row in results)
    return {
        "arm": arm, "status": "completed", "scope": frozen["scope"], "input_sha256": dataset_sha,
        "model_revisions": MODEL_REVISIONS, "packages": packages,
        "platform": {"python": platform.python_version(), "torch": torch.__version__, "cuda": torch.version.cuda},
        "setup_seconds": setup_seconds, "seconds": seconds, "rows_per_hour": len(results) * 3600 / seconds,
        "counts": {label: totals[label] for label in ("PER", "FIX", "failed")},
        "stage_seconds": timings, "gpu_samples": samples,
        "devices": [{"cuda_index": i, "name": torch.cuda.get_device_name(i),
                     "uuid": str(getattr(torch.cuda.get_device_properties(i), "uuid", "")),
                     "setup_peak_allocated_bytes": setup_peaks[i],
                     "peak_allocated_bytes": torch.cuda.max_memory_allocated(i),
                     "peak_reserved_bytes": torch.cuda.max_memory_reserved(i)} for i in devices],
        "rows": results,
    }


def differences(left, right):
    first = {row["row_index"]: row for row in left["rows"]}
    second = {row["row_index"]: row for row in right["rows"]}
    if first.keys() != second.keys() or len(first) != len(left["rows"]) or len(second) != len(right["rows"]):
        raise ValueError("Benchmark arms have missing or duplicate rows")
    changed = []
    for index in sorted(first):
        fields = [field for field in ("status", "classification", "needs_review")
                  if first[index][field] != second[index][field]]
        if fields:
            changed.append({"row_index": index,
                            "changes": {field: [first[index][field], second[index][field]] for field in fields}})
    return changed


def compare(snapshot, work, models):
    work.mkdir(parents=True, exist_ok=False)
    expected_sha = hashlib.sha256(snapshot.read_bytes()).hexdigest()
    reports = {}
    for arm in ARMS:
        target = work / arm
        target.mkdir()
        subprocess.run([sys.executable, "-m", "verification.c04.benchmark", "_arm", arm, str(snapshot.resolve()),
                        str(target.resolve()), str(models.resolve()), expected_sha], check=False)
        report = target / "arm.json"
        reports[arm] = (json.loads(report.read_bytes()) if report.exists()
                        else {"arm": arm, "status": "failed", "error_type": "MISSING_ARM_REPORT"})
    eligible = all(report["status"] == "completed" for report in reports.values())
    if eligible:
        reference = reports["v2-single"]
        eligible = all(report["input_sha256"] == expected_sha and report["packages"] == reference["packages"]
                       and report["model_revisions"] == reference["model_revisions"]
                       and report["platform"] == reference["platform"] for report in reports.values())
    delta = None
    if eligible:
        try:
            delta = {f"{a}_vs_{b}": differences(reports[a], reports[b]) for a, b in
                     (("v1-single", "v2-single"), ("v2-single", "v2-dual"))}
        except ValueError:
            eligible = False
    save(work / "comparison.json", {"input_sha256": expected_sha, "comparison_ready": eligible,
                                   "arms": reports, "row_differences": delta})
    return eligible


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    commands = cli.add_subparsers(dest="command", required=True)
    prepare = commands.add_parser("freeze")
    prepare.add_argument("snapshot", type=Path)
    prepare.add_argument("--manifest", type=Path)
    prepare.add_argument("--approval")
    models = commands.add_parser("provision-models")
    models.add_argument("model_dir", type=Path)
    run = commands.add_parser("run")
    child = commands.add_parser("_arm")
    child.add_argument("arm", choices=ARMS)
    for command in (run, child):
        command.add_argument("snapshot", type=Path)
        command.add_argument("work", type=Path)
        command.add_argument("model_dir", type=Path)
    child.add_argument("expected_sha")
    args = cli.parse_args()
    if args.command == "freeze":
        freeze(args.snapshot, args.manifest, args.approval)
    elif args.command == "provision-models":
        provision(args.model_dir)
    elif args.command == "run":
        if not compare(args.snapshot, args.work, args.model_dir):
            cli.exit(1, "Benchmark incomplete. Inspect comparison.json.\n")
    else:
        try:
            report = arm_run(args.arm, args.snapshot, args.work, args.model_dir, args.expected_sha)
        except Exception as exc:
            report = failure_report(args.arm, exc)
        save(args.work / "arm.json", report)


if __name__ == "__main__":
    main()
