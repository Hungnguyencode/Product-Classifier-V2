"""Adversarial and invariant tests for hardened oracle validators (Task A01 / A01b).

NOTE: These tests verify the oracle validators and synthetic scenarios ONLY.
They do NOT execute or validate the AI Engine.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.fixture_checks.oracle_validators import (
    check_log_redaction,
    merge_checkpoint_legacy_v1,
    merge_checkpoint_v2_idempotent,
    rebuild_image_cache_legacy_v1,
    sanitize_spreadsheet_cell,
    validate_conservation,
    validate_mock_progress_scenario,
    validate_row_result_invariant,
)
from tests.fixtures.synthetic.generator import SYNTHETIC_VALID_ROWS

MOCK_PROGRESS_PATH = Path(__file__).resolve().parents[1] / "fixtures" / "synthetic" / "mock_backend_progress.json"


def _make_v2_complete_results() -> list[dict]:
    return [
        {
            **row,
            "row_index": idx,
            "status": "failed" if idx == 5 else "completed",
            "classification": "" if idx == 5 else ("PER" if idx % 2 == 0 else "FIX"),
            "needs_review": idx == 5,
        }
        for idx, row in enumerate(SYNTHETIC_VALID_ROWS)
    ]


def _make_v1_complete_results() -> list[dict]:
    return [
        {
            **row,
            "row_index": idx,
            "status": "failed" if idx == 5 else "classified",
            "classification": "" if idx == 5 else ("personalized" if idx % 2 == 0 else "fixed"),
            "review_required": idx == 5,
        }
        for idx, row in enumerate(SYNTHETIC_VALID_ROWS)
    ]


# --- Finding 6: Strict V1 legacy vs V2 public vocabulary separation ---

def test_finding6_strict_vocabulary_separation() -> None:
    # Valid V2 public records
    assert validate_row_result_invariant(
        {"row_index": 0, "status": "completed", "classification": "PER", "needs_review": False},
        schema_mode="v2_public",
    ) == []
    assert validate_row_result_invariant(
        {"row_index": 1, "status": "failed", "classification": None, "needs_review": True},
        schema_mode="v2_public",
    ) == []

    # Valid V1 legacy records
    assert validate_row_result_invariant(
        {"row_index": 0, "status": "classified", "classification": "personalized", "review_required": False},
        schema_mode="v1_legacy",
    ) == []
    assert validate_row_result_invariant(
        {"row_index": 1, "status": "failed", "classification": "", "review_required": True},
        schema_mode="v1_legacy",
    ) == []

    # Cross-vocabulary contamination MUST be rejected in both directions
    assert validate_row_result_invariant(
        {"row_index": 0, "status": "classified", "classification": "personalized", "review_required": False},
        schema_mode="v2_public",
    )
    assert validate_row_result_invariant(
        {"row_index": 0, "status": "completed", "classification": "PER", "needs_review": False},
        schema_mode="v1_legacy",
    )
    assert validate_row_result_invariant(
        {"row_index": 0, "status": "completed", "classification": "PER", "review_required": False},
        schema_mode="v2_public",
    )
    assert validate_row_result_invariant(
        {"row_index": 0, "status": "classified", "classification": "fixed", "needs_review": False},
        schema_mode="v1_legacy",
    )
    # Legacy V1 failed requires empty string "", not None
    assert validate_row_result_invariant(
        {"row_index": 0, "status": "failed", "classification": None},
        schema_mode="v1_legacy",
    )


# --- Finding 1: Missing or mutated original input fields ---

def test_finding1_rejects_missing_or_mutated_original_fields() -> None:
    complete_v2 = _make_v2_complete_results()
    assert validate_conservation(SYNTHETIC_VALID_ROWS, complete_v2, job_completed=True, schema_mode="v2_public") == []

    complete_v1 = _make_v1_complete_results()
    assert validate_conservation(SYNTHETIC_VALID_ROWS, complete_v1, job_completed=True, schema_mode="v1_legacy") == []

    # Missing a single original field must fail
    missing_field = [dict(r) for r in complete_v2]
    del missing_field[0]["designs"]
    errs = validate_conservation(SYNTHETIC_VALID_ROWS, missing_field, job_completed=True, schema_mode="v2_public")
    assert any("missing required original field 'designs'" in e for e in errs)

    # Record with only row_index/status/classification (missing all 6 fields) must fail
    bare_record = [{"row_index": idx, "status": "completed", "classification": "PER"} for idx in range(len(SYNTHETIC_VALID_ROWS))]
    errs_bare = validate_conservation(SYNTHETIC_VALID_ROWS, bare_record, job_completed=True, schema_mode="v2_public")
    assert len(errs_bare) >= 6 * len(SYNTHETIC_VALID_ROWS)

    # Mutated original field must fail
    mutated = [dict(r) for r in complete_v2]
    mutated[0]["title"] = "TAMPERED"
    assert validate_conservation(SYNTHETIC_VALID_ROWS, mutated, job_completed=True, schema_mode="v2_public")


# --- Finding 2: Boolean row_index and invalid index types ---

def test_finding2_rejects_boolean_and_invalid_row_indices() -> None:
    assert validate_row_result_invariant(
        {"row_index": True, "status": "completed", "classification": "PER"},
        schema_mode="v2_public",
    )
    assert validate_row_result_invariant(
        {"row_index": False, "status": "completed", "classification": "FIX"},
        schema_mode="v2_public",
    )
    assert validate_row_result_invariant(
        {"row_index": "0", "status": "completed", "classification": "PER"},
        schema_mode="v2_public",
    )
    assert validate_row_result_invariant(
        {"row_index": 0.0, "status": "completed", "classification": "PER"},
        schema_mode="v2_public",
    )

    bool_idx_results = _make_v2_complete_results()
    bool_idx_results[0]["row_index"] = False
    bool_idx_results[1]["row_index"] = True
    errs = validate_conservation(SYNTHETIC_VALID_ROWS, bool_idx_results, job_completed=True, schema_mode="v2_public")
    assert any("type=bool" in e for e in errs)


# --- Finding 3: Non-tautological interrupted conservation ---

def test_finding3_interrupted_conservation_requires_independent_pending() -> None:
    partial = _make_v2_complete_results()[:2]

    # Tautological call without pending_count or pending_indices MUST fail
    errs_missing = validate_conservation(SYNTHETIC_VALID_ROWS, partial, job_completed=False, schema_mode="v2_public")
    assert any("requires independent pending_count or pending_indices" in e for e in errs_missing)

    # Valid independent pending_count and pending_indices
    assert validate_conservation(
        SYNTHETIC_VALID_ROWS, partial, job_completed=False, schema_mode="v2_public", pending_count=4
    ) == []
    assert validate_conservation(
        SYNTHETIC_VALID_ROWS,
        partial,
        job_completed=False,
        schema_mode="v2_public",
        pending_count=4,
        pending_indices=[2, 3, 4, 5],
    ) == []

    # Wrong pending_count must fail
    assert validate_conservation(
        SYNTHETIC_VALID_ROWS, partial, job_completed=False, schema_mode="v2_public", pending_count=3
    )
    # Boolean pending_count must fail
    assert validate_conservation(
        SYNTHETIC_VALID_ROWS, partial, job_completed=False, schema_mode="v2_public", pending_count=True
    )
    # Overlapping pending_indices must fail
    assert validate_conservation(
        SYNTHETIC_VALID_ROWS, partial, job_completed=False, schema_mode="v2_public", pending_indices=[1, 2, 3, 4]
    )
    # Missing index in processed U pending_indices must fail
    assert validate_conservation(
        SYNTHETIC_VALID_ROWS, partial, job_completed=False, schema_mode="v2_public", pending_indices=[2, 3, 4]
    )
    # Boolean inside pending_indices must fail
    assert validate_conservation(
        SYNTHETIC_VALID_ROWS, partial, job_completed=False, schema_mode="v2_public", pending_indices=[True, 2, 3, 4]
    )


# --- Finding 4: Legacy V1 failed->classified upgrade & cache last-wins vs V2 merge ---

def test_finding4_legacy_v1_merge_upgrade_and_cache_last_wins() -> None:
    # 1. Flattened fixture records (explicitly declared record_format="flattened")
    flattened_records = [
        {
            "row_index": 0,
            "status": "failed",
            "classification": "",
            "details": [
                {"img_sha256": "sha_k0", "label": "uncertain", "error": "CUDA_OOM"},
                {"img_sha256": "sha_invalid_lbl", "label": "PER", "error": ""},
                {"image_key": "legacy_wrong_field_name", "label": "fixed", "error": ""},
            ],
        },
        {
            "row_index": 0,
            "status": "classified",
            "classification": "personalized",
            "details": [{"img_sha256": "sha_k0", "label": "personalized", "reason": "r1", "error": ""}],
        },
        {
            "row_index": 0,
            "status": "classified",
            "classification": "fixed",
            "details": [{"img_sha256": "sha_k0", "label": "fixed", "reason": "r2", "error": ""}],
        },
        {
            "row_index": 1,
            "status": "classified",
            "classification": "fixed",
            "details": [{"img_sha256": "sha_k1", "label": "fixed", "reason": "r3", "error": ""}],
        },
        {
            "row_index": 1,
            "status": "failed",
            "classification": "",
            "details": [{"img_sha256": "sha_k1", "label": "uncertain", "error": "HTTP_404"}],
        },
    ]

    merged = merge_checkpoint_legacy_v1(flattened_records, record_format="flattened")
    assert len(merged) == 2
    assert merged[0]["status"] == "classified"
    assert merged[0]["classification"] == "personalized"
    assert merged[1]["status"] == "classified"
    assert merged[1]["classification"] == "fixed"

    # Cache rebuild: last-wins by img_sha256, skipping error details, invalid labels, and wrong key names
    cache = rebuild_image_cache_legacy_v1(flattened_records, record_format="flattened")
    assert set(cache.keys()) == {"sha_k0", "sha_k1"}
    assert cache["sha_k0"]["reason"] == "r2"
    assert cache["sha_k1"]["reason"] == "r3"

    # Reject format confusion between raw_checkpoint and flattened
    with pytest.raises(ValueError):
        merge_checkpoint_legacy_v1(flattened_records, record_format="raw_checkpoint")

    # Legacy merge rejects V2 vocabulary
    with pytest.raises(ValueError):
        merge_checkpoint_legacy_v1(
            [{"row_index": 0, "status": "completed", "classification": "PER"}],
            record_format="flattened",
        )

    # V2 merge handles failed->completed upgrade separately and rejects V1 vocabulary
    v2_merged = merge_checkpoint_v2_idempotent(
        existing=[{"job_id": "j1", "row_index": 0, "status": "failed", "classification": ""}],
        incoming=[{"job_id": "j1", "row_index": 0, "status": "completed", "classification": "PER"}],
    )
    assert v2_merged[0]["status"] == "completed"
    assert v2_merged[0]["classification"] == "PER"

    with pytest.raises(ValueError):
        merge_checkpoint_v2_idempotent(
            existing=[{"job_id": "j1", "row_index": 0, "status": "classified", "classification": "personalized"}],
            incoming=[],
        )


def test_legacy_v1_oracle_matches_actual_engine_checkpoint_schema(tmp_path: Path) -> None:
    """Regression test aligning oracle merge & cache rebuild with actual C02 CheckpointStore schema."""
    from product_classifier.checkpoint import CheckpointStore
    from product_classifier.dataset import load_dataset
    from tests.fixtures.synthetic.generator import generate_all

    artifacts = generate_all(tmp_path / "fx")
    csv_path = tmp_path / "fx" / artifacts["input_csv_semicolon_bom"]["rel_path"]
    dataset = load_dataset(csv_path)

    out_dir = tmp_path / "engine_out"
    store = CheckpointStore(dataset, run_signature="test_sig_v1", output_dir=out_dir)

    # Append 3 raw engine checkpoint records for row 0 (failed -> personalized -> fixed)
    store.append(
        0,
        {
            "status": "failed",
            "classification": "",
            "review_required": True,
            "details": [
                {"img_sha256": "sha_engine_0", "label": "uncertain", "error": "CUDA_OOM"},
                {"img_sha256": "sha_invalid_v2_label", "label": "PER", "error": ""},
            ],
        },
    )
    store.append(
        0,
        {
            "status": "classified",
            "classification": "personalized",
            "review_required": False,
            "details": [
                {"img_sha256": "sha_engine_0", "label": "personalized", "reason": "from_r1", "error": ""},
            ],
        },
    )
    store.append(
        0,
        {
            "status": "classified",
            "classification": "fixed",
            "review_required": False,
            "details": [
                {"img_sha256": "sha_engine_0", "label": "fixed", "reason": "from_r2", "error": ""},
                {"img_sha256": "sha_uncertain_ok", "label": "uncertain", "reason": "valid_uncertain", "error": ""},
            ],
        },
    )

    # Restore via actual engine CheckpointStore
    restored_store = CheckpointStore(dataset, run_signature="test_sig_v1", output_dir=out_dir)
    engine_cache: dict = {}
    restored_store.restore(engine_cache)

    # Restore via oracle on the exact same raw JSONL lines
    raw_records = [
        json.loads(line)
        for line in (out_dir / "results.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    oracle_merged = merge_checkpoint_legacy_v1(raw_records, record_format="raw_checkpoint")
    oracle_cache = rebuild_image_cache_legacy_v1(raw_records, record_format="raw_checkpoint")

    # Oracle and actual engine must agree 100%
    assert len(oracle_merged) == 1
    assert oracle_merged[0]["result"] == restored_store.results[0]
    assert oracle_cache == engine_cache
    assert set(oracle_cache.keys()) == {"sha_engine_0", "sha_uncertain_ok"}
    assert oracle_cache["sha_engine_0"]["reason"] == "from_r2"

    # Raw checkpoint records must be rejected if passed as flattened
    with pytest.raises(ValueError):
        rebuild_image_cache_legacy_v1(raw_records, record_format="flattened")


# --- Finding 5: Progress validation negative counts, booleans, sequencing & transitions ---

def test_finding5_progress_validation_rejects_negative_bool_and_illegal_transitions() -> None:
    data = json.loads(MOCK_PROGRESS_PATH.read_text(encoding="utf-8"))
    assert len(data["scenarios"]) == 4
    for scenario in data["scenarios"]:
        assert validate_mock_progress_scenario(scenario) == []

    # Negative category count that still sums to completed (per=3, fix=-1, failed=0 -> completed=2)
    neg_count = {
        "id": "BAD-NEG",
        "total_rows": 6,
        "events": [
            {"seq": 1, "state": "RUNNING", "completed": 2, "per": 3, "fix": -1, "failed": 0, "export_mode": "partial"}
        ],
    }
    assert validate_mock_progress_scenario(neg_count)

    # Boolean count
    bool_count = {
        "id": "BAD-BOOL",
        "total_rows": 6,
        "events": [
            {"seq": 1, "state": "RUNNING", "completed": True, "per": True, "fix": 0, "failed": 0, "export_mode": "partial"}
        ],
    }
    assert validate_mock_progress_scenario(bool_count)

    # Non-increasing sequence numbers
    bad_seq = {
        "id": "BAD-SEQ",
        "total_rows": 6,
        "events": [
            {"seq": 2, "state": "RUNNING", "completed": 1, "per": 1, "fix": 0, "failed": 0, "export_mode": "partial"},
            {"seq": 2, "state": "RUNNING", "completed": 2, "per": 2, "fix": 0, "failed": 0, "export_mode": "partial"},
        ],
    }
    assert validate_mock_progress_scenario(bad_seq)

    # Illegal transition out of terminal state COMPLETED -> RUNNING
    post_terminal = {
        "id": "BAD-TERMINAL",
        "total_rows": 2,
        "events": [
            {"seq": 1, "state": "RUNNING", "completed": 1, "per": 1, "fix": 0, "failed": 0, "export_mode": "partial"},
            {"seq": 2, "state": "COMPLETED", "completed": 2, "per": 2, "fix": 0, "failed": 0, "export_mode": "completed"},
            {"seq": 3, "state": "RUNNING", "completed": 2, "per": 2, "fix": 0, "failed": 0, "export_mode": "partial"},
        ],
    }
    assert validate_mock_progress_scenario(post_terminal)

    # Illegal direct jump CREATED -> COMPLETED with total_rows > 0
    direct_jump = {
        "id": "BAD-JUMP",
        "total_rows": 2,
        "events": [
            {"seq": 1, "state": "CREATED", "completed": 0, "per": 0, "fix": 0, "failed": 0, "export_mode": "none"},
            {"seq": 2, "state": "COMPLETED", "completed": 2, "per": 2, "fix": 0, "failed": 0, "export_mode": "completed"},
        ],
    }
    assert validate_mock_progress_scenario(direct_jump)

    # Fake COMPLETED when completed < total
    fake_success = {
        "id": "BAD-FAKE-COMPLETE",
        "total_rows": 6,
        "events": [
            {"seq": 1, "state": "COMPLETED", "completed": 2, "per": 1, "fix": 1, "failed": 0, "export_mode": "completed"}
        ],
    }
    assert validate_mock_progress_scenario(fake_success)


# --- Finding 7: Malformed, contradictory, and export/log security checks ---

def test_finding7_malformed_and_contradictory_records_rejected() -> None:
    assert validate_row_result_invariant("not_a_dict", schema_mode="v2_public")  # type: ignore[arg-type]
    assert validate_row_result_invariant({"row_index": 0, "status": "failed", "classification": "FIX"}, schema_mode="v2_public")
    assert validate_row_result_invariant({"row_index": 0, "status": "failed", "classification": "fixed"}, schema_mode="v1_legacy")
    assert validate_row_result_invariant({"row_index": 0, "status": "completed", "classification": "needs_review"}, schema_mode="v2_public")
    assert validate_row_result_invariant({"row_index": 0, "status": "classified", "classification": "uncertain"}, schema_mode="v1_legacy")
    assert validate_row_result_invariant({"row_index": 0, "status": "completed", "classification": "PER", "needs_review": "yes"}, schema_mode="v2_public")
    assert validate_row_result_invariant({"row_index": 0, "status": "classified", "classification": "fixed", "review_required": 1}, schema_mode="v1_legacy")


def test_formula_injection_sanitization_and_log_redaction() -> None:
    assert sanitize_spreadsheet_cell('=HYPERLINK("https://evil.example.invalid","x")').startswith("'=")
    assert sanitize_spreadsheet_cell("+1+1") == "'+1+1"
    assert sanitize_spreadsheet_cell("-2+3") == "'-2+3"
    assert sanitize_spreadsheet_cell("@SUM(A1:A2)") == "'@SUM(A1:A2)"
    assert sanitize_spreadsheet_cell("Normal Title") == "Normal Title"

    clean_log = "job_id=job_synth_001 row_index=5 status=failed error_code=HTTP_404"
    assert check_log_redaction(clean_log) == []

    leaked_log = "row=0 url=https://cdn.example.invalid/x?token=secret123 OCR_RAW_NAME: Nguyen"
    assert len(check_log_redaction(leaked_log)) >= 2
