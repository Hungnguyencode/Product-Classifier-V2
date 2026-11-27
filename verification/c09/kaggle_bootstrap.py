"""Reusable Kaggle bootstrap supporting both TAR archives and auto-unpacked datasets."""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path


def stage_and_verify(mounted: Path, root: Path, expected_bundle_sha256: str) -> dict:
    """Stage either a .tar archive or a Kaggle auto-unpacked directory and verify files + media blobs."""
    src = Path(mounted).resolve()
    dst = Path(root).resolve()
    if src.is_file() and tarfile.is_tarfile(src):
        with tarfile.open(src) as archive:
            archive.extractall(dst, filter="data")
    elif src.is_dir():
        tars = sorted(src.glob("*.tar"))
        if len(tars) == 1 and not (src / "bundle.json").is_file():
            with tarfile.open(tars[0]) as archive:
                archive.extractall(dst, filter="data")
        else:
            shutil.copytree(src, dst, dirs_exist_ok=True)
    else:
        raise FileNotFoundError(f"Unsupported Kaggle input path: {src}")

    manifest_path = dst / "bundle.json"
    if not manifest_path.is_file():
        raise FileNotFoundError(f"Missing bundle.json in staged directory: {dst}")
    manifest_raw = manifest_path.read_bytes()
    if hashlib.sha256(manifest_raw).hexdigest() != expected_bundle_sha256:
        raise ValueError("C09 bundle.json SHA-256 mismatch")
    manifest = json.loads(manifest_raw)
    for name, expected in manifest["files"].items():
        path = (dst / name).resolve()
        if not path.is_relative_to(dst) or not path.is_file():
            raise FileNotFoundError(f"Missing bundle member: {name}")
        if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            raise ValueError(f"C09 bundle member SHA-256 mismatch: {name}")

    media_doc = json.loads((dst / "media.json").read_bytes())
    verified_blobs = 0
    for key, entry in media_doc["entries"].items():
        if entry["status"] != "available":
            continue
        blob = (dst / entry["file"]).resolve()
        if not blob.is_relative_to(dst) or not blob.is_file():
            raise FileNotFoundError(f"Missing media blob for {key}: {entry['file']}")
        data = blob.read_bytes()
        if len(data) != entry["bytes"] or hashlib.sha256(data).hexdigest() != entry["sha256"]:
            raise ValueError(f"Corrupted media blob for {key}: {entry['file']}")
        verified_blobs += 1
    return {"files_verified": len(manifest["files"]), "blobs_verified": verified_blobs, "row_count": manifest["row_count"]}


def run_kaggle_attempt(mounted: Path, ticket: dict, out_dir: Path, *, resume_dir: Path | None = None) -> subprocess.CompletedProcess:
    """Stage, verify files + blobs, and execute run.py with native stderr progress and JSON stdout."""
    digest = ticket["bundle_sha256"]
    with tempfile.TemporaryDirectory(prefix="c09-input-") as temporary:
        root = Path(temporary).resolve()
        summary = stage_and_verify(mounted, root, digest)
        print(
            f"[C09 STAGE] Verified {summary['files_verified']} files and {summary['blobs_verified']} media blobs "
            f"for {summary['row_count']} rows",
            file=sys.stderr,
            flush=True,
        )
        command = [
            sys.executable, "-E", str(root / "run.py"),
            "--bundle", str(root), "--bundle-sha256", digest,
            "--ticket", json.dumps(ticket), "--out", str(Path(out_dir)),
        ]
        if resume_dir is not None:
            command += ["--resume-dir", str(Path(resume_dir).resolve())]
        return subprocess.run(command, cwd=root, check=True)
