"""Focused regression tests for R03-UI Professional Desktop Experience."""

from __future__ import annotations

import base64
import csv
import io
import json
import re
import threading
import time
import urllib.error
import urllib.request
from dataclasses import replace
from pathlib import Path

from openpyxl import Workbook

from product_classifier.local_ui import LocalUIApp, create_server
from product_classifier.ui_backend import AdminRemoteConfig, build_c05_engine_if_authorized


def _post_json(url: str, payload: dict) -> tuple[int, dict]:
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as err:
        return err.code, json.loads(err.read().decode("utf-8"))


def _get_json(url: str) -> tuple[int, dict]:
    with urllib.request.urlopen(url, timeout=5) as resp:
        return resp.status, json.loads(resp.read().decode("utf-8"))


def _build_multisheet_xlsx_bytes() -> bytes:
    wb = Workbook()
    ws_cover = wb.active
    ws_cover.title = "TongQuan"
    ws_cover.append(["note", "value"])
    ws_cover.append(["batch", "demo"])

    ws = wb.create_sheet("SanPham")
    ws.append(["Vendor", "Ten SP", "Category", "Size", "Link Thiet Ke", "Anh Mau"])
    ws.append([
        "Printful",
        "Custom Family Portrait Mug",
        "Mug",
        "11oz",
        "https://images.example.invalid/family-mug.png",
        "https://images.example.invalid/family-thumb.jpg",
    ])
    ws.append([
        "Printify",
        "Minimalist Mountain Sunset Poster",
        "Poster",
        "18x24",
        "https://images.example.invalid/mountain.png?sig=fixture-private-value",
        "https://images.example.invalid/mountain-thumb.jpg",
    ])
    # Blank row preserved in 1-based source numbering (row 3)
    ws.append([None, None, None, None, None, None])
    ws.append([
        "ShineOn",
        "Personalized Pet Name Ornament",
        "Ornament",
        "3in",
        "https://images.example.invalid/pet-a.png|https://images.example.invalid/pet-b.png",
        "",
    ])
    ws.append([
        "Printful",
        "Broken Media Test Item",
        "Tee",
        "L",
        "https://images.example.invalid/404-broken.png",
        "",
    ])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_r03_ui_shell_screens_theme_and_zero_external_cdn(tmp_path: Path) -> None:
    app = LocalUIApp(tmp_path / "work_shell")
    server = create_server(app, host="127.0.0.1", port=0)
    base_url = f"http://127.0.0.1:{server.server_address[1]}"
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with urllib.request.urlopen(f"{base_url}/", timeout=5) as resp:
            assert resp.status == 200
            html = resp.read().decode("utf-8")

        # All 7 required screens exist
        for view_id in (
            'id="view-dashboard"',
            'id="view-new"',
            'id="view-processing"',
            'id="view-history"',
            'id="view-results"',
            'id="view-exports"',
            'id="view-settings"',
        ):
            assert view_id in html

        # Both Dark and Light themes are defined locally
        assert '[data-theme="dark"]' in html
        assert '[data-theme="light"]' in html

        # Zero external CDN links, scripts, or direct unguarded img tags
        assert not re.search(r"<(script|link|img)[^>]+(src|href)\s*=\s*['\"]https?://", html, flags=re.I)

        # Scientific honesty & guarded media notices
        assert "không phải độ chính xác đo kiểm thực tế" in html
        assert "Không tải ảnh trực tiếp từ trình duyệt" in html
        assert "Personalized.csv" in html and "Combined.xlsx" in html
    finally:
        server.shutdown()
        server.server_close()


def test_r03_ui_multisheet_xlsx_mapping_row_range_results_and_exports(tmp_path: Path) -> None:
    app = LocalUIApp(tmp_path / "work_demo", demo_step_delay=0.005)
    server = create_server(app, host="127.0.0.1", port=0)
    base_url = f"http://127.0.0.1:{server.server_address[1]}"
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        raw_b64 = base64.b64encode(_build_multisheet_xlsx_bytes()).decode("ascii")

        # 1. Inspect default sheet -> lists both worksheets
        st, insp0 = _post_json(f"{base_url}/api/input/inspect", {"filename": "catalog.xlsx", "content_b64": raw_b64})
        assert st == 200
        assert insp0["worksheets"] == ["TongQuan", "SanPham"]
        assert insp0["sheet"] == "TongQuan"

        # 2. Switch worksheet to SanPham
        st, insp = _post_json(
            f"{base_url}/api/input/inspect",
            {"filename": "catalog.xlsx", "content_b64": raw_b64, "sheet": "SanPham"},
        )
        assert st == 200
        assert insp["sheet"] == "SanPham"
        assert insp["last_data_row"] == 5
        assert insp["nonblank_rows"] == 4
        # Unrecognized Vietnamese column names return None so UI asks user to map manually
        assert insp["mapping"]["title"] is None

        # 3. Validate with manual mapping + custom row range 2..5 (skips blank row 3 -> 3 rows: 2, 4, 5)
        selection = {
            "sheet": "SanPham",
            "mapping": {
                "provider": "Vendor",
                "title": "Ten SP",
                "product_type": "Category",
                "size": "Size",
                "designs": "Link Thiet Ke",
                "thumbnail": "Anh Mau",
            },
            "start_row": 2,
            "end_row": 5,
        }
        st, val = _post_json(
            f"{base_url}/api/validate",
            {"filename": "catalog.xlsx", "content_b64": raw_b64, "selection": selection},
        )
        assert st == 200
        assert val["row_count"] == 3
        assert val["selection"]["source_data_rows"] == [2, 4, 5]
        assert val["selection"]["sheet"] == "SanPham"

        # Unstarted draft must NOT pollute /api/demo/jobs history
        st, demo_list_before = _get_json(f"{base_url}/api/demo/jobs")
        assert st == 200 and demo_list_before["jobs"] == []

        # 4. Run simulation job
        st, started = _post_json(f"{base_url}/api/start-demo", {"job_id": val["job_id"]})
        assert st == 200
        final = started
        for _ in range(100):
            _, final = _get_json(f"{base_url}/api/job/{val['job_id']}")
            if final["state"] in ("COMPLETED", "FAILED"):
                break
            time.sleep(0.02)
        assert final["state"] == "COMPLETED"
        assert final["counts"] == {"PER": 1, "FIX": 1, "failed": 1}
        assert final["export_counts"] == {
            "personalized_csv": 1,
            "fixed_csv": 1,
            "failed_csv": 1,
            "combined_csv": 3,
            "combined_xlsx": 3,
        }

        # 5. History includes completed demo job
        st, demo_list = _get_json(f"{base_url}/api/demo/jobs")
        assert st == 200 and len(demo_list["jobs"]) == 1

        # 6. Results endpoint includes source_row, source_sheet, and 1-based source_data_row
        st, detail = _get_json(f"{base_url}/api/demo/results/{val['job_id']}")
        assert st == 200
        assert len(detail["results"]) == 3
        assert [r["source_data_row"] for r in detail["results"]] == [2, 4, 5]
        assert all(r["source_sheet"] == "SanPham" for r in detail["results"])
        assert detail["results"][0]["source_row"]["title"] == "Minimalist Mountain Sunset Poster"
        assert detail["results"][0]["media"] == {"design_count": 1, "has_thumbnail": True,
                                                    "hosts": ["images.example.invalid"]}
        assert "fixture-private-value" not in json.dumps(detail)
        assert detail["results"][1]["classification"] == "PER"
        assert detail["results"][2]["status"] == "failed"
        assert detail["results"][2]["classification"] is None

        # 7. All 5 exports are downloadable and preserve source_data_row
        for key in ("personalized_csv", "fixed_csv", "failed_csv", "combined_csv", "combined_xlsx"):
            with urllib.request.urlopen(f"{base_url}/api/export/demo/{val['job_id']}/{key}", timeout=5) as resp:
                assert resp.status == 200
                raw_export = resp.read()
                assert len(raw_export) > 0
                if key == "combined_csv":
                    rows = list(csv.DictReader(raw_export.decode("utf-8-sig").splitlines(), delimiter=";"))
                    assert [int(r["source_data_row"]) for r in rows] == [2, 4, 5]
    finally:
        server.shutdown()
        server.server_close()


def test_r03_ui_config_modal_metadata_never_leaks_secrets_and_c05_results_include_source_row(
    tmp_path: Path, monkeypatch
) -> None:
    from tests.parity.test_production_backend import HOST, OfflineKaggle, products, write_input

    # 1. Modal config public_summary exposes safe provider info, never secrets
    modal_cfg = AdminRemoteConfig(
        kaggle_owner="company-owner",
        written_approval="SECRET-WRITTEN-APPROVAL",
        provider_permitted=True,
        data_approval="SECRET-DATA-APPROVAL",
        media_hosts=(HOST,),
        qwen_devices=(0,),
        max_seconds=300,
        provider="modal",
        modal_app="pc-v2-prod",
        modal_environment="main",
    )
    summary = modal_cfg.public_summary(engine_available=True)
    assert summary["provider"] == "modal"
    assert summary["modal_app"] == "pc-v2-prod"
    assert summary["modal_environment"] == "main"
    assert summary["media_hosts"] == [HOST]
    serialized = json.dumps(summary)
    assert "SECRET-WRITTEN-APPROVAL" not in serialized
    assert "SECRET-DATA-APPROVAL" not in serialized
    invalid = replace(modal_cfg, media_hosts=("https://example.invalid/path?sig=PRIVATE-FIXTURE",))
    assert invalid.public_summary()["production_authorized"] is False
    assert "PRIVATE-FIXTURE" not in json.dumps(invalid.public_summary())

    # 2. C05 results include source_row + export_counts cleanly
    admin_cfg = AdminRemoteConfig(
        kaggle_owner="fixture-owner",
        written_approval="PO-RUN-APPROVED",
        provider_permitted=True,
        data_approval="PO-DATA-APPROVED",
        media_hosts=(HOST,),
        qwen_devices=(0,),
        poll_interval_seconds=0.01,
        auto_resume=False,
    )
    sim_dir = tmp_path / "sim"
    sim_dir.mkdir(parents=True, exist_ok=True)
    cli = OfflineKaggle(sim_dir, monkeypatch)
    cli.scope = "COMPLETE"
    adapter = build_c05_engine_if_authorized(admin_cfg, tmp_path / "work", cli=cli)
    assert adapter is not None
    app = LocalUIApp(tmp_path / "work", admin_config=admin_cfg, classification_engine=adapter, engine_poll_interval=0.01)
    server = create_server(app, host="127.0.0.1", port=0)
    base_url = f"http://127.0.0.1:{server.server_address[1]}"
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        inputs_dir = tmp_path / "in"
        inputs_dir.mkdir()
        csv_path = write_input(inputs_dir, "csv", products())
        _, up = _post_json(
            f"{base_url}/api/validate",
            {
                "filename": "c05_batch.csv",
                "content_b64": base64.b64encode(csv_path.read_bytes()).decode("ascii"),
                "selection": {"start_row": 1, "end_row": 4},
            },
        )
        _, started = _post_json(f"{base_url}/api/engine/start", {"upload_job_id": up["job_id"]})
        jid = started["job_id"]
        final = started
        for _ in range(150):
            _, final = _get_json(f"{base_url}/api/engine/job/{jid}")
            if final["state"] == "COMPLETED":
                break
            time.sleep(0.02)
        assert final["state"] == "COMPLETED"
        assert final["provider"] == "kaggle"
        assert final["export_counts"] == {
            "personalized_csv": 1,
            "fixed_csv": 2,
            "failed_csv": 1,
            "combined_csv": 4,
            "combined_xlsx": 4,
        }
        st, detail = _get_json(f"{base_url}/api/engine/results/{jid}")
        assert st == 200
        assert len(detail["results"]) == 4
        assert "source_row" in detail["results"][0]
        assert detail["results"][0]["source_row"]["title"] == products()[0]["title"]
    finally:
        server.shutdown()
        server.server_close()
