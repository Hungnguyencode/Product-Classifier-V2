"""Focused tests for the minimal local UI application (Task A03)."""

from __future__ import annotations

import base64
import csv
import json
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from product_classifier.local_ui import LocalUIApp, create_server
from tests.fixtures.synthetic.generator import generate_all


def _post_json(url: str, payload: dict) -> tuple[int, dict]:
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as err:
        return err.code, json.loads(err.read().decode("utf-8"))


def _get_json(url: str) -> tuple[int, dict]:
    with urllib.request.urlopen(url, timeout=5) as resp:
        return resp.status, json.loads(resp.read().decode("utf-8"))


def test_local_ui_end_to_end_validate_demo_run_and_export(tmp_path: Path) -> None:
    artifacts = generate_all(tmp_path / "fx")
    csv_path = tmp_path / "fx" / artifacts["input_csv_semicolon_bom"]["rel_path"]
    xlsx_path = tmp_path / "fx" / artifacts["input_xlsx_valid"]["rel_path"]
    bad_path = tmp_path / "fx" / artifacts["input_invalid_missing_col"]["rel_path"]

    app = LocalUIApp(tmp_path / "work", demo_step_delay=0.005)
    server = create_server(app, host="127.0.0.1", port=0)
    port = server.server_address[1]
    base_url = f"http://127.0.0.1:{port}"
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    try:
        # 1. Index HTML loads cleanly and clearly labels DEMO MODE
        with urllib.request.urlopen(f"{base_url}/", timeout=5) as resp:
            html = resp.read().decode("utf-8")
            assert resp.status == 200
            assert "DEMO MODE" in html
            assert "not real AI inference" in html

        # 2. Invalid CSV rejected with HTTP 400
        status, err = _post_json(
            f"{base_url}/api/validate",
            {"filename": "bad.csv", "content_b64": base64.b64encode(bad_path.read_bytes()).decode("ascii")},
        )
        assert status == 400
        assert "required columns" in err["error"]

        # 3. Valid XLSX validates cleanly
        status, xlsx_job = _post_json(
            f"{base_url}/api/validate",
            {"filename": "products.xlsx", "content_b64": base64.b64encode(xlsx_path.read_bytes()).decode("ascii")},
        )
        assert status == 200
        assert xlsx_job["row_count"] == 6
        assert xlsx_job["format"] == "xlsx"

        # 4. Valid CSV validates and runs Demo Mode classification
        status, job = _post_json(
            f"{base_url}/api/validate",
            {"filename": "valid.csv", "content_b64": base64.b64encode(csv_path.read_bytes()).decode("ascii")},
        )
        assert status == 200
        assert job["state"] == "VALIDATED"
        assert job["row_count"] == 6
        job_id = job["job_id"]

        status, started = _post_json(f"{base_url}/api/start-demo", {"job_id": job_id})
        assert status == 200
        assert started["is_demo"] is True

        # Poll until completed
        final = started
        for _ in range(100):
            _, final = _get_json(f"{base_url}/api/job/{job_id}")
            if final["state"] in ("COMPLETED", "FAILED"):
                break
            time.sleep(0.02)

        assert final["state"] == "COMPLETED"
        assert final["is_demo"] is True
        assert final["elapsed_seconds"] >= 0.0
        counts = final["counts"]
        assert counts["PER"] + counts["FIX"] + counts["failed"] == 6
        assert counts["failed"] >= 1
        assert final["export_ready"] is True

        # 5. Download Failed.csv and verify failed rows have empty business label
        with urllib.request.urlopen(f"{base_url}/api/export/{job_id}/failed_csv", timeout=5) as resp:
            assert resp.status == 200
            raw_failed = resp.read()
        assert raw_failed.startswith(b"\xef\xbb\xbf")
        failed_rows = list(csv.DictReader(raw_failed.decode("utf-8-sig").splitlines(), delimiter=";"))
        assert len(failed_rows) == counts["failed"]
        assert all(r["classification"] == "" for r in failed_rows)

        # 6. C03 local status endpoint returns clear error for nonexistent dir (no network)
        status, c03_err = _post_json(
            f"{base_url}/api/c03-status",
            {"job_dir": str(tmp_path / "missing_c03_dir")},
        )
        assert status == 400
        assert "not found" in c03_err["error"].lower()
    finally:
        server.shutdown()
        server.server_close()
