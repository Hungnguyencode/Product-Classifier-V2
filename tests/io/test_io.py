"""Focused unit tests for the independent IO module (A03 preparation)."""

from __future__ import annotations

import csv
from pathlib import Path

import pytest
from openpyxl import load_workbook

from product_classifier.io import (
    EXPORT_COLUMNS,
    REQUIRED_COLUMNS,
    InputValidationError,
    ResultValidationError,
    export_results,
    prepare_export_rows,
    read_products,
    sanitize_cell,
)
from tests.fixture_checks.oracle_validators import validate_conservation
from tests.fixtures.synthetic.generator import generate_all


def test_read_products_csv_semicolon_comma_and_xlsx_identical(tmp_path: Path) -> None:
    artifacts = generate_all(tmp_path / "fx")
    semi = read_products(tmp_path / "fx" / artifacts["input_csv_semicolon_bom"]["rel_path"])
    comma = read_products(tmp_path / "fx" / artifacts["input_csv_comma"]["rel_path"])
    xlsx = read_products(tmp_path / "fx" / artifacts["input_xlsx_valid"]["rel_path"])

    assert semi.format == "csv_semicolon"
    assert comma.format == "csv_comma"
    assert xlsx.format == "xlsx"

    assert len(semi.rows) == 6
    assert semi.rows == comma.rows == xlsx.rows
    assert list(semi.rows[0].keys()) == list(REQUIRED_COLUMNS)
    # Non-ASCII Unicode and exact row order preserved
    assert "Nguyễn Văn A" in semi.rows[1]["title"]
    assert semi.rows[2]["designs"] == ""


def test_read_products_rejects_invalid_inputs_without_guessing(tmp_path: Path) -> None:
    artifacts = generate_all(tmp_path / "fx")

    with pytest.raises(InputValidationError):
        read_products(tmp_path / "fx" / artifacts["input_invalid_missing_col"]["rel_path"])
    with pytest.raises(InputValidationError):
        read_products(tmp_path / "fx" / artifacts["input_invalid_empty"]["rel_path"])
    with pytest.raises(InputValidationError):
        read_products(tmp_path / "fx" / artifacts["input_invalid_headers_only"]["rel_path"])

    bad_ext = tmp_path / "products.txt"
    bad_ext.write_text("not supported", encoding="utf-8")
    with pytest.raises(InputValidationError):
        read_products(bad_ext)

    with pytest.raises(FileNotFoundError):
        read_products(tmp_path / "does_not_exist.csv")


def test_read_products_csv_header_whitespace_preserves_values(tmp_path: Path) -> None:
    """Bug 1 fix: surrounding whitespace in CSV headers must not silently lose values."""
    csv_path = tmp_path / "spaced_headers.csv"
    csv_path.write_bytes(
        b"\xef\xbb\xbf provider ; title ; product_type ; size ; thumbnail ; designs \n"
        b"alpha;Custom Mug;mug;11oz;https://cdn.example.invalid/t.png;https://cdn.example.invalid/d.png\n"
    )
    loaded = read_products(csv_path)
    assert len(loaded.rows) == 1
    assert loaded.rows[0] == {
        "provider": "alpha",
        "title": "Custom Mug",
        "product_type": "mug",
        "size": "11oz",
        "thumbnail": "https://cdn.example.invalid/t.png",
        "designs": "https://cdn.example.invalid/d.png",
    }


def test_read_products_rejects_malformed_csv_missing_or_extra_fields(tmp_path: Path) -> None:
    """Bug 2 fix: malformed CSV rows with missing or extra fields must raise InputValidationError."""
    missing_fields = tmp_path / "missing_fields.csv"
    missing_fields.write_bytes(
        b"\xef\xbb\xbfprovider;title;product_type;size;thumbnail;designs\n"
        b"alpha;Only Three Fields;mug\n"
    )
    with pytest.raises(InputValidationError, match="missing field"):
        read_products(missing_fields)

    extra_fields = tmp_path / "extra_fields.csv"
    extra_fields.write_bytes(
        b"\xef\xbb\xbfprovider;title;product_type;size;thumbnail;designs\n"
        b"alpha;Too;Many;Fields;https://cdn.example.invalid/t.png;https://cdn.example.invalid/d.png;EXTRA\n"
    )
    with pytest.raises(InputValidationError, match="extra field"):
        read_products(extra_fields)


def test_export_roundtrip_conservation_and_order_preservation(tmp_path: Path) -> None:
    artifacts = generate_all(tmp_path / "fx")
    loaded = read_products(tmp_path / "fx" / artifacts["input_csv_semicolon_bom"]["rel_path"])

    # Pass results out of order to verify stable 0-based row_index sorting
    results = [
        {"row_index": 5, "status": "failed", "classification": "", "needs_review": True, "errors": ["HTTP_404"]},
        {"row_index": 3, "status": "completed", "classification": "FIX", "needs_review": False, "confidence": 0.91},
        {"row_index": 1, "status": "completed", "classification": "PER", "needs_review": False, "confidence": 0.95},
        {"row_index": 4, "status": "completed", "classification": "FIX", "needs_review": True, "confidence": 0.72},
        {"row_index": 0, "status": "completed", "classification": "PER", "needs_review": False, "confidence": 0.98},
        {"row_index": 2, "status": "completed", "classification": "FIX", "needs_review": False, "confidence": 0.88},
    ]

    summary = export_results(loaded.rows, results, tmp_path / "out")
    assert summary.total_input == 6
    assert summary.processed == 6
    assert summary.pending == 0
    assert summary.personalized == 2
    assert summary.fixed == 3
    assert summary.failed == 1
    assert summary.is_partial is False

    # Verify split CSVs and combined CSV conservation + exact original field preservation
    def _read_csv(path: Path) -> list[dict[str, str]]:
        assert path.read_bytes().startswith(b"\xef\xbb\xbf")
        with path.open("r", encoding="utf-8-sig", newline="") as f:
            return list(csv.DictReader(f, delimiter=";"))

    per_rows = _read_csv(summary.files["personalized_csv"])
    fix_rows = _read_csv(summary.files["fixed_csv"])
    fail_rows = _read_csv(summary.files["failed_csv"])
    comb_rows = _read_csv(summary.files["combined_csv"])

    assert [int(r["row_index"]) for r in per_rows] == [0, 1]
    assert [int(r["row_index"]) for r in fix_rows] == [2, 3, 4]
    assert [int(r["row_index"]) for r in fail_rows] == [5]
    assert fail_rows[0]["classification"] == ""
    assert [int(r["row_index"]) for r in comb_rows] == [0, 1, 2, 3, 4, 5]

    # Cross-check exported combined rows with hardened A01b oracle validator
    oracle_records = [
        {
            **{col: r[col] for col in REQUIRED_COLUMNS},
            "row_index": int(r["row_index"]),
            "status": r["status"],
            "classification": r["classification"],
            "needs_review": r["needs_review"] == "True",
        }
        for r in comb_rows
    ]
    assert validate_conservation(loaded.rows, oracle_records, job_completed=True, schema_mode="v2_public") == []

    # Verify Combined.xlsx structure and row order
    wb = load_workbook(summary.files["combined_xlsx"])
    try:
        ws = wb.active
        xlsx_rows = list(ws.iter_rows(values_only=True))
    finally:
        wb.close()
    assert tuple(xlsx_rows[0]) == EXPORT_COLUMNS
    assert len(xlsx_rows) == 7
    assert [row[6] for row in xlsx_rows[1:]] == [0, 1, 2, 3, 4, 5]


def test_formula_injection_sanitized_in_csv_and_xlsx_without_mutating_input(tmp_path: Path) -> None:
    artifacts = generate_all(tmp_path / "fx")
    inj_path = tmp_path / "fx" / artifacts["input_formula_injection"]["rel_path"]
    orig_bytes = inj_path.read_bytes()
    loaded = read_products(inj_path)

    results = [
        {"row_index": 0, "status": "completed", "classification": "PER", "reason": "=SUM(A1:A2)"},
        {"row_index": 1, "status": "completed", "classification": "FIX", "reason": "  +1+1"},
    ]
    summary = export_results(loaded.rows, results, tmp_path / "out_inj")

    # Input file untouched and in-memory original rows unmutated
    assert inj_path.read_bytes() == orig_bytes
    assert loaded.rows[0]["provider"].startswith("=HYPERLINK")

    # Exported CSV neutralizes =, +, -, @
    with summary.files["combined_csv"].open("r", encoding="utf-8-sig", newline="") as f:
        exported = list(csv.DictReader(f, delimiter=";"))
    assert exported[0]["provider"].startswith("'=HYPERLINK")
    assert exported[0]["title"].startswith("'+1+1")
    assert exported[0]["product_type"] == "'-2+3"
    assert exported[0]["size"] == "'@SUM(A1:A2)"
    assert exported[0]["reason"] == "'=SUM(A1:A2)"
    assert exported[1]["reason"] == "'  +1+1"

    # Exported XLSX neutralizes formulas identically
    wb = load_workbook(summary.files["combined_xlsx"])
    try:
        rows = list(wb.active.iter_rows(values_only=True))
    finally:
        wb.close()
    assert str(rows[1][0]).startswith("'=HYPERLINK")
    assert str(rows[1][1]).startswith("'+1+1")
    assert rows[1][2] == "'-2+3"
    assert rows[1][3] == "'@SUM(A1:A2)"
    assert sanitize_cell("Normal text") == "Normal text"


def test_label_status_separation_and_partial_export_guard(tmp_path: Path) -> None:
    artifacts = generate_all(tmp_path / "fx")
    loaded = read_products(tmp_path / "fx" / artifacts["input_csv_semicolon_bom"]["rel_path"])

    # Technical failure with business label rejected
    with pytest.raises(ResultValidationError):
        prepare_export_rows(loaded.rows, [{"row_index": 0, "status": "failed", "classification": "FIX"}])

    # needs_review as business label rejected
    with pytest.raises(ResultValidationError):
        prepare_export_rows(loaded.rows, [{"row_index": 0, "status": "completed", "classification": "needs_review"}])

    # Boolean row_index rejected
    with pytest.raises(ResultValidationError):
        prepare_export_rows(loaded.rows, [{"row_index": True, "status": "completed", "classification": "PER"}])

    # Partial export blocked by default, allowed explicitly with allow_partial=True
    partial_res = [{"row_index": 0, "status": "completed", "classification": "PER"}]
    with pytest.raises(ResultValidationError):
        export_results(loaded.rows, partial_res, tmp_path / "out_partial")

    partial_summary = export_results(loaded.rows, partial_res, tmp_path / "out_partial", allow_partial=True)
    assert partial_summary.is_partial is True
    assert partial_summary.processed == 1
    assert partial_summary.pending == 5
