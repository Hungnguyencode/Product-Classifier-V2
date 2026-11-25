"""Tests validating the invariant oracle structure and mock progress contracts (Task A01).

NOTE: These tests verify the oracle validators and synthetic scenarios ONLY.
They do NOT execute or validate the AI Engine.
"""

from __future__ import annotations

import json
from pathlib import Path

from tests.fixture_checks.oracle_validators import (
    check_log_redaction,
    merge_checkpoint_idempotent,
    sanitize_spreadsheet_cell,
    validate_conservation,
    validate_mock_progress_scenario,
    validate_row_result_invariant,
)
from tests.fixtures.synthetic.generator import SYNTHETIC_VALID_ROWS

MOCK_PROGRESS_PATH = Path(__file__).resolve().parents[1] / "fixtures" / "synthetic" / "mock_backend_progress.json"


def test_row_result_label_and_status_separation() -> None:
    assert validate_row_result_invariant({"row_index": 0, "status": "completed", "classification": "PER", "needs_review": False}) == []
    assert validate_row_result_invariant({"row_index": 1, "status": "completed", "classification": "FIX", "needs_review": True}) == []
    assert validate_row_result_invariant({"row_index": 2, "status": "failed", "classification": "", "needs_review": False}) == []
    assert validate_row_result_invariant({"row_index": 3, "status": "failed", "classification": None}) == []

    # Violations must be caught
    assert validate_row_result_invariant({"row_index": 4, "status": "failed", "classification": "FIX"})
    assert validate_row_result_invariant({"row_index": 5, "status": "completed", "classification": "needs_review"})
    assert validate_row_result_invariant({"row_index": 6, "status": "completed", "classification": ""})


def test_conservation_and_original_field_preservation() -> None:
    complete_results = [
        {**row, "row_index": idx, "status": "failed" if idx == 5 else "completed", "classification": "" if idx == 5 else ("PER" if idx % 2 == 0 else "FIX")}
        for idx, row in enumerate(SYNTHETIC_VALID_ROWS)
    ]
    assert validate_conservation(SYNTHETIC_VALID_ROWS, complete_results, job_completed=True) == []

    # Mutated original field must fail
    mutated = [dict(r) for r in complete_results]
    mutated[0]["title"] = "TAMPERED"
    assert validate_conservation(SYNTHETIC_VALID_ROWS, mutated, job_completed=True)

    # Missing row in completed job must fail, but passes as interrupted partial job
    partial = complete_results[:2]
    assert validate_conservation(SYNTHETIC_VALID_ROWS, partial, job_completed=True)
    assert validate_conservation(SYNTHETIC_VALID_ROWS, partial, job_completed=False) == []


def test_idempotent_checkpoint_merge() -> None:
    existing = [
        {"job_id": "job_1", "row_index": 0, "classification": "PER", "status": "completed"},
        {"job_id": "job_1", "row_index": 1, "classification": "FIX", "status": "completed"},
    ]
    incoming = [
        {"job_id": "job_1", "row_index": 1, "classification": "PER", "status": "completed"},  # duplicate, must not overwrite
        {"job_id": "job_1", "row_index": 2, "classification": "FIX", "status": "completed"},
    ]
    merged = merge_checkpoint_idempotent(existing, incoming)
    assert [r["row_index"] for r in merged] == [0, 1, 2]
    assert merged[1]["classification"] == "FIX", "First valid checkpoint result must be preserved"


def test_formula_injection_sanitization_and_log_redaction() -> None:
    assert sanitize_spreadsheet_cell("=HYPERLINK(\"https://evil.example.invalid\",\"x\")").startswith("'=")
    assert sanitize_spreadsheet_cell("+1+1") == "'+1+1"
    assert sanitize_spreadsheet_cell("-2+3") == "'-2+3"
    assert sanitize_spreadsheet_cell("@SUM(A1:A2)") == "'@SUM(A1:A2)"
    assert sanitize_spreadsheet_cell("Normal Title") == "Normal Title"

    clean_log = "job_id=job_synth_001 row_index=5 status=failed error_code=HTTP_404"
    assert check_log_redaction(clean_log) == []

    leaked_log = "row=0 url=https://cdn.example.invalid/x?token=secret123 OCR_RAW_NAME: Nguyen"
    hits = check_log_redaction(leaked_log)
    assert len(hits) >= 2


def test_mock_backend_progress_scenarios_valid_and_catch_fake_success() -> None:
    data = json.loads(MOCK_PROGRESS_PATH.read_text(encoding="utf-8"))
    assert len(data["scenarios"]) == 4
    for scenario in data["scenarios"]:
        assert validate_mock_progress_scenario(scenario) == []

    fake_success = {
        "id": "BAD-FAKE-COMPLETE",
        "total_rows": 6,
        "events": [
            {"seq": 1, "state": "COMPLETED", "completed": 2, "per": 1, "fix": 1, "failed": 0, "remote_status": "connection_lost", "export_mode": "completed"}
        ],
    }
    assert validate_mock_progress_scenario(fake_success), "Oracle must reject fake COMPLETED when completed < total"
