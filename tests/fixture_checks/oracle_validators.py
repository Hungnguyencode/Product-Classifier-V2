"""Engine-independent invariant oracle validators for Product Classifier V2 (Task A01).

These functions define and validate the structural invariants expected from any
future engine/job/export implementation. Passing tests against these validators
verifies the oracle logic and synthetic fixtures ONLY — NOT the AI Engine.
"""

from __future__ import annotations

import re
from typing import Any

ALLOWED_BUSINESS_LABELS = {"PER", "FIX"}
ALLOWED_JOB_STATES = {
    "CREATED",
    "VALIDATED",
    "QUEUED",
    "RUNNING",
    "INTERRUPTED",
    "COMPLETED",
    "FAILED",
    "CANCELLED",
}
REQUIRED_INPUT_COLUMNS = ("provider", "title", "product_type", "size", "thumbnail", "designs")
FORMULA_PREFIXES = ("=", "+", "-", "@")
SENSITIVE_LOG_PATTERNS = (
    re.compile(r"Bearer\s+[A-Za-z0-9._-]+", re.IGNORECASE),
    re.compile(r"token=[A-Za-z0-9._-]+", re.IGNORECASE),
    re.compile(r"sk-[A-Za-z0-9]{10,}"),
    re.compile(r"OCR_RAW_NAME:", re.IGNORECASE),
    re.compile(r"RAW_PROMPT:", re.IGNORECASE),
)


def validate_row_result_invariant(record: dict[str, Any]) -> list[str]:
    """Validate label/status separation and metadata rules for a single row result."""
    errors: list[str] = []
    status = record.get("status")
    label = record.get("classification")

    if status == "completed":
        if label not in ALLOWED_BUSINESS_LABELS:
            errors.append(f"completed row {record.get('row_index')} has invalid label {label!r}")
    elif status == "failed":
        if label not in (None, ""):
            errors.append(f"failed row {record.get('row_index')} must have empty/null label, got {label!r}")
    else:
        errors.append(f"unknown row status {status!r} for row {record.get('row_index')}")

    if label == "needs_review":
        errors.append("needs_review must never be used as a business label")

    if "needs_review" in record and not isinstance(record["needs_review"], bool):
        errors.append(f"needs_review must be bool, got {type(record['needs_review']).__name__}")

    return errors


def validate_conservation(
    input_rows: list[dict[str, str]],
    results: list[dict[str, Any]],
    job_completed: bool = True,
) -> list[str]:
    """Validate row conservation, 0-based unique row_index, and original field preservation."""
    errors: list[str] = []
    total = len(input_rows)
    seen_indices: set[int] = set()

    for rec in results:
        errors.extend(validate_row_result_invariant(rec))
        idx = rec.get("row_index")
        if not isinstance(idx, int) or idx < 0 or idx >= total:
            errors.append(f"row_index out of range: {idx!r} (total={total})")
            continue
        if idx in seen_indices:
            errors.append(f"duplicate row_index: {idx}")
        seen_indices.add(idx)

        orig = input_rows[idx]
        for col in REQUIRED_INPUT_COLUMNS:
            if col in rec and rec[col] != orig[col]:
                errors.append(f"row {idx} mutated original field {col!r}")

    if job_completed:
        if len(seen_indices) != total:
            errors.append(f"completed job conservation mismatch: processed={len(seen_indices)} != total={total}")
    else:
        pending = total - len(seen_indices)
        if len(seen_indices) + pending != total or pending < 0:
            errors.append(f"interrupted job conservation invalid: processed={len(seen_indices)}, total={total}")

    return errors


def merge_checkpoint_idempotent(
    existing: list[dict[str, Any]],
    incoming: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Idempotent merge by (job_id, row_index), preserving the first valid result."""
    merged: dict[tuple[str, int], dict[str, Any]] = {}
    for rec in existing:
        key = (str(rec["job_id"]), int(rec["row_index"]))
        if key not in merged:
            merged[key] = rec
    for rec in incoming:
        key = (str(rec["job_id"]), int(rec["row_index"]))
        if key not in merged:
            merged[key] = rec
    return [merged[k] for k in sorted(merged, key=lambda item: (item[0], item[1]))]


def sanitize_spreadsheet_cell(value: str) -> str:
    """Neutralize spreadsheet formula-injection prefixes without altering normal text."""
    if value and value[0] in FORMULA_PREFIXES:
        return "'" + value
    return value


def check_log_redaction(log_text: str) -> list[str]:
    """Return list of violated sensitive patterns found in a technical log."""
    hits: list[str] = []
    for pat in SENSITIVE_LOG_PATTERNS:
        if pat.search(log_text):
            hits.append(pat.pattern)
    return hits


def validate_mock_progress_scenario(scenario: dict[str, Any]) -> list[str]:
    """Validate structural invariants of a mock backend progress event sequence."""
    errors: list[str] = []
    total = scenario["total_rows"]
    prev_completed = -1

    for ev in scenario["events"]:
        state = ev["state"]
        if state not in ALLOWED_JOB_STATES:
            errors.append(f"{scenario['id']} seq={ev['seq']}: invalid state {state!r}")

        c = ev["completed"]
        counts_sum = ev["per"] + ev["fix"] + ev["failed"]
        if c != counts_sum:
            errors.append(f"{scenario['id']} seq={ev['seq']}: completed ({c}) != per+fix+failed ({counts_sum})")
        if c < prev_completed:
            errors.append(f"{scenario['id']} seq={ev['seq']}: completed regressed from {prev_completed} to {c}")
        if c > total:
            errors.append(f"{scenario['id']} seq={ev['seq']}: completed ({c}) > total ({total})")

        if state == "COMPLETED" and c != total:
            errors.append(f"{scenario['id']} seq={ev['seq']}: COMPLETED reported with {c}/{total}")
        if ev["export_mode"] == "completed" and (state != "COMPLETED" or c != total):
            errors.append(f"{scenario['id']} seq={ev['seq']}: completed export_mode before full completion")

        prev_completed = c

    return errors
