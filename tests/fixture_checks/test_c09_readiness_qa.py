"""Independent A10-Final readiness tests for C09 Kaggle bootstrap and native live progress."""

from __future__ import annotations

import json
import shutil
import sys
import tarfile
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from product_classifier.policy_v2 import SYSTEM_PROMPT
from product_classifier.remote_artifacts import json_bytes, sha256
from product_classifier.runtime_v2 import Runtime
from tests.parity.test_engine_v2 import helpers
from tests.parity.test_quality_benchmark import cohort, create_media, wire_run
from verification.c08 import attempt_ledger, gpu_bundle, gpu_worker
from verification.c09.kaggle_bootstrap import stage_and_verify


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


def _mock_gpu_runtime(monkeypatch, saved, *, responses=None):
    monkeypatch.setitem(sys.modules, "torch", SimpleNamespace(cuda=SimpleNamespace(synchronize=Mock())))
    monkeypatch.setenv("HF_HUB_OFFLINE", "0")
    monkeypatch.setenv("TRANSFORMERS_OFFLINE", "0")
    monkeypatch.setattr(gpu_worker, "prepare_runtime", lambda *_: {"fixture": True})
    monkeypatch.setattr(gpu_worker, "environment", lambda *_, **__: saved["environment"])

    seq = list(responses or [
        {"classification": "PER", "confidence": 0.92, "needs_review": False, "evidence": ["personal_text"]},
        {"classification": "FIX", "confidence": 0.95, "needs_review": False, "evidence": ["generic_design"]},
    ])
    idx = {"n": 0}

    class QwenStub:
        system_prompt = SYSTEM_PROMPT
        oom_error = MemoryError

        def generate(self, *_args, **_kwargs):
            item = seq[min(idx["n"], len(seq) - 1)]
            idx["n"] += 1
            return json.dumps(item)

    monkeypatch.setattr(gpu_worker, "load_runtime", lambda *_a, **_k: Runtime((QwenStub(),), helpers(), (0,)))


def test_kaggle_both_input_layouts_missing_and_corrupted_blobs(tmp_path, monkeypatch, cohort):
    """Test TAR archive, dir-with-TAR, Kaggle auto-unpacked dir, missing blobs/, and corrupted blob."""
    bundle_dir, packed, saved = _build_challenge_bundle(tmp_path, cohort)
    digest = packed["bundle_sha256"]

    # Layout 1: Original TAR archive file
    tar_path = tmp_path / "c09-challenge.tar"
    with tarfile.open(tar_path, "w") as archive:
        for item in bundle_dir.iterdir():
            archive.add(item, arcname=item.name)

    stage_tar = tmp_path / "stage-tar"
    stage_tar.mkdir()
    info_tar = stage_and_verify(tar_path, stage_tar, digest)
    assert info_tar["blobs_verified"] >= 1 and info_tar["row_count"] == 2

    # Layout 1b: Directory containing a single .tar file (common Kaggle mount)
    tar_mount = tmp_path / "kaggle-tar-dir"
    tar_mount.mkdir()
    shutil.copy2(tar_path, tar_mount / "c09-challenge.tar")
    stage_tar_dir = tmp_path / "stage-tar-dir"
    stage_tar_dir.mkdir()
    info_tar_dir = stage_and_verify(tar_mount, stage_tar_dir, digest)
    assert info_tar_dir == info_tar

    # Layout 2: Kaggle automatically unpacked dataset directory
    unpacked_dir = tmp_path / "kaggle-auto-unpacked"
    shutil.copytree(bundle_dir, unpacked_dir)
    stage_unpacked = tmp_path / "stage-unpacked"
    stage_unpacked.mkdir()
    info_unpacked = stage_and_verify(unpacked_dir, stage_unpacked, digest)
    assert info_unpacked == info_tar

    # Negative guard 1: Missing blobs/ fails early before inference
    missing_blobs_dir = tmp_path / "kaggle-missing-blobs"
    shutil.copytree(bundle_dir, missing_blobs_dir)
    shutil.rmtree(missing_blobs_dir / "blobs")
    stage_missing = tmp_path / "stage-missing"
    stage_missing.mkdir()
    with pytest.raises(FileNotFoundError, match="Missing media blob"):
        stage_and_verify(missing_blobs_dir, stage_missing, digest)

    # Negative guard 2: Corrupted blob fails early before inference
    corrupt_dir = tmp_path / "kaggle-corrupt-blob"
    shutil.copytree(bundle_dir, corrupt_dir)
    blob_file = next((corrupt_dir / "blobs").glob("*.asset"))
    blob_file.write_bytes(blob_file.read_bytes() + b"corrupted")
    stage_corrupt = tmp_path / "stage-corrupt"
    stage_corrupt.mkdir()
    with pytest.raises(ValueError, match="Corrupted media blob"):
        stage_and_verify(corrupt_dir, stage_corrupt, digest)

    # Confirm both staged layouts execute Candidate A cleanly
    _mock_gpu_runtime(monkeypatch, saved)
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


def test_gpu_worker_native_live_progress_resume_and_clean_json_stdout(tmp_path, monkeypatch, capsys, cohort):
    """Verify native stderr live progress (fresh + resumed) and clean machine-readable JSON on stdout."""
    bundle_dir, packed, saved = _build_challenge_bundle(tmp_path, cohort)
    digest = packed["bundle_sha256"]
    _mock_gpu_runtime(monkeypatch, saved)

    ledger = {
        "bundle_sha256": digest,
        "row_count": 2,
        "max_rows": 1,
        "arms": {"v2-B": {"pending": None, "accepted": [], "released": []}},
    }

    # Attempt 1 (PARTIAL: 1/2) via CLI main() to verify stdout JSON integrity vs stderr progress
    t1 = attempt_ledger.reserve(ledger, "v2-B")
    out1 = tmp_path / t1["output"]
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "gpu_worker.py",
            "--bundle", str(bundle_dir),
            "--bundle-sha256", digest,
            "--ticket", json.dumps(t1),
            "--out", str(out1),
        ],
    )
    gpu_worker.main()
    cap1 = capsys.readouterr()

    # stdout must be strictly valid machine-readable JSON
    payload1 = json.loads(cap1.out.strip())
    assert payload1["status"] == "PARTIAL" and payload1["processed"] == 1
    assert payload1["predictions_sha256"] is None

    # stderr must include SETUP, committed progress bar, %, PER/FIX/FAILED, speed, elapsed, ETA, state
    assert "[C09 SETUP]" in cap1.err
    assert "1/2 (target 1)" in cap1.err
    assert "50.0%" in cap1.err
    assert "[##########----------]" in cap1.err
    assert "PER=1 FIX=0 FAILED=0" in cap1.err
    assert "speed=" in cap1.err and "rows/h" in cap1.err
    assert "elapsed=" in cap1.err and "ETA=" in cap1.err
    assert "[C09 INTERRUPTED]" in cap1.err

    attempt_ledger.accept(ledger, "v2-B", out1, payload1["attempt_sha256"])

    # Attempt 2 (RESUME: 1/2 -> 2/2 COMPLETED)
    t2 = attempt_ledger.reserve(ledger, "v2-B")
    out2 = tmp_path / t2["output"]
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "gpu_worker.py",
            "--bundle", str(bundle_dir),
            "--bundle-sha256", digest,
            "--ticket", json.dumps(t2),
            "--out", str(out2),
            "--resume-dir", str(out1),
        ],
    )
    gpu_worker.main()
    cap2 = capsys.readouterr()

    payload2 = json.loads(cap2.out.strip())
    assert payload2["status"] == "COMPLETED" and payload2["processed"] == 2 and payload2["new_rows"] == 1
    assert payload2["predictions_sha256"]
    assert "committed=1/2" in cap2.err
    assert "2/2" in cap2.err and "100.0%" in cap2.err
    assert "PER=1 FIX=1 FAILED=0" in cap2.err
    assert "[C09 COMPLETED]" in cap2.err
