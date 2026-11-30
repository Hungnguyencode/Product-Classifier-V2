"""Independent Input/Output module for Product Classifier V2 (A03 preparation).

Responsibilities:
- Read CSV (semicolon or comma, UTF-8 / UTF-8-BOM) and XLSX (openpyxl).
- Validate the six required original product fields without guessing missing columns.
- Preserve exact row order and original values (never mutate input files).
- Prepare and safely export Personalized.csv, Fixed.csv, Failed.csv, Combined.csv,
  and Combined.xlsx with spreadsheet formula-injection neutralization.
- Keep technical failure strictly separate from business labels (PER / FIX).

No AI Engine, backend, or UI coupling.
"""

from __future__ import annotations

import csv
import datetime
import hashlib
import io
import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

REQUIRED_COLUMNS: tuple[str, ...] = (
    "provider",
    "title",
    "product_type",
    "size",
    "thumbnail",
    "designs",
)
BUSINESS_LABELS = frozenset({"PER", "FIX"})
FORMULA_PREFIXES = ("=", "+", "-", "@")
EXPORT_RESULT_COLUMNS: tuple[str, ...] = (
    "row_index",
    "status",
    "classification",
    "needs_review",
    "confidence",
    "reason",
    "source_used",
    "errors",
)
EXPORT_COLUMNS: tuple[str, ...] = REQUIRED_COLUMNS + EXPORT_RESULT_COLUMNS
TRACE_COLUMNS = ("source_sheet", "source_data_row")


class InputValidationError(ValueError):
    """Raised when an input CSV/XLSX violates required schema or content rules."""


class ResultValidationError(ValueError):
    """Raised when a classification result violates label/status/conservation invariants."""


@dataclass(frozen=True)
class LoadedInput:
    source_path: Path
    input_sha256: str
    format: str
    rows: list[dict[str, str]]
    selection: dict[str, Any] | None = None


@dataclass(frozen=True)
class ExportSummary:
    files: dict[str, Path]
    total_input: int
    processed: int
    pending: int
    personalized: int
    fixed: int
    failed: int
    is_partial: bool


def _is_strict_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def sanitize_cell(value: Any) -> str:
    """Neutralize spreadsheet formula-injection prefixes at export time."""
    if value is None:
        return ""
    text = str(value)
    stripped = text.lstrip(" \t\r\n")
    if stripped and stripped[0] in FORMULA_PREFIXES:
        return "'" + text
    return text


def _validate_headers(headers: list[str] | None) -> list[str]:
    if not headers:
        raise InputValidationError("Input file has no header row.")
    normalized = [h.strip() if isinstance(h, str) else "" for h in headers]
    if len(set(normalized)) != len(normalized):
        raise InputValidationError(f"Duplicate column headers found: {normalized}")
    missing = [col for col in REQUIRED_COLUMNS if col not in normalized]
    if missing:
        raise InputValidationError(
            f"Missing required columns: {missing}. Found: {normalized}"
        )
    return normalized


def _detect_csv_delimiter(text: str) -> str:
    first_line = ""
    for line in text.splitlines():
        if line.strip():
            first_line = line
            break
    if not first_line:
        raise InputValidationError("CSV file is empty.")

    for delim in (";", ","):
        parsed = next(csv.reader([first_line], delimiter=delim))
        cols = [c.strip() for c in parsed]
        if all(req in cols for req in REQUIRED_COLUMNS):
            return delim

    raise InputValidationError(
        "CSV header does not contain all 6 required columns with ';' or ',' delimiter."
    )


def _read_csv_bytes(data: bytes) -> tuple[str, list[dict[str, str]]]:
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise InputValidationError(f"CSV must be valid UTF-8: {exc}") from exc

    delimiter = _detect_csv_delimiter(text)
    fmt = "csv_semicolon" if delimiter == ";" else "csv_comma"
    missing_sentinel = object()
    extra_key = "__extra_fields__"

    with io.StringIO(text, newline="") as stream:
        reader = csv.DictReader(
            stream,
            delimiter=delimiter,
            restkey=extra_key,
            restval=missing_sentinel,
        )
        normalized_headers = _validate_headers(
            list(reader.fieldnames) if reader.fieldnames else None
        )
        reader.fieldnames = normalized_headers

        rows: list[dict[str, str]] = []
        for row_num, row in enumerate(reader, start=1):
            if extra_key in row:
                raise InputValidationError(
                    f"Malformed CSV row {row_num}: found {len(row[extra_key])} extra field(s)."
                )
            if any(row.get(col) is missing_sentinel for col in normalized_headers):
                raise InputValidationError(
                    f"Malformed CSV row {row_num}: missing field(s) compared to header."
                )
            rows.append({col: str(row[col]) for col in REQUIRED_COLUMNS})

    if not rows:
        raise InputValidationError("CSV contains no data rows.")
    return fmt, rows


def _read_xlsx_path(path: Path) -> list[dict[str, str]]:
    wb = load_workbook(path, read_only=True, data_only=True)
    try:
        ws = wb.active
        row_iter = ws.iter_rows(values_only=True)
        try:
            raw_headers = next(row_iter)
        except StopIteration as exc:
            raise InputValidationError("XLSX worksheet is empty.") from exc

        headers = _validate_headers(["" if h is None else str(h) for h in raw_headers])
        col_indices = {col: headers.index(col) for col in REQUIRED_COLUMNS}

        rows: list[dict[str, str]] = []
        for raw_row in row_iter:
            if raw_row is None or all(v is None or str(v) == "" for v in raw_row):
                continue
            record: dict[str, str] = {}
            for col in REQUIRED_COLUMNS:
                idx = col_indices[col]
                val = raw_row[idx] if idx < len(raw_row) else None
                record[col] = "" if val is None else str(val)
            rows.append(record)
    finally:
        wb.close()

    if not rows:
        raise InputValidationError("XLSX contains no data rows.")
    return rows


def read_products(path: Path) -> LoadedInput:
    """Read and validate a CSV (';' or ',') or XLSX product table."""
    path = Path(path)
    if not path.is_file():
        raise FileNotFoundError(f"Input file not found: {path}")

    raw_bytes = path.read_bytes()
    input_sha = hashlib.sha256(raw_bytes).hexdigest()
    suffix = path.suffix.lower()

    if suffix == ".csv":
        fmt, rows = _read_csv_bytes(raw_bytes)
    elif suffix == ".xlsx":
        fmt = "xlsx"
        rows = _read_xlsx_path(path)
    else:
        raise InputValidationError(
            f"Unsupported input format {suffix!r}; expected '.csv' or '.xlsx'."
        )

    return LoadedInput(source_path=path, input_sha256=input_sha, format=fmt, rows=rows)


def prepare_export_rows(
    input_rows: list[dict[str, str]],
    results: list[dict[str, Any]],
) -> dict[str, list[dict[str, Any]]]:
    """Validate results against input_rows and partition into export buckets.

    Preserves exact 0-based row_index order and original 6 product fields.
    Keeps technical failure strictly separate from business labels (PER / FIX).
    """
    total = len(input_rows)
    seen: set[int] = set()
    normalized: list[dict[str, Any]] = []

    for pos, res in enumerate(results):
        if not isinstance(res, dict):
            raise ResultValidationError(f"Result[{pos}] must be a dict.")

        idx = res.get("row_index")
        if not _is_strict_int(idx) or idx < 0 or idx >= total:
            raise ResultValidationError(
                f"Result[{pos}] has invalid row_index {idx!r} (total={total})."
            )
        if idx in seen:
            raise ResultValidationError(f"Duplicate row_index in results: {idx}.")
        seen.add(idx)

        status = res.get("status")
        label = res.get("classification")
        if status == "completed":
            if label not in BUSINESS_LABELS:
                raise ResultValidationError(
                    f"Row {idx} completed with invalid business label {label!r}; expected PER or FIX."
                )
            export_label = label
        elif status == "failed":
            if label not in (None, ""):
                raise ResultValidationError(
                    f"Row {idx} failed must have empty/null classification, got {label!r}."
                )
            export_label = ""
        else:
            raise ResultValidationError(
                f"Row {idx} has invalid status {status!r}; expected 'completed' or 'failed'."
            )

        needs_review = res.get("needs_review", False)
        if not isinstance(needs_review, bool):
            raise ResultValidationError(
                f"Row {idx} needs_review must be bool, got {type(needs_review).__name__}."
            )

        orig = input_rows[idx]
        for col in REQUIRED_COLUMNS:
            if col in res and (not isinstance(res[col], str) or res[col] != orig[col]):
                raise ResultValidationError(
                    f"Row {idx} original field {col!r} does not match input."
                )

        errors_val = res.get("errors", [])
        if isinstance(errors_val, (list, dict)):
            errors_str = json.dumps(errors_val, ensure_ascii=False)
        else:
            errors_str = "" if errors_val is None else str(errors_val)

        export_row: dict[str, Any] = {col: orig[col] for col in REQUIRED_COLUMNS}
        export_row.update(
            {
                "row_index": idx,
                "status": status,
                "classification": export_label,
                "needs_review": needs_review,
                "confidence": "" if res.get("confidence") is None else res["confidence"],
                "reason": "" if res.get("reason") is None else str(res["reason"]),
                "source_used": "" if res.get("source_used") is None else str(res["source_used"]),
                "errors": errors_str,
            }
        )
        normalized.append(export_row)

    normalized.sort(key=lambda r: r["row_index"])

    return {
        "personalized": [r for r in normalized if r["status"] == "completed" and r["classification"] == "PER"],
        "fixed": [r for r in normalized if r["status"] == "completed" and r["classification"] == "FIX"],
        "failed": [r for r in normalized if r["status"] == "failed"],
        "combined": normalized,
    }


def _write_csv_atomic(path: Path, rows: list[dict[str, Any]], *, delimiter: str = ";", columns=EXPORT_COLUMNS) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=columns, delimiter=delimiter, lineterminator="\n")
        writer.writeheader()
        for row in rows:
            safe_row = {
                col: (row[col] if col in ("row_index", "needs_review", "confidence") and not isinstance(row[col], str) else sanitize_cell(row[col]))
                for col in columns
            }
            writer.writerow(safe_row)
    os.replace(tmp, path)


def _write_xlsx_atomic(path: Path, rows: list[dict[str, Any]], *, columns=EXPORT_COLUMNS) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    wb = Workbook()
    ws = wb.active
    ws.title = "results"
    ws.append(list(columns))
    for row in rows:
        ws.append(
            [
                row[col]
                if col in ("row_index", "needs_review", "confidence", "source_data_row") and not isinstance(row[col], str)
                else sanitize_cell(row[col])
                for col in columns
            ]
        )
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions
    header_fill = PatternFill("solid", fgColor="0F766E")
    header_font = Font(bold=True, color="FFFFFF")
    label_fills = {"PER": PatternFill("solid", fgColor="DCFCE7"),
                   "FIX": PatternFill("solid", fgColor="DBEAFE")}
    failed_fill = PatternFill("solid", fgColor="FEE2E2")
    widths = {"title": 38, "reason": 48, "errors": 44, "thumbnail": 32, "designs": 36,
              "source_data_row": 21, "source_sheet": 22, "classification": 19}
    for index, name in enumerate(columns, 1):
        ws.column_dimensions[get_column_letter(index)].width = widths.get(name, max(14, len(name) + 3))
        ws.cell(1, index).fill = header_fill
        ws.cell(1, index).font = header_font
    wrap = Alignment(wrap_text=True, vertical="top")
    for index in range(2, ws.max_row + 1):
        for name in ("reason", "errors"):
            ws.cell(index, columns.index(name) + 1).alignment = wrap
        status_cell = ws.cell(index, columns.index("status") + 1)
        if status_cell.value == "failed":
            status_cell.fill = failed_fill
        label = ws.cell(index, columns.index("classification") + 1)
        if label.value in label_fills:
            label.fill = label_fills[label.value]
        confidence = ws.cell(index, columns.index("confidence") + 1)
        if type(confidence.value) in (float, int):
            confidence.number_format = "0.0%"
    fixed_ts = datetime.datetime(2026, 1, 1, 0, 0, 0)
    wb.properties.created = fixed_ts
    wb.properties.modified = fixed_ts
    wb.save(tmp)
    os.replace(tmp, path)


def export_results(
    input_rows: list[dict[str, str]],
    results: list[dict[str, Any]],
    output_dir: Path,
    *,
    allow_partial: bool = False,
    selection: dict[str, Any] | None = None,
) -> ExportSummary:
    """Export Personalized.csv, Fixed.csv, Failed.csv, Combined.csv, and Combined.xlsx."""
    buckets = prepare_export_rows(input_rows, results)
    total = len(input_rows)
    columns = EXPORT_COLUMNS
    if selection is not None:
        columns += TRACE_COLUMNS
        for row in buckets["combined"]:
            row.update(source_trace(selection, row["row_index"]))
    processed = len(buckets["combined"])
    pending = total - processed

    if pending > 0 and not allow_partial:
        raise ResultValidationError(
            f"Incomplete results ({processed}/{total}); pass allow_partial=True for partial export."
        )

    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    files = {
        "personalized_csv": out_dir / "Personalized.csv",
        "fixed_csv": out_dir / "Fixed.csv",
        "failed_csv": out_dir / "Failed.csv",
        "combined_csv": out_dir / "Combined.csv",
        "combined_xlsx": out_dir / "Combined.xlsx",
    }

    for key in ("personalized", "fixed", "failed", "combined"):
        _write_csv_atomic(files[f"{key}_csv"], buckets[key], columns=columns)
    _write_xlsx_atomic(files["combined_xlsx"], buckets["combined"], columns=columns)

    return ExportSummary(
        files=files,
        total_input=total,
        processed=processed,
        pending=pending,
        personalized=len(buckets["personalized"]),
        fixed=len(buckets["fixed"]),
        failed=len(buckets["failed"]),
        is_partial=pending > 0,
    )


def source_trace(selection, index):
    if selection is None:
        return {}
    return {"source_sheet": selection["sheet"], "source_data_row": selection["source_data_rows"][index]}
