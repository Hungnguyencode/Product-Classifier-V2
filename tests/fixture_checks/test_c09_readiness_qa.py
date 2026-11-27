"""Independent A10 readiness tests for C09 Kaggle layouts, blobs integrity, and live progress."""

from __future__ import annotations

import hashlib
import json
import shutil
import sys
import tarfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from product_classifier.policy_v2 import SYSTEM_PROMPT
from product_classifier.remote_artifacts import json_bytes, sha256
from product_classifier.runtime_v2 import Runtime
from tests.parity.test_engine_v2 import helpers
from tests.parity.test_quality_benchmark import cohort, create_media, wire_run
from verification.c08 import attempt_ledger, gpu_bundle, gpu_worker


def stage_kaggle_input(mounted: Path, root: Path, expected_bundle_sha256: str) -> None:
    """Stage either a .tar archive or a Kaggle auto-unpacked directory, verifying files AND blobs."""
    root = root.resolve()
    mounted = mounted.resolve()
    if mounted.is_file() and tarfile.is_tarfile(mounted):
        with tarfile.open(mounted) as archive:
            archive.extractall(root, filter="data")
    elif mounted.is_dir():
        tar_files = sorted(mounted.glob("*.tar"))
        if len(tar_files) == 1 and not (mounted / "bundle.json").is_file():
            with tarfile.open(tar_files[0]) as archive:
                archive.extractall(root, filter="data")
        else:
            shutil.copytree(mounted, root, dirs_exist_ok=True)
    else:
        raise FileNotFoundError(f"Unsupported Kaggle input path: {mounted}")

    manifest_raw = (root / "bundle.json").read_bytes()
    if hashlib.sha256(manifest_raw).hexdigest() != expected_bundle_sha256:
        raise ValueError("C09 bundle manifest SHA-256 mismatch")
    manifest = json.loads(manifest_raw)
    for name, expected in manifest["files"].items():
        path = (root / name).resolve()
        if not path.is_relative_to(root) or hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            raise ValueError(f"C09 bundle member mismatch: {name}")
    media_doc = json.loads((root / "media.json").read_bytes())
    for key, entry in media_doc["entries"].items():
        if entry["status"] != "available":
            continue
        blob_path = (root / entry["file"]).resolve()
        if not blob_path.is_relative_to(root) or not blob_path.is_file():
            raise FileNotFoundError(f"Missing media blob for {key}: {entry['file']}")
        blob_bytes = blob_path.read_bytes()
        if len(blob_bytes) != entry["bytes"] or hashlib.sha256(blob_bytes).hexdigest() != entry["sha256"]:
            raise ValueError(f"Corrupted media blob for {key}: {entry['file']}")


def _build_challenge_bundle(tmp_path, cohort_data):
    media_dir = tmp_path / "media"
    media_dir.mkdir()
    media = create_media(media_dir, cohort_data)
    media_sha = sha256(json_bytes(media))
    saved = wire_run(cohort_data, "v2", ("PER", "FIX", None))
    saved["media_sha256"] = media_sha
    saved_sha = sha256(json_bytes(saved))
    selection = {
        "version": 1,
        "purpose": "c09_development_only",
        "cohort_sha256": "cohort",
        "media_sha256": media_sha,
        "baseline_sha256": saved_sha,
        "job_row_indices": [0, 1],
        "groups": {"0": "per_control", "1": "fix_control"},
    }
    approval = {
        "version": 1,
        "provider": "kaggle",
        "provider_permitted": True,
        "run_approval_ref": "qa-fixture",
        "data_approval_ref": "qa-fixture",
        "cohort_sha256": "cohort",
        "media_sha256": media_sha,
        "selection_sha256": sha256(json_bytes(selection)),
        "transfer": ["rows", "media", "checkpoints", "predictions"],
    }
    bundle_dir = tmp_path / "challenge-bundle"
    packed = gpu_bundle.pack(cohort_data, "cohort", media, media_sha, media_dir, approval, bundle_dir, selection=selection)
    return bundle_dir, packed, saved


def test_kaggle_both_input_layouts_and_missing_blobs_guard(tmp_path, monkeypatch, cohort):
    """Explicitly test TAR archive layout, Kaggle auto-unpacked layout, and missing blobs/ failure guard."""
    bundle_dir, packed, saved = _build_challenge_bundle(tmp_path, cohort)
    digest = packed["bundle_sha256"]

    # Layout 1: Original TAR archive
    tar_path = tmp_path / "c09-challenge.tar"
    with tarfile.open(tar_path, "w") as archive:
        for item in bundle_dir.iterdir():
            archive.add(item, arcname=item.name)

    stage_tar = tmp_path / "stage-tar"
    stage_tar.mkdir()
    stage_kaggle_input(tar_path, stage_tar, digest)
    assert list((stage_tar / "blobs").glob("*.asset"))

    # Layout 2: Kaggle automatically unpacked dataset directory
    unpacked_dir = tmp_path / "kaggle-auto-unpacked"
    shutil.copytree(bundle_dir, unpacked_dir)

    stage_unpacked = tmp_path / "stage-unpacked"
    stage_unpacked.mkdir()
    stage_kaggle_input(unpacked_dir, stage_unpacked, digest)
    assert list((stage_unpacked / "blobs").glob("*.asset"))

    # Layout 3 (negative guard): Unpacked directory missing blobs/ must fail loudly before inference
    broken_dir = tmp_path / "kaggle-missing-blobs"
    shutil.copytree(bundle_dir, broken_dir)
    shutil.rmtree(broken_dir / "blobs")
    stage_broken = tmp_path / "stage-broken"
    stage_broken.mkdir()
    with pytest.raises(FileNotFoundError, match="Missing media blob"):
        stage_kaggle_input(broken_dir, stage_broken, digest)

    # Confirm both staged layouts run candidate v2-A end-to-end cleanly
    monkeypatch.setitem(sys.modules, "torch", SimpleNamespace(cuda=SimpleNamespace(synchronize=Mock())))
    monkeypatch.setenv("HF_HUB_OFFLINE", "0")
    monkeypatch.setenv("TRANSFORMERS_OFFLINE", "0")
    monkeypatch.setattr(gpu_worker, "prepare_runtime", lambda *_: {"fixture": True})
    monkeypatch.setattr(gpu_worker, "environment", lambda *_, **__: saved["environment"])

    class QwenStub:
        system_prompt = SYSTEM_PROMPT
        oom_error = MemoryError

        def generate(self, *_args, **_kwargs):
            return json.dumps({"classification": "FIX", "confidence": 0.9, "needs_review": False, "evidence": ["generic_design"]})

    monkeypatch.setattr(gpu_worker, "load_runtime", lambda *_a, **_k: Runtime((QwenStub(),), helpers(), (0,)))

    for name, staged in (("tar", stage_tar), ("unpacked", stage_unpacked)):
        ledger = {
            "bundle_sha256": digest,
            "row_count": 2,
            "max_rows": 2,
            "arms": {"v2-A": {"pending": None, "accepted": [], "released": []}},
        }
        ticket = attempt_ledger.reserve(ledger, "v2-A")
        out_dir = tmp_path / f"out-{name}" / ticket["output"]
        out_dir.parent.mkdir(parents=True)
        res = gpu_worker.attempt(staged, digest, "v2", out_dir, ticket["max_rows"], ticket=ticket)
        assert res["status"] == "COMPLETED" and res["processed"] == 2


def test_gpu_worker_emits_zero_live_progress_during_active_run(tmp_path, monkeypatch, capsys, cohort):
    """Document Check #10 finding: gpu_worker.attempt() currently prints no live progress while polling."""
    bundle_dir, packed, saved = _build_challenge_bundle(tmp_path, cohort)
    digest = packed["bundle_sha256"]

    monkeypatch.setitem(sys.modules, "torch", SimpleNamespace(cuda=SimpleNamespace(synchronize=Mock())))
    monkeypatch.setenv("HF_HUB_OFFLINE", "0")
    monkeypatch.setenv("TRANSFORMERS_OFFLINE", "0")
    monkeypatch.setattr(gpu_worker, "prepare_runtime", lambda *_: {"fixture": True})
    monkeypatch.setattr(gpu_worker, "environment", lambda *_, **__: saved["environment"])

    class QwenStub:
        system_prompt = SYSTEM_PROMPT
        oom_error = MemoryError

        def generate(self, *_args, **_kwargs):
            return json.dumps({"classification": "FIX", "confidence": 0.9, "needs_review": False, "evidence": ["generic_design"]})

    monkeypatch.setattr(gpu_worker, "load_runtime", lambda *_a, **_k: Runtime((QwenStub(),), helpers(), (0,)))
    ledger = {
        "bundle_sha256": digest,
        "row_count": 2,
        "max_rows": 2,
        "arms": {"v2-A": {"pending": None, "accepted": [], "released": []}},
    }
    ticket = attempt_ledger.reserve(ledger, "v2-A")
    out_dir = tmp_path / ticket["output"]
    gpu_worker.attempt(bundle_dir, digest, "v2", out_dir, ticket["max_rows"], ticket=ticket)
    captured = capsys.readouterr()
    assert captured.out == "" and captured.err == ""
