"""Tests for the deterministic synthetic fixture generator (Task A01 / A01b)."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from urllib.parse import urlparse

from openpyxl import load_workbook
from PIL import Image

from tests.fixture_checks.oracle_validators import (
    merge_checkpoint_legacy_v1,
    rebuild_image_cache_legacy_v1,
)
from tests.fixtures.synthetic.generator import REQUIRED_COLUMNS, generate_all


def test_generator_reproducibility_byte_level_and_xlsx_semantic(tmp_path: Path) -> None:
    """Verify byte-level SHA-256 reproducibility for CSV/PNG/PDF/JSONL and semantic reproducibility for XLSX.

    Note: openpyxl writes current zip entry timestamps inside .xlsx archives, so XLSX
    reproducibility is semantic (sheet names, headers, cell values), not raw zip byte identity.
    """
    out_a = tmp_path / "run_a"
    out_b = tmp_path / "run_b"

    artifacts_a = generate_all(out_a)
    artifacts_b = generate_all(out_b)

    assert set(artifacts_a.keys()) == set(artifacts_b.keys())
    for key in artifacts_a:
        if key == "input_xlsx_valid":
            wb_a = load_workbook(out_a / artifacts_a[key]["rel_path"])
            wb_b = load_workbook(out_b / artifacts_b[key]["rel_path"])
            assert wb_a.sheetnames == wb_b.sheetnames
            rows_a = list(wb_a.active.iter_rows(values_only=True))
            rows_b = list(wb_b.active.iter_rows(values_only=True))
            assert rows_a == rows_b
        else:
            assert artifacts_a[key]["sha256"] == artifacts_b[key]["sha256"], f"Non-deterministic artifact: {key}"


def test_generated_table_formats_and_bom(tmp_path: Path) -> None:
    artifacts = generate_all(tmp_path)

    # 1. Semicolon CSV has UTF-8 BOM and exact 6 columns
    semi_path = tmp_path / artifacts["input_csv_semicolon_bom"]["rel_path"]
    raw = semi_path.read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf"), "Primary CSV must start with UTF-8 BOM"
    with semi_path.open("r", encoding="utf-8-sig", newline="") as f:
        semi_rows = list(csv.DictReader(f, delimiter=";"))
    assert len(semi_rows) == 6
    assert list(semi_rows[0].keys()) == REQUIRED_COLUMNS
    assert "Nguyễn Văn A" in semi_rows[1]["title"]
    for row in semi_rows:
        for field in ("thumbnail", "designs"):
            for part in row[field].split("|"):
                url = part.strip()
                if url:
                    assert (urlparse(url).hostname or "").endswith(".invalid")

    # 2. Comma CSV matches semicolon CSV cell-for-cell
    comma_path = tmp_path / artifacts["input_csv_comma"]["rel_path"]
    with comma_path.open("r", encoding="utf-8", newline="") as f:
        comma_rows = list(csv.DictReader(f, delimiter=","))
    assert comma_rows == semi_rows

    # 3. XLSX matches semicolon CSV cell-for-cell
    xlsx_path = tmp_path / artifacts["input_xlsx_valid"]["rel_path"]
    wb = load_workbook(xlsx_path)
    ws = wb.active
    xlsx_data = list(ws.iter_rows(values_only=True))
    assert list(xlsx_data[0]) == REQUIRED_COLUMNS
    xlsx_rows = [
        {col: ("" if val is None else str(val)) for col, val in zip(REQUIRED_COLUMNS, row)}
        for row in xlsx_data[1:]
    ]
    assert xlsx_rows == semi_rows

    # 4. Invalid fixtures actually lack required columns or rows
    missing_col_path = tmp_path / artifacts["input_invalid_missing_col"]["rel_path"]
    with missing_col_path.open("r", encoding="utf-8-sig", newline="") as f:
        hdr = next(csv.reader(f, delimiter=";"))
    assert "designs" not in hdr

    empty_path = tmp_path / artifacts["input_invalid_empty"]["rel_path"]
    assert empty_path.read_bytes() == b"\xef\xbb\xbf"


def test_generated_synthetic_media_properties(tmp_path: Path) -> None:
    artifacts = generate_all(tmp_path)

    assert (
        artifacts["media_shared_pixels_thumb"]["sha256"]
        == artifacts["media_shared_pixels_design"]["sha256"]
    )

    with Image.open(tmp_path / artifacts["media_png_rgb"]["rel_path"]) as img_rgb:
        assert img_rgb.mode == "RGB"
        assert img_rgb.size == (64, 64)

    with Image.open(tmp_path / artifacts["media_png_rgba_alpha"]["rel_path"]) as img_rgba:
        assert img_rgba.mode == "RGBA"
        assert img_rgba.size == (64, 64)

    pdf2 = (tmp_path / artifacts["media_pdf_2pages"]["rel_path"]).read_bytes()
    pdf7 = (tmp_path / artifacts["media_pdf_7pages"]["rel_path"]).read_bytes()
    assert pdf2.startswith(b"%PDF-1.4") and b"%%EOF" in pdf2 and b"/Count 2" in pdf2
    assert pdf7.startswith(b"%PDF-1.4") and b"%%EOF" in pdf7 and b"/Count 7" in pdf7


def test_generated_checkpoint_jsonl_fixtures(tmp_path: Path) -> None:
    artifacts = generate_all(tmp_path)

    # Partial checkpoint has 2 valid JSON lines
    cp_partial = (tmp_path / artifacts["checkpoint_interrupted_partial"]["rel_path"]).read_text(encoding="utf-8")
    lines = [ln for ln in cp_partial.splitlines() if ln.strip()]
    assert len(lines) == 2
    parsed = [json.loads(ln) for ln in lines]
    assert [r["row_index"] for r in parsed] == [0, 1]

    # Truncated tail checkpoint has 2 valid lines + 1 malformed JSON line
    cp_trunc = (tmp_path / artifacts["checkpoint_truncated_tail"]["rel_path"]).read_text(encoding="utf-8")
    trunc_lines = [ln for ln in cp_trunc.splitlines() if ln.strip()]
    assert len(trunc_lines) == 3
    json.loads(trunc_lines[0])
    json.loads(trunc_lines[1])
    bad_parsed = False
    try:
        json.loads(trunc_lines[2])
        bad_parsed = True
    except json.JSONDecodeError:
        bad_parsed = False
    assert not bad_parsed, "Trailing truncated line must fail JSON parsing"

    # Legacy V1 upgrade raw checkpoint exercises failed->classified upgrade + cache last-wins
    cp_v1 = (tmp_path / artifacts["checkpoint_legacy_v1_upgrade"]["rel_path"]).read_text(encoding="utf-8")
    v1_records = [json.loads(ln) for ln in cp_v1.splitlines() if ln.strip()]
    merged_rows = merge_checkpoint_legacy_v1(v1_records, record_format="raw_checkpoint")
    assert len(merged_rows) == 1
    assert merged_rows[0]["result"]["status"] == "classified"
    assert merged_rows[0]["result"]["classification"] == "personalized"
    rebuilt_cache = rebuild_image_cache_legacy_v1(v1_records, record_format="raw_checkpoint")
    assert rebuilt_cache["sha_shared_01"]["label"] == "fixed"
    assert rebuilt_cache["sha_shared_01"]["reason"] == "later_cache_overwrite"
    assert "sha_bad_label" not in rebuilt_cache, "Invalid V1 label 'PER' must not be cached"
