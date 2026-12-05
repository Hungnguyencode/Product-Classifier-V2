"""Worker source packaged with C04 for an authorized private Kaggle attempt."""

import hashlib
import json
import os
import platform
import re
import sqlite3
import subprocess
import sys
import tempfile
import time
from contextlib import closing, nullcontext
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

from product_classifier.config import CLIP_ID, MODEL_ID, V1Config
from product_classifier.engine_v2 import ACTIVE, ClassificationEngine
from product_classifier.fast_v2 import make_engine
from product_classifier.fast_v2.cache import wrap_media_loader
from product_classifier.media import MediaLoader
from product_classifier.production_artifacts import SCOPE, SQLITE, engine_config, inspect_checkpoint, publish
from product_classifier.production_media import ApprovedMedia
from product_classifier.remote_artifacts import RESULT_FILE, sha256
from product_classifier.runtime_v2 import CLIP_REV, OCR_FILES, QWEN_REV, YUNET_FILE, YUNET_SHA, checked_file

# Same direct package pins used in the reviewed G1b runtime.
PACKAGES = {
    "transformers": "5.20.2", "huggingface-hub": "1.33.0", "accelerate": "1.12.0",
    "bitsandbytes": "0.49.2", "rapidocr": "3.7.0", "onnxruntime": "1.23.2",
    "opencv-python": "4.12.0.88", "numpy": "2.2.6", "Pillow": "12.3.0",
    "PyMuPDF": "1.26.5", "requests": "2.32.5",
}
YUNET_REV = "d4938dfc9d4ec5d098bfa33e98b3f3345a236586"
OCR_BASE = "https://www.modelscope.cn/models/RapidAI/RapidOCR/resolve/v3.7.0/onnx/PP-OCRv4/"


def _ocr_bytes(request_get, stage, name, expected, helper_cache):
    cached = helper_cache / name if helper_cache is not None else None
    if cached is not None and cached.exists():
        data = cached.read_bytes()
    else:
        response = request_get(OCR_BASE + stage.lower() + "/" + name, timeout=(10, 60))
        response.raise_for_status()
        data = response.content
    if sha256(data) != expected:
        raise ValueError("RapidOCR model checksum mismatch")
    if cached is not None and not cached.exists():
        with tempfile.TemporaryDirectory(dir=helper_cache) as temporary:
            staged = Path(temporary) / name
            staged.write_bytes(data)
            staged.replace(cached)
    return data


def _verify_hf_snapshot(snapshot, revision, *, workers=1, blocks=None):
    # HF stores LFS files under their SHA-256, and Git files under their blob SHA-1.
    root = Path(os.path.abspath(snapshot))
    if root.name != revision or root.parent.name != "snapshots":
        raise ValueError("Unexpected model revision cache path")
    blobs = root.parent.parent / "blobs"
    shared = blobs.parent.parent / "blobs"
    files = [path for path in root.rglob("*") if path.is_file()]
    if not any(path.suffix in (".bin", ".safetensors") for path in files):
        raise ValueError("Expected pinned weight files")
    extra = {"blocks": blocks} if blocks is not None else {}  # The default call is exactly the original one.
    if workers > 1:  # Same per-file check, hashing several files at once (hashlib releases the GIL).
        from concurrent.futures import ThreadPoolExecutor

        with ThreadPoolExecutor(workers) as pool:
            list(pool.map(lambda path: _verify_hf_file(path, blobs, shared, **extra), files))  # 1st mismatch.
        return
    for path in files:
        _verify_hf_file(path, blobs, shared, **extra)


def _verify_hf_file(path, blobs, shared, *, blocks=None):
    """``blocks(blob)`` (optional, fast engine) yields the blob's bytes in order, e.g. with parallel read-ahead."""
    # Preserve the repo ETag. resolve() alone loses it on Hub's two-link Xet layout.
    repo_blob = Path(os.path.abspath(path.parent / path.readlink()))
    token = repo_blob.name
    if repo_blob.parent != blobs or not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", token):
        raise ValueError("Unexpected model cache object")
    blob = path.resolve(strict=True)
    if repo_blob.is_symlink():
        link = Path(os.path.abspath(repo_blob.parent / repo_blob.readlink()))
        if (len(token) != 64 or link.parent.parent != shared or not re.fullmatch(r"[0-9a-f]{64}", link.name)
                or link.parent.name != link.name[:2] or blob != link
                or not (shared / ".huggingface-shared-blobs").is_file()):
            raise ValueError("Unexpected shared model cache object")
    elif blob != repo_blob:
        raise ValueError("Unexpected model cache object")
    if len(token) == 40 and path.suffix in (".bin", ".safetensors"):
        raise ValueError("Model weights require SHA-256 cache objects")
    digest = hashlib.sha256() if len(token) == 64 else hashlib.sha1()
    with blob.open("rb") as stream:
        if len(token) == 40:
            digest.update(f"blob {blob.stat().st_size}\0".encode("ascii"))
        if blocks is None:
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(block)
    if blocks is not None:  # Same digest of the same bytes against the same pinned token; only the reads differ.
        for block in blocks(blob):
            digest.update(block)
    if digest.hexdigest() != token:
        raise ValueError("Model cache checksum mismatch")


def prepare_runtime(work, job, *, helper_cache=None, verify_hf_cache=False, stage=nullcontext):
    with stage("runtime_dependencies"):
        runtime = _prepare_dependencies(work, job)
        import requests
        from huggingface_hub import hf_hub_download, snapshot_download

    root = work / "models"
    with stage("qwen_download"):
        qwen = snapshot_download(MODEL_ID, revision=QWEN_REV, allow_patterns=["*.json", "*.jinja", "*.txt", "*.safetensors"])
    with stage("clip_download"):
        clip = snapshot_download(CLIP_ID, revision=CLIP_REV, allow_patterns=["*.json", "*.txt", "pytorch_model.bin", "model.safetensors"])
    if verify_hf_cache:
        with stage("qwen_cache_verify"):
            _verify_hf_snapshot(qwen, QWEN_REV)
        with stage("clip_cache_verify"):
            _verify_hf_snapshot(clip, CLIP_REV)
    with stage("yunet_prepare"):
        face = Path(hf_hub_download("opencv/opencv_zoo", f"models/face_detection_yunet/{YUNET_FILE}", revision=YUNET_REV))
        checked_file(face, YUNET_SHA)
        (root / YUNET_FILE).write_bytes(face.read_bytes())
    with stage("rapidocr_prepare"):
        if helper_cache is not None:
            helper_cache.mkdir(parents=True, exist_ok=True)
        for role, (name, expected) in OCR_FILES.items():
            (root / name).write_bytes(_ocr_bytes(requests.get, role, name, expected, helper_cache))
    return runtime


def _prepare_dependencies(work, job):
    torch_version = version("torch")
    try:
        already_pinned = all(version(name) == pin for name, pin in PACKAGES.items())
    except PackageNotFoundError:
        already_pinned = False
    if not already_pinned:
        constraints = work / "constraints.txt"
        constraints.write_text(f"torch=={torch_version}\n", encoding="utf-8")
        subprocess.run([sys.executable, "-m", "pip", "--isolated", "install", "-q", "--disable-pip-version-check",
                        "--constraint", str(constraints), *[f"{name}=={pin}" for name, pin in PACKAGES.items()]], check=True)
    import cv2
    import torch
    from packaging.version import Version

    actual = {name: version(name) for name in PACKAGES}
    if (actual != PACKAGES or not cv2.__version__.startswith("4.12.0") or version("torch") != torch_version
            or not torch.cuda.is_available() or Version(torch.__version__) < Version("2.6")):
        raise RuntimeError("Worker runtime does not match the reviewed package and CUDA profile")
    runtime = {"packages": actual, "python": platform.python_version(), "torch": torch.__version__,
               "cuda": torch.version.cuda}
    if job.get("resume_runtime") is not None and runtime != job["resume_runtime"]:
        raise RuntimeError("Resume requires the same runtime versions")
    from product_classifier.runtime_v2 import select_devices

    config = engine_config(job, work / "models")
    select_devices(config.runtime, torch.cuda.device_count())
    Path(config.runtime.model_dir).mkdir()
    return runtime


def run(work, output, job, data, seed, *, runtime_factory=None, load_row=None, helper_cache=None, verify_hf_cache=False):
    if job["scope"] != SCOPE or sha256(data) != job["input_sha256"]:
        raise ValueError("Input snapshot does not match job")
    rows = json.loads(data)["rows"]
    if len(rows) != job["row_count"]:
        raise ValueError("Input row count does not match job")
    parent = job.get("resume_from")
    root = work / "engine"
    if parent:
        if not seed or sha256(seed) != parent["checkpoint_sha256"]:
            raise ValueError("Resume database checksum mismatch")
        # Never use a claimed job ID as a filesystem path before validating the database.
        staged = work / SQLITE
        staged.write_bytes(seed)
        engine_id, _ = inspect_checkpoint(staged, job, rows, "PARTIAL")
        if engine_id != parent["engine_job_id"]:
            raise ValueError("Resume database refers to another engine job")
        folder = root / engine_id
        folder.mkdir(parents=True)
        staged.replace(folder / "job.sqlite3")
    elif seed:
        raise ValueError("Unexpected resume database")

    configuration = engine_config(job, work / "models")
    runtime = (prepare_runtime(work, job) if helper_cache is None and not verify_hf_cache
               else prepare_runtime(work, job, helper_cache=helper_cache, verify_hf_cache=verify_hf_cache))
    if load_row is None:
        config = V1Config()
        media = MediaLoader(config)
        media.fetch_bytes = ApprovedMedia(job["media_hosts"], config.max_download_bytes).fetch
        if os.environ.get("PC_ENGINE", "v2").strip() == "fast":
            wrap_media_loader(media)  # Successes only; failures keep the loader's own retry semantics.
        load_row = media.load_row
    options = {"runtime_factory": runtime_factory} if runtime_factory else {}
    # The frozen V2 construction stays byte-for-byte the default; the fast engine is opt-in via PC_ENGINE=fast.
    engine = (make_engine(root, load_row=load_row, config=configuration, **options)
              if os.environ.get("PC_ENGINE", "v2").strip() == "fast"
              else ClassificationEngine(root, load_row=load_row, config=configuration, **options))
    budget = dict(max_rows=job["max_rows"], max_seconds=job["max_seconds"])
    job_id = engine.resume(engine_id, **budget) if parent else engine.start(rows, **budget)
    while (status := engine.status(job_id))["state"] in ACTIVE:
        time.sleep(0.2)
    if status["state"] not in ("COMPLETED", "INTERRUPTED"):
        raise RuntimeError("Classification worker ended without a clean checkpoint")
    outcome = "COMPLETED" if status["state"] == "COMPLETED" else "PARTIAL"
    target = work / SQLITE
    with closing(sqlite3.connect(root / job_id / "job.sqlite3")) as original, closing(sqlite3.connect(target)) as copy:
        original.backup(copy)
    engine_id, results = inspect_checkpoint(target, job, rows, outcome)
    publish(output, job, checkpoint=target.read_bytes(), records=results, outcome=outcome,
            engine_job_id=engine_id, runtime=runtime, devices=status["devices"], fallback=status["fallback"],
            elapsed_seconds=status["elapsed_seconds"], setup_seconds=status["setup_seconds"])


def main():
    work = Path.cwd()
    output = Path("/kaggle/working") / RESULT_FILE
    job = json.loads((work / "job.json").read_bytes())
    try:
        run(work, output, job, (work / "input.json").read_bytes(), (work / "resume.sqlite3").read_bytes())
    except Exception as exc:
        publish(output, job, error_type=type(exc).__name__)
    print(f"C05 attempt {job['attempt']} published {RESULT_FILE}.")


if __name__ == "__main__":
    main()
