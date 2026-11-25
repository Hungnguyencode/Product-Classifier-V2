"""Hardened, engine-independent invariant oracle validators (Task A01 / A01b).

These functions define and validate structural invariants expected from legacy V1
parity extraction (C02) and future V2 normalized contracts. Passing tests against
these validators verifies the oracle logic and synthetic fixtures ONLY — NOT the
AI Engine.

A01b hardening fixes:
1. Require all 6 original input fields in every result record and exact equality.
2. Reject boolean values wherever integer indices or counts are required.
3. Require independent pending_count or pending_indices for interrupted conservation.
4. Separate V1 legacy checkpoint merge (first-wins except failed->classified upgrade)
   and V1 cache rebuild (last-wins) from V2 idempotent merge semantics.
5. Validate non-negative integer counts, monotonic sequencing, and valid lifecycle
   transitions in progress scenarios (keeping unspecified V2 transitions pending).
6. Strictly separate legacy V1 vocabulary (classified/personalized/fixed/review_required)
   from public V2 vocabulary (completed/PER/FIX/needs_review); never equate them.
"""

from __future__ import annotations

import re
from typing import Any, Literal

SchemaMode = Literal["v1_legacy", "v2_public"]
CheckpointRecordFormat = Literal["raw_checkpoint", "flattened"]

V1_LEGACY_STATUSES = {"classified", "failed"}
V1_LEGACY_LABELS = {"personalized", "fixed"}
V1_DETAIL_LABELS = {"personalized", "fixed", "uncertain"}
V1_LEGACY_REVIEW_FIELD = "review_required"

V2_PUBLIC_STATUSES = {"completed", "failed"}
V2_PUBLIC_LABELS = {"PER", "FIX"}
V2_PUBLIC_REVIEW_FIELD = "needs_review"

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
TERMINAL_JOB_STATES = {"COMPLETED", "FAILED", "CANCELLED"}
ALLOWED_EXPORT_MODES = {"none", "partial", "completed"}

REQUIRED_INPUT_COLUMNS = ("provider", "title", "product_type", "size", "thumbnail", "designs")
FORMULA_PREFIXES = ("=", "+", "-", "@")
SENSITIVE_LOG_PATTERNS = (
    re.compile(r"Bearer\s+[A-Za-z0-9._-]+", re.IGNORECASE),
    re.compile(r"token=[A-Za-z0-9._-]+", re.IGNORECASE),
    re.compile(r"sk-[A-Za-z0-9]{10,}"),
    re.compile(r"OCR_RAW_NAME:", re.IGNORECASE),
    re.compile(r"RAW_PROMPT:", re.IGNORECASE),
)


def _is_strict_int(value: Any) -> bool:
    """Return True iff value is an int and NOT a bool."""
    return isinstance(value, int) and not isinstance(value, bool)


def validate_row_result_invariant(
    record: dict[str, Any],
    schema_mode: SchemaMode = "v2_public",
) -> list[str]:
    """Validate label/status separation and vocabulary rules for a single row result.

    Strictly separates legacy V1 vocabulary (classified/personalized/fixed/review_required)
    from public V2 normalized vocabulary (completed/PER/FIX/needs_review).
    """
    errors: list[str] = []
    if schema_mode not in ("v1_legacy", "v2_public"):
        return [f"invalid schema_mode {schema_mode!r}"]

    if not isinstance(record, dict):
        return [f"record must be a dict, got {type(record).__name__}"]

    idx = record.get("row_index")
    if not _is_strict_int(idx) or idx < 0:
        errors.append(f"invalid row_index {idx!r} (type={type(idx).__name__})")

    status = record.get("status")
    label = record.get("classification")

    if schema_mode == "v1_legacy":
        valid_ok_status = "classified"
        allowed_labels = V1_LEGACY_LABELS
        expected_review_key = V1_LEGACY_REVIEW_FIELD
        forbidden_review_key = V2_PUBLIC_REVIEW_FIELD
        forbidden_statuses = {"completed"}
        forbidden_labels = V2_PUBLIC_LABELS | {"needs_review", "review_required", "uncertain"}
        allowed_failed_labels: tuple[Any, ...] = ("",)
    else:
        valid_ok_status = "completed"
        allowed_labels = V2_PUBLIC_LABELS
        expected_review_key = V2_PUBLIC_REVIEW_FIELD
        forbidden_review_key = V1_LEGACY_REVIEW_FIELD
        forbidden_statuses = {"classified"}
        forbidden_labels = V1_LEGACY_LABELS | {"needs_review", "review_required", "uncertain"}
        allowed_failed_labels = (None, "")

    if status in forbidden_statuses:
        errors.append(
            f"vocabulary mismatch in {schema_mode}: status {status!r} belongs to the other schema"
        )
    elif status == valid_ok_status:
        if label not in allowed_labels:
            errors.append(
                f"{valid_ok_status} row {idx!r} in {schema_mode} has invalid label {label!r}"
            )
    elif status == "failed":
        if label not in allowed_failed_labels:
            errors.append(
                f"failed row {idx!r} in {schema_mode} must have empty label "
                f"{allowed_failed_labels!r}, got {label!r}"
            )
    else:
        errors.append(f"unknown row status {status!r} in {schema_mode} for row {idx!r}")

    if label in forbidden_labels:
        errors.append(f"forbidden label {label!r} in {schema_mode} for row {idx!r}")

    if forbidden_review_key in record:
        errors.append(
            f"vocabulary mismatch in {schema_mode}: found {forbidden_review_key!r} "
            f"instead of {expected_review_key!r}"
        )

    if expected_review_key in record and not isinstance(record[expected_review_key], bool):
        errors.append(
            f"{expected_review_key} must be bool, got {type(record[expected_review_key]).__name__}"
        )

    return errors


def validate_conservation(
    input_rows: list[dict[str, str]],
    results: list[dict[str, Any]],
    job_completed: bool = True,
    schema_mode: SchemaMode = "v2_public",
    pending_count: int | None = None,
    pending_indices: set[int] | list[int] | None = None,
) -> list[str]:
    """Validate row conservation, strict 0-based row_index, and all 6 original fields.

    For interrupted jobs (job_completed=False), caller MUST supply independent
    `pending_count` and/or `pending_indices` so conservation is non-tautological.
    """
    errors: list[str] = []
    total = len(input_rows)
    seen_indices: set[int] = set()

    for pos, rec in enumerate(results):
        errors.extend(validate_row_result_invariant(rec, schema_mode=schema_mode))
        if not isinstance(rec, dict):
            continue

        idx = rec.get("row_index")
        if not _is_strict_int(idx) or idx < 0 or idx >= total:
            errors.append(
                f"result[{pos}] row_index out of range or invalid type: {idx!r} "
                f"(type={type(idx).__name__}, total={total})"
            )
            continue
        if idx in seen_indices:
            errors.append(f"duplicate row_index: {idx}")
        seen_indices.add(idx)

        orig = input_rows[idx]
        for col in REQUIRED_INPUT_COLUMNS:
            if col not in rec:
                errors.append(f"row {idx} missing required original field {col!r}")
            elif not isinstance(rec[col], str) or rec[col] != orig[col]:
                errors.append(
                    f"row {idx} mutated or mistyped original field {col!r}: "
                    f"expected {orig[col]!r}, got {rec[col]!r}"
                )

    if job_completed:
        if len(seen_indices) != total:
            errors.append(
                f"completed job conservation mismatch: processed={len(seen_indices)} != total={total}"
            )
        if pending_count is not None and (not _is_strict_int(pending_count) or pending_count != 0):
            errors.append(f"completed job must have pending_count=0, got {pending_count!r}")
        if pending_indices is not None and len(pending_indices) != 0:
            errors.append(f"completed job must have empty pending_indices, got {pending_indices!r}")
    else:
        if pending_count is None and pending_indices is None:
            errors.append(
                "interrupted job conservation requires independent pending_count or pending_indices"
            )
            return errors

        if pending_count is not None:
            if not _is_strict_int(pending_count) or pending_count < 0:
                errors.append(
                    f"pending_count must be a non-negative int (not bool), got {pending_count!r}"
                )
            elif len(seen_indices) + pending_count != total:
                errors.append(
                    f"interrupted job conservation mismatch: "
                    f"processed({len(seen_indices)}) + pending_count({pending_count}) != total({total})"
                )

        if pending_indices is not None:
            pending_set: set[int] = set()
            for pidx in pending_indices:
                if not _is_strict_int(pidx) or pidx < 0 or pidx >= total:
                    errors.append(
                        f"pending_indices contains invalid index {pidx!r} (type={type(pidx).__name__})"
                    )
                elif pidx in pending_set:
                    errors.append(f"pending_indices contains duplicate index {pidx}")
                else:
                    pending_set.add(pidx)

            overlap = seen_indices & pending_set
            if overlap:
                errors.append(f"processed and pending_indices overlap on {sorted(overlap)}")
            union = seen_indices | pending_set
            expected_all = set(range(total))
            if union != expected_all:
                missing = sorted(expected_all - union)
                errors.append(f"processed U pending_indices missing indices {missing}")
            if pending_count is not None and _is_strict_int(pending_count):
                if pending_count != len(pending_set):
                    errors.append(
                        f"pending_count ({pending_count}) != len(pending_indices) ({len(pending_set)})"
                    )

    return errors


def _extract_v1_payload(
    rec: dict[str, Any],
    record_format: CheckpointRecordFormat,
) -> tuple[int, dict[str, Any]]:
    """Explicitly distinguish raw V1 checkpoint records from flattened fixture records.

    - raw_checkpoint: {"row_index", "row_signature", "dataset_hash", "run_signature", "result": {...}}
      (matches src/product_classifier/checkpoint.py CheckpointStore._record)
    - flattened: {"row_index", "status", "classification", "details": [...], ...}
      (simplified synthetic fixture representation without nested "result")
    """
    if record_format not in ("raw_checkpoint", "flattened"):
        raise ValueError(f"Unsupported record_format: {record_format!r}")
    if not isinstance(rec, dict):
        raise ValueError(f"Checkpoint record must be a dict, got {type(rec).__name__}")

    idx = rec.get("row_index")
    if not _is_strict_int(idx) or idx < 0:
        raise ValueError(f"Invalid row_index in checkpoint record: {idx!r}")

    if record_format == "raw_checkpoint":
        if "result" not in rec or not isinstance(rec["result"], dict):
            raise ValueError("raw_checkpoint record must contain a dict 'result' field")
        if "status" in rec:
            raise ValueError("raw_checkpoint record must not have top-level 'status' (looks flattened)")
        return idx, rec["result"]

    if "result" in rec:
        raise ValueError("flattened record must not contain nested 'result' (looks like raw_checkpoint)")
    return idx, rec


def merge_checkpoint_legacy_v1(
    records_in_read_order: list[dict[str, Any]],
    *,
    record_format: CheckpointRecordFormat = "raw_checkpoint",
) -> list[dict[str, Any]]:
    """Verified V1 legacy row merge (R9:10141-10165, M17:5-42, R19:5-42).

    Semantics: first-wins by row_index, EXCEPT an earlier `failed` record is
    upgraded if a later valid `classified` record exists for the same row_index.
    An already `classified` record is never overwritten by a later `classified`
    or `failed` record.
    """
    merged: dict[int, tuple[dict[str, Any], str]] = {}
    for rec in records_in_read_order:
        idx, payload = _extract_v1_payload(rec, record_format)
        status = payload.get("status")
        if status not in V1_LEGACY_STATUSES:
            raise ValueError(f"Legacy V1 merge requires status in {V1_LEGACY_STATUSES}, got {status!r}")

        prev = merged.get(idx)
        if prev is None:
            merged[idx] = (rec, status)
        elif prev[1] == "failed" and status == "classified":
            merged[idx] = (rec, status)
        # Otherwise keep prev (first-wins for classified->classified, classified->failed, failed->failed)

    return [merged[k][0] for k in sorted(merged)]


def rebuild_image_cache_legacy_v1(
    records_in_read_order: list[dict[str, Any]],
    *,
    record_format: CheckpointRecordFormat = "raw_checkpoint",
) -> dict[str, dict[str, Any]]:
    """Verified V1 legacy image cache rebuild (M17:5-42, R19:5-42; CheckpointStore.restore).

    Semantics: last-wins across all valid details of all valid records read,
    keyed by `img_sha256`, caching ONLY details where:
    - `detail.get("img_sha256")` is truthy,
    - `not detail.get("error")`, and
    - `detail.get("label") in {"fixed", "personalized", "uncertain"}`.
    """
    cache: dict[str, dict[str, Any]] = {}
    for rec in records_in_read_order:
        _, payload = _extract_v1_payload(rec, record_format)
        for detail in payload.get("details", []):
            if not isinstance(detail, dict):
                continue
            sha = detail.get("img_sha256")
            if sha and not detail.get("error") and detail.get("label") in V1_DETAIL_LABELS:
                cache[str(sha)] = detail
    return cache


def merge_checkpoint_v2_idempotent(
    existing: list[dict[str, Any]],
    incoming: list[dict[str, Any]],
    allow_failed_to_completed_upgrade: bool = True,
) -> list[dict[str, Any]]:
    """Proposed V2 normalized checkpoint merge by (job_id, row_index).

    Explicitly separated from V1 legacy merge. Defaults to preserving the first
    valid `completed` result while allowing `failed` -> `completed` upgrade on
    retry unless disabled. Final V2 retry contract remains subject to C05/PO approval.
    """
    merged: dict[tuple[str, int], dict[str, Any]] = {}
    for rec in (*existing, *incoming):
        idx = rec.get("row_index")
        if not _is_strict_int(idx) or idx < 0:
            raise ValueError(f"Invalid row_index in V2 checkpoint record: {idx!r}")
        status = rec.get("status")
        if status not in V2_PUBLIC_STATUSES:
            raise ValueError(f"V2 merge requires status in {V2_PUBLIC_STATUSES}, got {status!r}")

        key = (str(rec["job_id"]), idx)
        prev = merged.get(key)
        if prev is None:
            merged[key] = rec
        elif (
            allow_failed_to_completed_upgrade
            and prev["status"] == "failed"
            and status == "completed"
        ):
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
    """Validate structural invariants of a mock backend progress event sequence.

    Checks:
    - Non-negative strict integer total_rows, seq, completed, per, fix, failed.
    - Strictly increasing event seq.
    - completed == per + fix + failed, 0 <= completed <= total_rows, monotonic completed.
    - Valid job states and export_mode consistency.
    - No transitions out of terminal states (COMPLETED, FAILED, CANCELLED), and no
      direct jump from CREATED to COMPLETED when total_rows > 0.
      (Other unspecified V2 intermediate transitions remain pending contract approval.)
    """
    errors: list[str] = []
    sid = scenario.get("id", "<unknown>")
    total = scenario.get("total_rows")
    if not _is_strict_int(total) or total < 0:
        return [f"{sid}: total_rows must be a non-negative int (not bool), got {total!r}"]

    events = scenario.get("events")
    if not isinstance(events, list) or len(events) == 0:
        return [f"{sid}: events must be a non-empty list"]

    prev_seq: int | None = None
    prev_completed = -1
    prev_state: str | None = None

    for i, ev in enumerate(events):
        seq = ev.get("seq")
        if not _is_strict_int(seq) or seq < 1:
            errors.append(f"{sid} event[{i}]: seq must be positive int (not bool), got {seq!r}")
        elif prev_seq is not None and seq <= prev_seq:
            errors.append(f"{sid} event[{i}]: seq {seq} is not strictly greater than {prev_seq}")
        else:
            prev_seq = seq

        state = ev.get("state")
        if state not in ALLOWED_JOB_STATES:
            errors.append(f"{sid} seq={seq}: invalid state {state!r}")

        if prev_state in TERMINAL_JOB_STATES:
            errors.append(f"{sid} seq={seq}: illegal transition out of terminal state {prev_state!r} -> {state!r}")
        if prev_state == "CREATED" and state == "COMPLETED" and total > 0:
            errors.append(f"{sid} seq={seq}: illegal direct jump CREATED -> COMPLETED with total_rows={total}")

        counts_ok = True
        for field in ("completed", "per", "fix", "failed"):
            val = ev.get(field)
            if not _is_strict_int(val) or val < 0:
                errors.append(
                    f"{sid} seq={seq}: {field} must be non-negative int (not bool), got {val!r}"
                )
                counts_ok = False

        export_mode = ev.get("export_mode")
        if export_mode not in ALLOWED_EXPORT_MODES:
            errors.append(f"{sid} seq={seq}: invalid export_mode {export_mode!r}")

        if counts_ok:
            c = ev["completed"]
            counts_sum = ev["per"] + ev["fix"] + ev["failed"]
            if c != counts_sum:
                errors.append(f"{sid} seq={seq}: completed ({c}) != per+fix+failed ({counts_sum})")
            if c < prev_completed:
                errors.append(f"{sid} seq={seq}: completed regressed from {prev_completed} to {c}")
            if c > total:
                errors.append(f"{sid} seq={seq}: completed ({c}) > total ({total})")

            if state == "COMPLETED" and c != total:
                errors.append(f"{sid} seq={seq}: COMPLETED reported with {c}/{total}")
            if export_mode == "completed" and (state != "COMPLETED" or c != total):
                errors.append(
                    f"{sid} seq={seq}: completed export_mode before full COMPLETED state ({state}, {c}/{total})"
                )
            if export_mode == "partial" and c == 0:
                errors.append(f"{sid} seq={seq}: partial export_mode reported with 0 completed rows")
            if state == "COMPLETED" and export_mode != "completed":
                errors.append(f"{sid} seq={seq}: COMPLETED state must have export_mode='completed', got {export_mode!r}")

            prev_completed = c

        prev_state = state

    return errors
