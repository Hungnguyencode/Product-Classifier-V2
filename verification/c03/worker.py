"""Batch entry point bundled into a private Kaggle script."""

import base64
import json
import platform
import time
from pathlib import Path
from zipfile import ZipFile

from product_classifier import V1Config, run_v1
from product_classifier.dataset import Dataset
from product_classifier.media import MediaLoader
from product_classifier.remote_artifacts import RESULT_FILE, checkpoint_rows, sha256, write_result


class CleanStop(Exception):
    pass


def load_runtime(work, config, runtime, models, job):
    from g1b_kit.verify import check_host, install_pins, load_models

    runtime["detected_gpus"] = check_host()
    runtime["packages"] = install_pins(work)
    import cv2
    import fitz
    import torch
    from packaging.version import Version

    if (not torch.cuda.is_available() or Version(torch.__version__) < Version("2.6")
            or "T4" not in torch.cuda.get_device_name(0) or not cv2.__version__.startswith("4.12.0")):
        raise RuntimeError("Kaggle runtime failed the reviewed T4 preflight")
    torch.cuda.set_device(0)
    runtime["platform"] = {"python": platform.python_version(), "torch": torch.__version__,
                           "cuda": torch.version.cuda, "device": torch.cuda.get_device_name(0)}
    if job.get("resume_platform") is not None and runtime["platform"] != job["resume_platform"]:
        raise RuntimeError("Resume requires the same Python, PyTorch, CUDA and GPU type")
    if job.get("resume_packages") is not None and runtime["packages"] != job["resume_packages"]:
        raise RuntimeError("Resume requires the same runtime package versions")
    classifier = load_models(work, config, models)
    torch.cuda.synchronize(0)
    torch.cuda.reset_peak_memory_stats(0)
    return classifier, fitz, torch.cuda


def run_synthetic(work, output, job, input_data, checkpoint):
    if sha256(input_data) != job["input_sha256"]:
        raise ValueError("Frozen input hash changed")
    snapshot = json.loads(input_data)
    rows = snapshot["rows"]
    if len(rows) != job["row_count"]:
        raise ValueError("Frozen input row count changed")
    config = V1Config()
    prior = checkpoint_rows(checkpoint, rows, job["input_sha256"], config.run_signature)
    dataset = Dataset(Path("synthetic"), job["input_sha256"], rows, rows)
    assets = {key: (base64.b64decode(item["base64"], validate=True), item["content_type"])
              for key, item in snapshot["assets"].items()}
    runtime, models = {}, {"models": {}}
    setup = time.monotonic()
    classifier, pdf, cuda = load_runtime(work, config, runtime, models, job)
    from g1b_kit.verify import snapshot_fetch

    loader = MediaLoader(config, pdf=pdf)
    loader.fetch_bytes = snapshot_fetch(assets)
    engine_dir = work / "engine"
    engine_dir.mkdir()
    durable = engine_dir / "results.jsonl"
    if checkpoint:
        durable.write_bytes(checkpoint)
    start = time.monotonic()

    def check_budget(progress):
        if progress["remaining"] and (
            (job["max_rows"] is not None and progress["attempts"] >= job["max_rows"])
            or time.monotonic() - start >= job["max_seconds"]
        ):
            raise CleanStop

    try:
        run_v1(dataset, engine_dir, classifier, mode="resume", media=loader,
               on_progress=check_budget, completion_order=iter)
    except CleanStop:
        pass
    cuda.synchronize(0)
    elapsed = time.monotonic() - start
    raw = durable.read_bytes()
    public_rows = checkpoint_rows(raw, rows, job["input_sha256"], config.run_signature)
    write_result(output, job, "COMPLETED" if len(public_rows) == len(rows) else "PARTIAL",
                 rows=public_rows, checkpoint=raw, input_rows=len(rows), rows_this_attempt=len(public_rows) - len(prior),
                 setup_seconds=start - setup, inference_seconds=elapsed,
                 peak_gpu_allocated_bytes=cuda.max_memory_allocated(0), runtime=runtime, models=models["models"])


def run_verification(work, output, job, *, input_root=Path("/kaggle/input")):
    from g1b_kit.verify import run

    owner, slug = job["dataset"].split("/", 1)
    for root in (input_root / "datasets" / owner / slug, input_root / slug):
        manifest = (root / job["manifest_path"]).resolve()
        if (manifest.is_relative_to(root.resolve()) and manifest.is_file()
                and sha256(manifest.read_bytes()) == job["input_sha256"]):
            break
    else:
        raise ValueError("Authorized manifest changed or is outside the dataset")
    archive = work / "g1b-verification.zip"
    run(work, archive, authorized_manifest=manifest, authorization_id=job["data_approval"])
    with ZipFile(archive) as report:
        verification = json.loads(report.read("verification.json"))
    complete = verification.get("run_status") == "completed" and verification.get("row_count") == job["row_count"]
    write_result(output, job, "COMPLETED" if complete else "FAILED", verification=verification)


def main():
    work = Path.cwd()
    output = Path("/kaggle/working") / RESULT_FILE
    job = json.loads((work / "job.json").read_bytes())
    stage = job["scope"]
    try:
        if stage == "synthetic":
            run_synthetic(work, output, job, (work / "input.json").read_bytes(), (work / "resume.jsonl").read_bytes())
        elif stage == "authorized_verification":
            run_verification(work, output, job)
        else:
            raise ValueError("Unsupported C03 scope")
    except Exception as exc:
        # Keep model exceptions and payloads out of logged messages.
        write_result(output, job, "FAILED", stage=stage, error_type=type(exc).__name__)
    print(f"C03 attempt {job['attempt']} published {RESULT_FILE}.")


if __name__ == "__main__":
    main()
