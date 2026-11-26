"""Independent A07/A08 QA acceptance tests for the C08 quality benchmark (commit 1e9e2a1).

Adapts the original A07 audit cases to the updated C08 contract and independently
verifies the resolution of all three MAJOR and three MINOR A07 findings offline.
"""

from __future__ import annotations

import io
import json
import math
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from PIL import Image

from product_classifier.production_artifacts import inspect_checkpoint
from product_classifier.production_media import MediaResponseError
from product_classifier.remote_artifacts import json_bytes, sha256
from product_classifier.runtime_v2 import MODEL_REVISIONS, Runtime
from tests.parity.test_engine_v2 import helpers, model, verdict
from verification.c08 import attempt_ledger, benchmark, gpu_bundle, gpu_worker, media_snapshot, scoring
from verification.c08.predictions import POLICIES, prediction_rows


def _png_bytes(color=(12, 34, 56)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (16, 16), color).save(buf, format="PNG")
    return buf.getvalue()


def _jpeg_bytes(color=(200, 100, 50)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (32, 32), color).save(buf, format="JPEG", quality=90)
    return buf.getvalue()


def _synthetic_cohort():
    return {
        "version": 1,
        "cohort": "historical_benchmark_600",
        "entries": [
            {
                "job_row_index": 0,
                "sample_id": "QA_001",
                "original_row_index": 101,
                "historical_v1": "PER",
                "weight": 3.25,
                "original_human": "PER",
                "proposed_human": "PER",
                "source": {
                    "provider": "provider_a",
                    "title": "Custom Engraved Mug",
                    "product_type": "mug",
                    "size": "11oz",
                    "designs": "https://customer-secret.invalid/private-design-canary-0.png",
                    "thumbnail": "",
                },
            },
            {
                "job_row_index": 1,
                "sample_id": "QA_002",
                "original_row_index": 205,
                "historical_v1": "FIX",
                "weight": 9.75,
                "original_human": "PER",
                "proposed_human": "FIX",
                "source": {
                    "provider": "provider_b",
                    "title": "Standard Poster",
                    "product_type": "poster",
                    "size": "18x24",
                    "designs": "https://customer-secret.invalid/private-design-canary-1.png",
                    "thumbnail": "https://customer-secret.invalid/private-thumb-canary-1.png",
                },
            },
            {
                "job_row_index": 2,
                "sample_id": "QA_003",
                "original_row_index": 309,
                "historical_v1": "FIX",
                "weight": 7.0,
                "original_human": "FIX",
                "proposed_human": "FIX",
                "source": {
                    "provider": "provider_b",
                    "title": "Plain Tee",
                    "product_type": "shirt",
                    "size": "L",
                    "designs": "https://customer-secret.invalid/private-design-canary-2.png",
                    "thumbnail": "",
                },
            },
        ],
        "source_sha256": {
            "workbooks": {"original": "orig-hash", "reviewed": "rev-hash"},
            "root_csv": "root-hash",
            "final_v1": {},
        },
        "strict_design_subsets": 0,
        "proposed_changes": [
            {
                "sample_id": "QA_002",
                "original_row_index": 205,
                "original": "PER",
                "proposed": "FIX",
            }
        ],
    }


def _po_manifest(cohort):
    return {
        "version": 1,
        "label_set_id": "qa-po-v1",
        "workbook_sha256": cohort["source_sha256"]["workbooks"],
        "po_reference": "QA fixture PO sign-off",
        "decisions": [
            {
                "sample_id": "QA_002",
                "original_row_index": 205,
                "original": "PER",
                "proposed": "FIX",
                "final": "FIX",
            }
        ],
    }


def _pack_bundle(tmp_path, cohort, *, available_ids=("m00002", "m00003", "m00004")):
    cohort_hash = sha256(json_bytes(cohort))
    media_dir = tmp_path / "media"
    media_dir.mkdir(exist_ok=True)
    for idx, mid in enumerate(available_ids, start=1):
        (media_dir / f"{mid}.png").write_bytes(_png_bytes((20 * idx, 40 * idx, 60 * idx)))
    scope = {
        "version": 1,
        "cohort_sha256": cohort_hash,
        "eligible": ["m00001", "m00002", "m00003", "m00004"],
        "exceptions": {},
        "file_overrides": {},
        "approval_ref": "qa-scope-ref",
        "scope_note": "synthetic acceptance audit",
    }
    frozen = media_snapshot.freeze(cohort, cohort_hash, scope, media_dir)
    media_hash = sha256(json_bytes(frozen))
    approval = {
        "version": 1,
        "provider": "kaggle",
        "provider_permitted": True,
        "run_approval_ref": "qa-run-ref",
        "data_approval_ref": "qa-data-ref",
        "cohort_sha256": cohort_hash,
        "media_sha256": media_hash,
        "transfer": ["rows", "media", "checkpoints", "predictions"],
    }
    bundle_dir = tmp_path / "bundle"
    packed = gpu_bundle.pack(cohort, cohort_hash, frozen, media_hash, media_dir, approval, bundle_dir)
    return cohort_hash, media_hash, bundle_dir, packed


def test_independent_metric_oracle_and_po_confirmed_baseline_math():
    """Independently cross-check scoring.values() formulas and PO-confirmed V1 baseline math."""
    rows = [
        {"weight": 2.5},  # TP
        {"weight": 1.5},  # FP
        {"weight": 4.0},  # FN
        {"weight": 6.0},  # TN
        {"weight": 3.0},  # failed_PER
        {"weight": 5.0},  # failed_FIX
    ]
    labels = ["PER", "FIX", "PER", "FIX", "PER", "FIX"]
    preds = [
        {"classification": "PER"},
        {"classification": "PER"},
        {"classification": "FIX"},
        {"classification": "FIX"},
        {"classification": None},
        {"classification": None},
    ]

    raw = scoring.values(rows, labels, preds, weighted=False)
    assert raw["confusion"] == {"TP": 1, "FP": 1, "FN": 1, "TN": 1}
    assert raw["failed_by_human"] == {"PER": 1, "FIX": 1}
    assert math.isclose(raw["coverage"], 4 / 6)
    assert math.isclose(raw["all_cohort"]["recall"], 1 / 3)
    assert math.isclose(raw["all_cohort"]["f1"], 2 / 5)

    weighted = scoring.values(rows, labels, preds, weighted=True)
    assert weighted["confusion"] == {"TP": 2.5, "FP": 1.5, "FN": 4.0, "TN": 6.0}
    assert math.isclose(weighted["coverage"], 14.0 / 22.0)
    assert math.isclose(weighted["all_cohort"]["recall"], 2.5 / 9.5)
    assert math.isclose(weighted["all_cohort"]["f1"], 5.0 / 13.5)

    # PO-confirmed V1 baseline raw & weighted algebraic cross-check
    tp_w, fp_w, fn_orig, tn_orig, total_w = 492.885692, 21.114308, 654.124881, 2713.875119, 3882.0
    reported_acc, reported_prec, reported_rec, reported_f1 = 0.83042024, 0.95892158, 0.43615114, 0.59958845
    assert math.isclose(tp_w / (tp_w + fp_w), reported_prec, abs_tol=1e-8)
    delta_from_acc = reported_acc * total_w - (tp_w + tn_orig)
    delta_from_rec = (tp_w + fn_orig) - (tp_w / reported_rec)
    assert math.isclose(delta_from_acc, delta_from_rec, abs_tol=5e-5)
    assert math.isclose(2 * reported_prec * reported_rec / (reported_prec + reported_rec), reported_f1, abs_tol=1e-7)


def test_gpu_bundle_exhaustive_no_leakage_across_all_packed_files(tmp_path):
    """Scan every file in a packed GPU bundle for ground-truth, weight, or customer URL leakage."""
    cohort = _synthetic_cohort()
    _, _, bundle_dir, packed = _pack_bundle(tmp_path, cohort)

    for forbidden_module in ("cohort.py", "scoring.py", "benchmark.py", "attempt_ledger.py"):
        assert not (bundle_dir / f"verification/c08/{forbidden_module}").exists()

    for path in bundle_dir.rglob("*"):
        if not path.is_file():
            continue
        raw = path.read_bytes()
        assert b"customer-secret.invalid" not in raw
        assert b"private-design-canary" not in raw
        assert b"private-thumb-canary" not in raw

    for json_name in ("bundle.json", "input.json", "media.json"):
        text = (bundle_dir / json_name).read_text(encoding="utf-8")
        for forbidden in ("original_human", "proposed_human", "historical_v1", '"weight"'):
            assert forbidden not in text

    tampered = json.loads((bundle_dir / "input.json").read_text(encoding="utf-8"))
    tampered["entries"][0]["original_human"] = "PER"
    tampered_bytes = json_bytes(tampered)
    (bundle_dir / "input.json").write_bytes(tampered_bytes)
    manifest = json.loads((bundle_dir / "bundle.json").read_text(encoding="utf-8"))
    manifest["files"]["input.json"] = sha256(tampered_bytes)
    forged = json_bytes(manifest)
    (bundle_dir / "bundle.json").write_bytes(forged)
    with pytest.raises(ValueError, match="label-free schema"):
        gpu_worker.load_bundle(bundle_dir, sha256(forged))
    assert packed["rows"] == 3


def test_a07_major_resolutions_ledger_media_strata_sqlite_fingerprint_and_resume(tmp_path, monkeypatch):
    """Verify MAJOR-01, MAJOR-02, MAJOR-03 end-to-end:
    - Row 0 has no_decodable_media, Row 1 falls back to thumbnail (degraded), Row 2 has full design.
    - Attempt ledger locks fixed chunk budget (max_rows=1 -> 2), prevents duplicate pending tickets.
    - V2 SQLite checkpoint is backed up and bound to media_sha256 (not input_sha256).
    - evaluate() reports media_cohorts, failed_by_cause, excluded weights, and separated technical_errors.
    """
    cohort = _synthetic_cohort()
    # m00001 (row 0 design) missing -> no_decodable_media
    # m00002 (row 1 design) missing, m00003 (row 1 thumbnail) present -> degraded_media_or_thumbnail
    # m00004 (row 2 design) present -> full_designs_available
    cohort_hash, media_hash, bundle_dir, packed = _pack_bundle(
        tmp_path, cohort, available_ids=("m00003", "m00004")
    )
    digest = packed["bundle_sha256"]

    torch_stub = SimpleNamespace(cuda=SimpleNamespace(synchronize=Mock()))
    monkeypatch.setitem(sys.modules, "torch", torch_stub)
    monkeypatch.setenv("HF_HUB_OFFLINE", "0")
    monkeypatch.setenv("TRANSFORMERS_OFFLINE", "0")
    monkeypatch.setattr(gpu_worker, "prepare_runtime", lambda *_: {"fixture": True})
    monkeypatch.setattr(gpu_worker, "environment", lambda *_, **__: {"gpu": 0, "packages": {}})

    infer_calls = []

    def fake_load_runtime(_config, legacy):
        def infer(*_args, **_kwargs):
            infer_calls.append("v1" if legacy else "v2")
            return ({"label": "fixed", "confidence": 0.9}, "") if legacy else verdict()

        qwen = SimpleNamespace(oom_error=MemoryError, infer=infer) if legacy else model(infer)
        return Runtime((qwen,), helpers(), (0,))

    monkeypatch.setattr(gpu_worker, "load_runtime", fake_load_runtime)

    ledger = {
        "bundle_sha256": digest,
        "row_count": 3,
        "max_rows": 2,
        "arms": {arm: {"pending": None, "accepted": [], "released": []} for arm in ("v1", "v2")},
    }
    finals = {}
    pred_hashes = {}
    for arm in ("v1", "v2"):
        t1 = attempt_ledger.reserve(ledger, arm, max_rows=2)
        # Duplicate reserve while pending must fail (MAJOR-03)
        with pytest.raises(ValueError, match="outstanding attempt"):
            attempt_ledger.reserve(ledger, arm, max_rows=2)

        out1 = tmp_path / t1["output"]
        res1 = gpu_worker.attempt(bundle_dir, digest, arm, out1, t1["max_rows"], ticket=t1)
        assert res1["status"] == "PARTIAL" and res1["processed"] == 2
        attempt_ledger.accept(ledger, arm, out1, res1["attempt_sha256"])

        if arm == "v2":
            # Verify SQLite checkpoint binds media_revision to media_sha256 and rejects input_sha256 alias (MAJOR-02)
            bundled_sources = [row["source"] for row in json.loads((bundle_dir / "input.json").read_bytes())["entries"]]
            ckpt_path = out1 / "checkpoint.sqlite3"
            inspect_checkpoint(ckpt_path, {"qwen_devices": [0], "input_sha256": media_hash}, bundled_sources, "PARTIAL")
            input_hash = json.loads((bundle_dir / "bundle.json").read_bytes())["files"]["input.json"]
            with pytest.raises(ValueError):
                inspect_checkpoint(
                    ckpt_path, {"qwen_devices": [0], "input_sha256": input_hash}, bundled_sources, "PARTIAL"
                )

        t2 = attempt_ledger.reserve(ledger, arm)
        out2 = tmp_path / t2["output"]
        res2 = gpu_worker.attempt(
            bundle_dir,
            digest,
            arm,
            out2,
            t2["max_rows"],
            resume=out1,
            resume_sha256=t2["parent_attempt_sha256"],
            ticket=t2,
        )
        assert res2["status"] == "COMPLETED" and res2["new_rows"] == 1
        assert res2["predictions_sha256"]
        attempt_ledger.accept(ledger, arm, out2, res2["attempt_sha256"])
        finals[arm] = json.loads((out2 / "predictions.json").read_bytes())
        pred_hashes[arm] = res2["predictions_sha256"]

    # Row 0 failed (no_decodable_media) and was NOT retried on resume; rows 1 & 2 inferred once each
    assert infer_calls.count("v1") == 2 and infer_calls.count("v2") == 2

    # Verify GPU import verification + evaluation (MAJOR-01 & MAJOR-02)
    benchmark.verify_gpu_import(finals["v1"], finals["v2"], bundle_dir / "bundle.json")
    report = scoring.evaluate(cohort, cohort_hash, finals["v1"], finals["v2"], _po_manifest(cohort))
    po = report["label_sets"]["po_confirmed"]
    assert set(po["media_cohorts"]) == {
        "full_designs_available",
        "degraded_media_or_thumbnail",
        "no_decodable_media",
    }
    assert po["media_cohorts"]["full_designs_available"]["v2"]["raw"]["total"] == 1
    assert po["media_cohorts"]["degraded_media_or_thumbnail"]["v2"]["raw"]["total"] == 1
    assert po["media_cohorts"]["no_decodable_media"]["v2"]["raw"]["failed"] == 1
    assert po["failed_by_cause"]["v2"]["media_unavailable"]["rows"] == 1
    assert po["failed_by_cause"]["v2"]["media_unavailable"]["weight"] == pytest.approx(3.25)
    assert po["failed_by_cause"]["v2"]["inference_or_runtime_error"]["rows"] == 0
    assert po["paired_classified"]["excluded"]["either"]["weight"] == pytest.approx(3.25)
    assert po["paired_classified"]["excluded"]["either"]["human_labels"]["PER"]["weight"] == pytest.approx(3.25)
    assert report["technical_errors"]["v2"]["completed"] == {"MEDIA_ERROR": 1}
    assert report["technical_errors"]["v2"]["failed"] == {"MEDIA_ERROR": 1, "NO_DECODABLE_MEDIA": 1}
    assert report["runs"]["v1"]["timing"]["cache_on_resume"] == "v1_image_cache_restored"
    assert report["runs"]["v2"]["timing"]["cache_on_resume"] == "v2_memory_caches_cold"
    assert len(report["runs"]["v2"]["timing"]["setup_by_attempt"]) == 2


def test_prediction_rows_and_evaluate_reject_policy_revision_and_chunk_mismatch():
    """Verify MAJOR-02 & MAJOR-03 guards in evaluate() and prediction_rows()."""
    cohort = _synthetic_cohort()
    valid_rows = [
        {
            "job_row_index": i,
            "sample_id": entry["sample_id"],
            "original_row_index": entry["original_row_index"],
            "status": "completed",
            "classification": "FIX",
            "media_cohort": "full_designs_available",
            "errors": [],
            "source_used": "designs",
        }
        for i, entry in enumerate(cohort["entries"])
    ]
    assert len(prediction_rows(valid_rows, cohort, complete=True)) == 3

    with pytest.raises(ValueError, match="account for every row"):
        prediction_rows(valid_rows[:2], cohort, complete=True)

    # Thumbnail source cannot claim full_designs_available
    bad_cohort_row = [dict(valid_rows[0], source_used="thumbnail"), *valid_rows[1:]]
    with pytest.raises(ValueError, match="Invalid or duplicate"):
        prediction_rows(bad_cohort_row, cohort, complete=True)

    base = {
        "cohort_sha256": "c-hash",
        "media_sha256": "m-hash",
        "environment": {"gpu": "T4"},
        "model_revisions": MODEL_REVISIONS,
        "source_sha256": "s-hash",
        "commit": "1e9e2a1",
        "bundle_sha256": "b-hash",
        "input_sha256": "i-hash",
        "chunk_boundaries": [3],
        "rows": valid_rows,
    }
    v1_run = dict(base, engine="v1", policy=POLICIES["v1"])
    v2_run = dict(base, engine="v2", policy=POLICIES["v2"])

    # Unpinned model_revisions rejected even if identical on both arms (MAJOR-02)
    with pytest.raises(ValueError, match="pinned models and policy"):
        scoring.evaluate(
            cohort,
            "c-hash",
            dict(v1_run, model_revisions={"qwen": "forged"}),
            dict(v2_run, model_revisions={"qwen": "forged"}),
            _po_manifest(cohort),
        )

    # Altered policy rejected (MAJOR-02)
    with pytest.raises(ValueError, match="pinned models and policy"):
        scoring.evaluate(cohort, "c-hash", v1_run, dict(v2_run, policy={"version": "forged"}), _po_manifest(cohort))

    # Mismatched chunk boundaries rejected (MAJOR-03)
    with pytest.raises(ValueError, match="chunk boundaries"):
        scoring.evaluate(
            cohort, "c-hash", v1_run, dict(v2_run, chunk_boundaries=[2, 3]), _po_manifest(cohort)
        )


def test_minor03_media_snapshot_granular_reasons_atomic_publish_and_truncated_jpeg(tmp_path, monkeypatch):
    """Verify MINOR-03: granular fetch error reasons, atomic download publish, and strict JPEG check."""
    cohort = _synthetic_cohort()
    cohort_hash = sha256(json_bytes(cohort))
    full_jpeg = _jpeg_bytes()
    truncated_jpeg = full_jpeg[: len(full_jpeg) // 2]

    (tmp_path / "m00001.jpg").write_bytes(truncated_jpeg)
    (tmp_path / "m00002.jpg").write_bytes(full_jpeg)

    transport = Mock()
    transport.fetch.side_effect = [
        MediaResponseError("not_found", "404"),
        MediaResponseError("rate_limited", "429"),
    ]
    monkeypatch.setattr(media_snapshot, "ApprovedMedia", Mock(return_value=transport))

    scope = {
        "version": 1,
        "cohort_sha256": cohort_hash,
        "eligible": ["m00001", "m00002", "m00003", "m00004"],
        "exceptions": {},
        "file_overrides": {},
        "approval_ref": "qa-minor03",
        "scope_note": "check granular fetch reasons",
        "fetch_approval_ref": "qa-fetch-ref",
        "fetch_hosts": ["customer-secret.invalid"],
    }
    frozen = media_snapshot.freeze(cohort, cohort_hash, scope, tmp_path, fetch_missing=True)
    assert frozen["entries"]["m00001"] == {"status": "unavailable", "reason": "corrupt"}
    assert frozen["entries"]["m00002"]["status"] == "available"
    assert frozen["entries"]["m00003"] == {"status": "unavailable", "reason": "not_found"}
    assert frozen["entries"]["m00004"] == {"status": "unavailable", "reason": "rate_limited"}
    # No leftover temporary download files
    assert not list(tmp_path.glob(".c08-download-*"))
