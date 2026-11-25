"""Deterministic synthetic fixture generator for Product Classifier V2 (Task A01).

Generates offline, zero-PII, reproducible test artifacts (CSV semicolon UTF-8 BOM,
CSV comma, XLSX, synthetic PNGs, minimal synthetic PDFs, JSONL checkpoints, and
mock payloads) into a target output directory.

Note: .gitignore excludes *.csv, *.xlsx, and *.jsonl, so this generator produces
those files on demand in temporary/test directories without polluting git.
"""

from __future__ import annotations

import csv
import datetime
import hashlib
import io
import json
from pathlib import Path
from typing import Any

from openpyxl import Workbook
from PIL import Image, ImageDraw

REQUIRED_COLUMNS = [
    "provider",
    "title",
    "product_type",
    "size",
    "thumbnail",
    "designs",
]

# Deterministic synthetic rows using RFC 2606 reserved .invalid URLs only.
SYNTHETIC_VALID_ROWS: list[dict[str, str]] = [
    {
        "provider": "provider_alpha",
        "title": "Custom Family Canvas Print - Minh & Lan 2026",
        "product_type": "canvas",
        "size": "16x20",
        "thumbnail": "https://cdn.example.invalid/thumb/row0_thumb.png",
        "designs": "https://cdn.example.invalid/design/row0_family_no_face.png",
    },
    {
        "provider": "provider_beta",
        "title": "Áo thun kỷ niệm gia đình — Nguyễn Văn A (UTF-8)",
        "product_type": "tshirt",
        "size": "L",
        "thumbnail": "https://cdn.example.invalid/thumb/row1_thumb.png",
        "designs": (
            "https://cdn.example.invalid/design/row1_fix.png | "
            "https://cdn.example.invalid/design/row1_fix.png | "
            "https://cdn.example.invalid/design/row1_per.png"
        ),
    },
    {
        "provider": "provider_alpha",
        "title": "Minimalist Mountain Landscape Poster",
        "product_type": "poster",
        "size": "12x18",
        "thumbnail": "https://cdn.example.invalid/thumb/row2_shared_pixels.png",
        "designs": "",
    },
    {
        "provider": "provider_gamma",
        "title": "Custom Pet Portrait Mug - Milo",
        "product_type": "mug",
        "size": "11oz",
        "thumbnail": "https://cdn.example.invalid/thumb/row3_mockup.png",
        "designs": "https://cdn.example.invalid/design/row3_shared_pixels.png",
    },
    {
        "provider": "provider_delta",
        "title": "Vintage Typography Quote Poster",
        "product_type": "poster",
        "size": "18x24",
        "thumbnail": "https://cdn.example.invalid/thumb/row4_thumb.png",
        "designs": "https://cdn.example.invalid/design/row4_multipage_7p.pdf",
    },
    {
        "provider": "provider_beta",
        "title": "All Broken Media Row",
        "product_type": "hoodie",
        "size": "XL",
        "thumbnail": "https://cdn.example.invalid/thumb/row5_404.png",
        "designs": (
            "https://cdn.example.invalid/design/row5_403.png|"
            "https://cdn.example.invalid/design/row5_timeout.png"
        ),
    },
]

SYNTHETIC_FORMULA_INJECTION_ROWS: list[dict[str, str]] = [
    {
        "provider": "=HYPERLINK(\"https://evil.example.invalid\",\"click\")",
        "title": "+1+1; Custom Poster",
        "product_type": "-2+3",
        "size": "@SUM(A1:A2)",
        "thumbnail": "https://cdn.example.invalid/thumb/inj0.png",
        "designs": "https://cdn.example.invalid/design/inj0.png",
    },
    {
        "provider": "provider_safe",
        "title": "Normal Title, with comma; and \"quotes\"",
        "product_type": "mug",
        "size": "15oz",
        "thumbnail": "https://cdn.example.invalid/thumb/inj1.png",
        "designs": "https://cdn.example.invalid/design/inj1.png",
    },
]


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def write_csv_semicolon_bom(path: Path, rows: list[dict[str, str]], fieldnames: list[str] | None = None) -> None:
    cols = fieldnames if fieldnames is not None else REQUIRED_COLUMNS
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=cols, delimiter=";", lineterminator="\n")
    writer.writeheader()
    for row in rows:
        writer.writerow({k: row.get(k, "") for k in cols})
    path.write_bytes(b"\xef\xbb\xbf" + buf.getvalue().encode("utf-8"))


def write_csv_comma(path: Path, rows: list[dict[str, str]], fieldnames: list[str] | None = None) -> None:
    cols = fieldnames if fieldnames is not None else REQUIRED_COLUMNS
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=cols, delimiter=",", lineterminator="\n")
    writer.writeheader()
    for row in rows:
        writer.writerow({k: row.get(k, "") for k in cols})
    path.write_bytes(buf.getvalue().encode("utf-8"))


def write_xlsx(path: Path, rows: list[dict[str, str]], fieldnames: list[str] | None = None) -> None:
    cols = fieldnames if fieldnames is not None else REQUIRED_COLUMNS
    wb = Workbook()
    ws = wb.active
    ws.title = "products"
    ws.append(cols)
    for row in rows:
        ws.append([row.get(k, "") for k in cols])
    # Fix workbook timestamps for determinism
    fixed_ts = datetime.datetime(2026, 1, 1, 0, 0, 0)
    wb.properties.created = fixed_ts
    wb.properties.modified = fixed_ts
    wb.save(path)


def make_deterministic_png(
    width: int,
    height: int,
    bg_rgb: tuple[int, int, int],
    accent_rgb: tuple[int, int, int],
    mode: str = "RGB",
) -> bytes:
    """Create a tiny deterministic synthetic PNG without external fonts or randomness."""
    if mode == "RGBA":
        img = Image.new("RGBA", (width, height), (*bg_rgb, 0))
        draw = ImageDraw.Draw(img)
        draw.rectangle([width // 4, height // 4, 3 * width // 4, 3 * height // 4], fill=(*accent_rgb, 255))
    else:
        img = Image.new("RGB", (width, height), bg_rgb)
        draw = ImageDraw.Draw(img)
        draw.rectangle([width // 6, height // 6, 5 * width // 6, 5 * height // 6], fill=accent_rgb)
    out = io.BytesIO()
    img.save(out, format="PNG", optimize=False, compress_level=9)
    return out.getvalue()


def make_minimal_pdf(num_pages: int) -> bytes:
    """Build a minimal, deterministic, valid PDF 1.4 byte stream with `num_pages` pages."""
    objects: list[bytes] = []
    # Object 1: Catalog
    objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    # Object 2: Pages (kids are objects 3 .. 3+num_pages-1)
    kids = " ".join(f"{3 + i} 0 R" for i in range(num_pages)).encode("ascii")
    objects.append(b"<< /Type /Pages /Kids [ " + kids + b" ] /Count " + str(num_pages).encode("ascii") + b" >>")
    # Page objects
    for i in range(num_pages):
        content_obj_num = 3 + num_pages + i
        page_dict = (
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 200] "
            f"/Contents {content_obj_num} 0 R >>"
        ).encode("ascii")
        objects.append(page_dict)
    # Content stream objects
    for i in range(num_pages):
        shade = (i % 5) * 0.15
        stream_data = f"{shade:.2f} 0.50 0.80 rg 20 20 160 160 re f\n".encode("ascii")
        stream_obj = (
            f"<< /Length {len(stream_data)} >>\nstream\n".encode("ascii")
            + stream_data
            + b"endstream"
        )
        objects.append(stream_obj)

    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets: list[int] = [0]
    for idx, obj in enumerate(objects, start=1):
        offsets.append(len(out))
        out.extend(f"{idx} 0 obj\n".encode("ascii"))
        out.extend(obj)
        out.extend(b"\nendobj\n")

    xref_pos = len(out)
    out.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    out.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("ascii"))

    trailer = (
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
        f"startxref\n{xref_pos}\n%%EOF\n"
    ).encode("ascii")
    out.extend(trailer)
    return bytes(out)


def write_jsonl(path: Path, records: list[dict[str, Any]], trailing_corrupt_line: str | None = None) -> None:
    lines = [json.dumps(rec, ensure_ascii=False, sort_keys=True) for rec in records]
    if trailing_corrupt_line is not None:
        lines.append(trailing_corrupt_line)
    path.write_bytes(("\n".join(lines) + "\n").encode("utf-8"))


def generate_all(output_dir: Path) -> dict[str, Any]:
    """Generate the complete deterministic synthetic fixture suite in `output_dir`.

    Returns a dictionary mapping artifact keys to relative path and SHA-256 hash.
    """
    output_dir = Path(output_dir)
    inputs_dir = output_dir / "inputs"
    media_dir = output_dir / "media"
    checkpoints_dir = output_dir / "checkpoints"
    for d in (inputs_dir, media_dir, checkpoints_dir):
        d.mkdir(parents=True, exist_ok=True)

    artifacts: dict[str, dict[str, Any]] = {}

    def record(key: str, path: Path) -> None:
        artifacts[key] = {
            "rel_path": path.relative_to(output_dir).as_posix(),
            "sha256": sha256_file(path),
            "size_bytes": path.stat().st_size,
        }

    # 1. Input table fixtures
    p_csv_semi = inputs_dir / "valid_semicolon_bom.csv"
    write_csv_semicolon_bom(p_csv_semi, SYNTHETIC_VALID_ROWS)
    record("input_csv_semicolon_bom", p_csv_semi)

    p_csv_comma = inputs_dir / "valid_comma.csv"
    write_csv_comma(p_csv_comma, SYNTHETIC_VALID_ROWS)
    record("input_csv_comma", p_csv_comma)

    p_xlsx = inputs_dir / "valid_products.xlsx"
    write_xlsx(p_xlsx, SYNTHETIC_VALID_ROWS)
    record("input_xlsx_valid", p_xlsx)

    p_missing_col = inputs_dir / "invalid_missing_designs_col.csv"
    write_csv_semicolon_bom(
        p_missing_col,
        SYNTHETIC_VALID_ROWS[:2],
        fieldnames=["provider", "title", "product_type", "size", "thumbnail"],
    )
    record("input_invalid_missing_col", p_missing_col)

    p_empty = inputs_dir / "invalid_empty.csv"
    p_empty.write_bytes(b"\xef\xbb\xbf")
    record("input_invalid_empty", p_empty)

    p_headers_only = inputs_dir / "invalid_headers_only.csv"
    write_csv_semicolon_bom(p_headers_only, [])
    record("input_invalid_headers_only", p_headers_only)

    p_injection = inputs_dir / "formula_injection_semicolon_bom.csv"
    write_csv_semicolon_bom(p_injection, SYNTHETIC_FORMULA_INJECTION_ROWS)
    record("input_formula_injection", p_injection)

    # 2. Synthetic media files
    p_rgb = media_dir / "synthetic_rgb.png"
    p_rgb.write_bytes(make_deterministic_png(64, 64, (240, 240, 240), (30, 90, 180), mode="RGB"))
    record("media_png_rgb", p_rgb)

    # Identical pixel bytes saved under two different filenames to simulate cross-row/context reuse
    shared_bytes = make_deterministic_png(48, 48, (250, 230, 200), (180, 60, 40), mode="RGB")
    p_shared_a = media_dir / "shared_pixels_thumbnail.png"
    p_shared_b = media_dir / "shared_pixels_design.png"
    p_shared_a.write_bytes(shared_bytes)
    p_shared_b.write_bytes(shared_bytes)
    record("media_shared_pixels_thumb", p_shared_a)
    record("media_shared_pixels_design", p_shared_b)

    p_rgba = media_dir / "synthetic_rgba_alpha.png"
    p_rgba.write_bytes(make_deterministic_png(64, 64, (0, 0, 0), (20, 150, 90), mode="RGBA"))
    record("media_png_rgba_alpha", p_rgba)

    p_corrupt = media_dir / "corrupt_image.png"
    p_corrupt.write_bytes(b"\x89PNG\r\n\x1a\nCORRUPT_SYNTHETIC_BYTES_0000")
    record("media_corrupt_png", p_corrupt)

    p_not_media = media_dir / "not_media_html.bin"
    p_not_media.write_bytes(b"<!doctype html><html><body>404 synthetic page</body></html>")
    record("media_not_media", p_not_media)

    p_pdf_2 = media_dir / "synthetic_2pages.pdf"
    p_pdf_2.write_bytes(make_minimal_pdf(2))
    record("media_pdf_2pages", p_pdf_2)

    p_pdf_7 = media_dir / "synthetic_7pages.pdf"
    p_pdf_7.write_bytes(make_minimal_pdf(7))
    record("media_pdf_7pages", p_pdf_7)

    # 3. Synthetic checkpoint JSONL fixtures
    dataset_sha = artifacts["input_csv_semicolon_bom"]["sha256"]
    run_sig = "synth_run_sig_v1_0001"

    partial_records = [
        {
            "job_id": "job_synth_001",
            "dataset_sha256": dataset_sha,
            "run_signature": run_sig,
            "row_index": 0,
            "row_signature": "row_sig_0",
            "status": "completed",
            "classification": "PER",
            "needs_review": False,
            "error_codes": [],
            "source_used": "design",
        },
        {
            "job_id": "job_synth_001",
            "dataset_sha256": dataset_sha,
            "run_signature": run_sig,
            "row_index": 1,
            "row_signature": "row_sig_1",
            "status": "completed",
            "classification": "PER",
            "needs_review": False,
            "error_codes": [],
            "source_used": "design",
        },
    ]

    p_cp_partial = checkpoints_dir / "checkpoint_interrupted_partial.jsonl"
    write_jsonl(p_cp_partial, partial_records)
    record("checkpoint_interrupted_partial", p_cp_partial)

    p_cp_corrupt_tail = checkpoints_dir / "checkpoint_truncated_tail.jsonl"
    write_jsonl(
        p_cp_corrupt_tail,
        partial_records,
        trailing_corrupt_line='{"job_id": "job_synth_001", "row_index": 2, "status": "comp',
    )
    record("checkpoint_truncated_tail", p_cp_corrupt_tail)

    mismatched_records = [
        {
            **partial_records[0],
            "dataset_sha256": "0" * 64,
            "run_signature": "stale_run_sig_old_policy",
        }
    ]
    p_cp_mismatch = checkpoints_dir / "checkpoint_signature_mismatch.jsonl"
    write_jsonl(p_cp_mismatch, mismatched_records)
    record("checkpoint_signature_mismatch", p_cp_mismatch)

    # Legacy V1 raw checkpoint fixture (matches CheckpointStore._record schema):
    # Demonstrates failed->classified upgrade, classified first-wins, and cache last-wins
    # using actual `img_sha256` keys and valid V1 detail labels.
    v1_legacy_records = [
        {
            "dataset_hash": dataset_sha,
            "run_signature": run_sig,
            "row_index": 0,
            "row_signature": "row_sig_0",
            "result": {
                "status": "failed",
                "classification": "",
                "review_required": True,
                "details": [
                    {"img_sha256": "sha_shared_01", "label": "uncertain", "error": "CUDA_OOM"},
                    {"img_sha256": "sha_bad_label", "label": "PER", "error": ""},
                ],
            },
        },
        {
            "dataset_hash": dataset_sha,
            "run_signature": run_sig,
            "row_index": 0,
            "row_signature": "row_sig_0",
            "result": {
                "status": "classified",
                "classification": "personalized",
                "review_required": False,
                "details": [
                    {"img_sha256": "sha_shared_01", "label": "personalized", "reason": "first_valid", "error": ""},
                ],
            },
        },
        {
            "dataset_hash": dataset_sha,
            "run_signature": run_sig,
            "row_index": 0,
            "row_signature": "row_sig_0",
            "result": {
                "status": "classified",
                "classification": "fixed",
                "review_required": False,
                "details": [
                    {"img_sha256": "sha_shared_01", "label": "fixed", "reason": "later_cache_overwrite", "error": ""},
                ],
            },
        },
    ]
    p_cp_v1_upgrade = checkpoints_dir / "checkpoint_legacy_v1_upgrade.jsonl"
    write_jsonl(p_cp_v1_upgrade, v1_legacy_records)
    record("checkpoint_legacy_v1_upgrade", p_cp_v1_upgrade)

    return artifacts


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Generate deterministic synthetic fixtures for A01.")
    parser.add_argument("output_dir", type=Path, help="Directory to write generated synthetic fixtures.")
    args = parser.parse_args()
    result = generate_all(args.output_dir)
    print(json.dumps(result, indent=2, sort_keys=True))
