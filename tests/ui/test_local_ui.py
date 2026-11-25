"""Focused offline tests for A03 Local UI, injectable C03 backend, admin config, and protections."""

from __future__ import annotations

import base64
import csv
import json
import threading
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

import pytest

from product_classifier.local_ui import (
    MAX_UPLOAD_BYTES,
    LocalUIApp,
    SecurityError,
    create_server,
)
from product_classifier.ui_backend import AdminRemoteConfig
from tests.fixtures.synthetic.generator import SYNTHETIC_VALID_ROWS, generate_all


def _post_json(url: str, payload: dict, *, headers: dict[str, str] | None = None) -> tuple[int, dict]:
    data = json.dumps(payload).encode("utf-8")
    req_headers = {"Content-Type": "application/json"}
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(url, data=data, headers=req_headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as err:
        return err.code, json.loads(err.read().decode("utf-8"))


def _get_json(url: str) -> tuple[int, dict]:
    with urllib.request.urlopen(url, timeout=5) as resp:
        return resp.status, json.loads(resp.read().decode("utf-8"))


def _make_24_synthetic_rows() -> list[dict[str, str]]:
    rows = []
    for i in range(24):
        base = dict(SYNTHETIC_VALID_ROWS[i % len(SYNTHETIC_VALID_ROWS)])
        base["title"] = f"Row {i}: {base['title']}"
        rows.append(base)
    return rows


class _MockC03Backend:
    """Offline mock implementing exact C03 KaggleBackend contract: 10 rows PARTIAL -> 24 rows COMPLETED."""

    def __init__(self, job_dir: Path) -> None:
        self.root = Path(job_dir)
        self.job_path = self.root / "job.json"
        self.poll_calls = 0

    def status(self) -> dict:
        return json.loads(self.job_path.read_text(encoding="utf-8"))

    def _save(self, job: dict) -> dict:
        self.job_path.write_text(json.dumps(job), encoding="utf-8")
        return job

    def submit(self, *, approval: str, provider_permitted: bool, max_rows=None, max_seconds=1800) -> dict:
        assert approval and provider_permitted is True
        job = self.status()
        job.update(state="QUEUED", attempt=1, remote_ref=f"{job['owner']}/pc-c03-{job['job_id']}-a1", result=None)
        self.poll_calls = 0
        return self._save(job)

    def resume(self, *, approval: str, provider_permitted: bool, max_rows=None, max_seconds=1800) -> dict:
        assert approval and provider_permitted is True
        job = self.status()
        assert job["state"] == "PARTIAL"
        job.update(state="QUEUED", attempt=2, remote_ref=f"{job['owner']}/pc-c03-{job['job_id']}-a2", result=None)
        self.poll_calls = 0
        return self._save(job)

    def poll(self) -> dict:
        job = self.status()
        self.poll_calls += 1
        if self.poll_calls == 1:
            job["state"] = "RUNNING"
            return self._save(job)
        if self.poll_calls == 2:
            # Simulate transient UNKNOWN poll error without mutating stored state
            return dict(job, state="UNKNOWN", last_known_state="RUNNING")
        job["state"] = "OUTPUT_READY"
        return self._save(job)

    def fetch_results(self) -> dict:
        job = self.status()
        attempt = job["attempt"]
        archive_path = self.root / f"result-a{attempt}.zip"

        if attempt == 1:
            # First attempt: 10/24 rows -> PARTIAL (4 PER, 5 FIX, 1 failed)
            rows_payload = []
            for idx in range(10):
                if idx == 9:
                    rows_payload.append({"row_index": idx, "status": "failed", "classification": None, "needs_review": True})
                elif idx < 4:
                    rows_payload.append({"row_index": idx, "status": "completed", "classification": "PER", "confidence": 0.92, "needs_review": False})
                else:
                    rows_payload.append({"row_index": idx, "status": "completed", "classification": "FIX", "confidence": 0.88, "needs_review": False})
            outcome = "PARTIAL"
            counts = {"PER": 4, "FIX": 5, "failed": 1}
        else:
            # Second attempt (resume): 24/24 rows -> COMPLETED (9 PER, 12 FIX, 3 failed)
            rows_payload = []
            for idx in range(24):
                if idx in (9, 19, 23):
                    rows_payload.append({"row_index": idx, "status": "failed", "classification": None, "needs_review": True})
                elif idx < 9:
                    rows_payload.append({"row_index": idx, "status": "completed", "classification": "PER", "confidence": 0.93, "needs_review": False})
                else:
                    rows_payload.append({"row_index": idx, "status": "completed", "classification": "FIX", "confidence": 0.89, "needs_review": False})
            outcome = "COMPLETED"
            counts = {"PER": 9, "FIX": 12, "failed": 3}

        with zipfile.ZipFile(archive_path, "w") as zf:
            zf.writestr("rows.json", json.dumps(rows_payload))

        job["state"] = outcome
        job["result"] = {
            "outcome": outcome,
            "processed": len(rows_payload),
            "pending": 24 - len(rows_payload),
            "counts": counts,
            "archive": str(archive_path),
        }
        return self._save(job)


def _mock_prepare_synthetic(job_dir: Path, owner: str) -> dict:
    job_dir = Path(job_dir)
    job_dir.mkdir(parents=True, exist_ok=True)
    rows = _make_24_synthetic_rows()
    (job_dir / "input.json").write_text(json.dumps({"rows": rows}), encoding="utf-8")
    job = {
        "schema_version": 1,
        "job_id": "a1b2c3d4e5f6",
        "owner": owner,
        "scope": "synthetic",
        "row_count": 24,
        "state": "PREPARED",
        "attempt": 0,
        "remote_ref": None,
        "result": None,
    }
    (job_dir / "job.json").write_text(json.dumps(job), encoding="utf-8")
    return job


def test_local_ui_demo_mode_and_server_protections(tmp_path: Path) -> None:
    artifacts = generate_all(tmp_path / "fx")
    csv_path = tmp_path / "fx" / artifacts["input_csv_semicolon_bom"]["rel_path"]
    bad_path = tmp_path / "fx" / artifacts["input_invalid_missing_col"]["rel_path"]

    app = LocalUIApp(tmp_path / "work", demo_step_delay=0.005)

    # Non-loopback host binding must be refused
    with pytest.raises(SecurityError):
        create_server(app, host="0.0.0.0", port=0)

    server = create_server(app, host="127.0.0.1", port=0)
    port = server.server_address[1]
    base_url = f"http://127.0.0.1:{port}"
    threading.Thread(target=server.serve_forever, daemon=True).start()

    try:
        # 1. Admin config defaults to unauthorized (never fabricates permission)
        status, cfg = _get_json(f"{base_url}/api/config")
        assert status == 200
        assert cfg["remote_configured"] is False
        assert "written_approval" not in cfg

        status, unauth = _post_json(f"{base_url}/api/remote/start-synthetic", {})
        assert status == 403
        assert "not authorized" in unauth["error"].lower()

        # 2. Cross-origin POST rejected with 403
        status, cors_err = _post_json(
            f"{base_url}/api/validate",
            {"filename": "valid.csv", "content_b64": ""},
            headers={"Origin": "https://evil.example.invalid"},
        )
        assert status == 403

        # 3. Oversized upload rejected with 413
        huge_b64 = base64.b64encode(b"x" * (MAX_UPLOAD_BYTES + 10)).decode("ascii")
        status, big_err = _post_json(
            f"{base_url}/api/validate",
            {"filename": "huge.csv", "content_b64": huge_b64},
        )
        assert status == 413

        # 4. Path traversal in C03 local status rejected with 403
        status, trav_err = _post_json(f"{base_url}/api/c03-status", {"job_dir": "../outside_dir"})
        assert status == 403

        # 5. Invalid CSV rejected with 400
        status, err = _post_json(
            f"{base_url}/api/validate",
            {"filename": "bad.csv", "content_b64": base64.b64encode(bad_path.read_bytes()).decode("ascii")},
        )
        assert status == 400
        assert "required columns" in err["error"]

        # 6. Demo Mode end-to-end validate -> run -> export
        status, job = _post_json(
            f"{base_url}/api/validate",
            {"filename": "valid.csv", "content_b64": base64.b64encode(csv_path.read_bytes()).decode("ascii")},
        )
        assert status == 200 and job["row_count"] == 6
        job_id = job["job_id"]

        status, started = _post_json(f"{base_url}/api/start-demo", {"job_id": job_id})
        assert status == 200 and started["is_demo"] is True

        final = started
        for _ in range(100):
            _, final = _get_json(f"{base_url}/api/job/{job_id}")
            if final["state"] in ("COMPLETED", "FAILED"):
                break
            time.sleep(0.02)

        assert final["state"] == "COMPLETED"
        assert final["counts"]["PER"] + final["counts"]["FIX"] + final["counts"]["failed"] == 6
        assert final["export_ready"] is True
    finally:
        server.shutdown()
        server.server_close()


def test_c03_remote_auto_submit_poll_partial_resume_and_export(tmp_path: Path) -> None:
    """Offline mock verifying automatic submit -> poll -> PARTIAL -> resume -> COMPLETED -> export."""
    admin_cfg = AdminRemoteConfig(
        kaggle_owner="company-admin",
        written_approval="PO-APPROVED-G2",
        provider_permitted=True,
        poll_interval_seconds=0.01,
        max_seconds=600,
        auto_resume=True,
    )
    app = LocalUIApp(
        tmp_path / "work",
        admin_config=admin_cfg,
        prepare_synthetic_fn=_mock_prepare_synthetic,
        backend_factory=_MockC03Backend,
    )
    server = create_server(app, host="127.0.0.1", port=0)
    port = server.server_address[1]
    base_url = f"http://127.0.0.1:{port}"
    threading.Thread(target=server.serve_forever, daemon=True).start()

    try:
        status, cfg = _get_json(f"{base_url}/api/config")
        assert status == 200 and cfg["remote_configured"] is True

        status, started = _post_json(f"{base_url}/api/remote/start-synthetic", {})
        assert status == 200
        assert started["is_demo"] is False
        job_id = started["job_id"]

        # Wait for automatic submit -> poll -> fetch (PARTIAL 10/24) -> auto-resume -> COMPLETED (24/24)
        final = started
        for _ in range(200):
            _, final = _get_json(f"{base_url}/api/remote/job/{job_id}")
            if final["state"] in ("COMPLETED", "FAILED", "CANCELLED"):
                break
            time.sleep(0.02)

        assert final["state"] == "COMPLETED"
        assert final["attempt"] == 2
        assert final["processed"] == 24
        assert final["pending"] == 0
        assert final["counts"] == {"PER": 9, "FIX": 12, "failed": 3}
        assert final["export_ready"] is True

        # Download exported Combined.csv and Failed.csv from verified C03 artifact
        with urllib.request.urlopen(f"{base_url}/api/export/c03_remote/{job_id}/combined_csv", timeout=5) as resp:
            comb_rows = list(csv.DictReader(resp.read().decode("utf-8-sig").splitlines(), delimiter=";"))
        assert len(comb_rows) == 24

        with urllib.request.urlopen(f"{base_url}/api/export/c03_remote/{job_id}/failed_csv", timeout=5) as resp:
            fail_rows = list(csv.DictReader(resp.read().decode("utf-8-sig").splitlines(), delimiter=";"))
        assert len(fail_rows) == 3
        assert all(r["classification"] == "" for r in fail_rows)
    finally:
        server.shutdown()
        server.server_close()
