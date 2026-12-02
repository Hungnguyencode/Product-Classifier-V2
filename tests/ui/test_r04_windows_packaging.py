"""Focused offline tests for R04 Windows packaging, Demo persistence, and Excel formatting."""

from __future__ import annotations

import json
import socket
import sys
import time
from pathlib import Path

from openpyxl import load_workbook

from product_classifier.io import export_results
from product_classifier.local_ui import LocalUIApp


def test_r04_excel_professional_formatting_preserves_values_and_formula_safety(tmp_path: Path) -> None:
    rows = [
        {
            "provider": "Printful",
            "title": "=CMD|' /C calc'!A0",
            "product_type": "Mug",
            "size": "11oz",
            "thumbnail": "https://images.example.invalid/t1.jpg",
            "designs": "https://images.example.invalid/d1.png",
        },
        {
            "provider": "Printify",
            "title": "Minimalist Poster",
            "product_type": "Poster",
            "size": "18x24",
            "thumbnail": "https://images.example.invalid/t2.jpg",
            "designs": "https://images.example.invalid/d2.png",
        },
        {
            "provider": "ShineOn",
            "title": "+SUM(A1:A2)",
            "product_type": "Tee",
            "size": "L",
            "thumbnail": "",
            "designs": "https://images.example.invalid/404.png",
        },
    ]
    results = [
        {"row_index": 0, "status": "completed", "classification": "PER", "needs_review": False, "confidence": 0.925, "reason": "personal_photo", "source_used": "design", "errors": []},
        {"row_index": 1, "status": "completed", "classification": "FIX", "needs_review": False, "confidence": 0.88, "reason": "generic_design", "source_used": "design", "errors": []},
        {"row_index": 2, "status": "failed", "classification": None, "needs_review": True, "confidence": None, "reason": "", "source_used": "none", "errors": ["MEDIA_ERROR"]},
    ]
    summary = export_results(rows, results, tmp_path / "exports")
    wb = load_workbook(summary.files["combined_xlsx"])
    ws = wb.active
    headers = [ws.cell(1, c).value for c in range(1, ws.max_column + 1)]
    col = {name: idx + 1 for idx, name in enumerate(headers)}

    # Structure & visual formatting
    assert ws.freeze_panes == "A2"
    assert ws.auto_filter.ref == ws.dimensions
    assert ws.cell(1, 1).fill.fgColor.rgb.endswith("0F766E")
    assert ws.cell(1, 1).font.bold is True
    assert ws.cell(2, col["classification"]).fill.fgColor.rgb.endswith("DCFCE7")
    assert ws.cell(3, col["classification"]).fill.fgColor.rgb.endswith("DBEAFE")
    assert ws.cell(4, col["status"]).fill.fgColor.rgb.endswith("FEE2E2")
    assert ws.cell(2, col["confidence"]).number_format == "0.0%"
    assert ws.cell(2, col["reason"]).alignment.wrap_text is True

    # Exact underlying values & formula sanitization preserved
    assert ws.cell(2, col["title"]).value == "'=CMD|' /C calc'!A0"
    assert ws.cell(4, col["title"]).value == "'+SUM(A1:A2)"
    assert ws.cell(2, col["classification"]).value == "PER"
    assert ws.cell(3, col["classification"]).value == "FIX"
    assert ws.cell(4, col["classification"]).value in (None, "")
    assert ws.cell(2, col["confidence"]).value == 0.925


def test_r04_demo_persistence_restart_and_malformed_snapshot_rejection(tmp_path: Path) -> None:
    work = tmp_path / "jobs"
    csv_bytes = (
        "provider;title;product_type;size;thumbnail;designs\n"
        "Printful;Custom Family Mug;Mug;11oz;https://images.example.invalid/t1.jpg;https://images.example.invalid/d1.png\n"
        "Printify;Vintage Poster;Poster;18x24;https://images.example.invalid/t2.jpg;https://images.example.invalid/d2.png\n"
        "ShineOn;Broken 404 Item;Tee;L;;https://images.example.invalid/404.png\n"
    ).encode("utf-8-sig")

    app1 = LocalUIApp(work, demo_step_delay=0.001)
    up = app1.validate_upload("batch_vi.csv", csv_bytes, selection={"start_row": 1, "end_row": 3})
    app1.start_demo_job(up.job_id)
    for _ in range(100):
        if app1.get_demo_job(up.job_id).state == "COMPLETED":
            break
        time.sleep(0.01)
    assert app1.get_demo_job(up.job_id).state == "COMPLETED"
    # Re-starting a completed demo job must be idempotent (no duplicate work)
    assert app1.start_demo_job(up.job_id).state == "COMPLETED"

    # Inject malformed persisted demo directories that must be safely ignored on restart
    bad_json_dir = work / "demo_bad00001"
    bad_json_dir.mkdir(parents=True)
    (bad_json_dir / "demo-result.json").write_text("{not-json", encoding="utf-8")

    bad_row_dir = work / "demo_bad00002"
    bad_row_dir.mkdir(parents=True)
    (bad_row_dir / "input.csv").write_bytes(csv_bytes)
    (bad_row_dir / "exports").mkdir()
    for name in ("Personalized.csv", "Fixed.csv", "Failed.csv", "Combined.csv", "Combined.xlsx"):
        (bad_row_dir / "exports" / name).write_bytes(b"stub")
    (bad_row_dir / "demo-result.json").write_text(
        json.dumps({
            "filename": "bad.csv",
            "created_at": "2026-11-30T00:00:00Z",
            "selection": None,
            "input_sha256": up.loaded.input_sha256,
            "elapsed_seconds": 0.1,
            "results": [{"row_index": 0, "status": "completed", "classification": "INVALID_CLASS"}] * 3,
        }),
        encoding="utf-8",
    )

    # Restart app -> only the valid completed demo job is recovered
    app2 = LocalUIApp(work, demo_step_delay=0.001)
    recovered = app2.list_demo_jobs()
    assert len(recovered) == 1
    assert recovered[0]["job_id"] == up.job_id
    assert recovered[0]["state"] == "COMPLETED"
    assert recovered[0]["counts"] == {"PER": 1, "FIX": 1, "failed": 1}
    assert recovered[0]["export_ready"] is True
    detail = app2.get_demo_results(up.job_id)
    assert len(detail["results"]) == 3
    assert detail["selection"] == up.loaded.selection


def test_r04_desktop_port_conflict_fallback_and_self_check(tmp_path: Path, monkeypatch) -> None:
    packaging_dir = Path(__file__).resolve().parents[2] / "packaging" / "windows"
    sys.path.insert(0, str(packaging_dir))
    import desktop as desktop_mod

    assert desktop_mod.run_self_check() == 0

    # Create our own port conflict without claiming a port used by a running desktop.
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as blocker:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            blocker.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        blocker.bind(("127.0.0.1", 0))
        blocker.listen(1)
        preferred = blocker.getsockname()[1]
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as alternative:
            alternative.bind(("127.0.0.1", 0))
            fallback = alternative.getsockname()[1]
        monkeypatch.setattr(desktop_mod, "PORTS", (preferred, fallback))
        app = LocalUIApp(tmp_path / "work")
        with desktop_mod.bind_local(app, preferred) as srv:
            assert srv.server_address[1] == fallback
