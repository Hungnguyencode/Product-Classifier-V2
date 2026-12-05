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
from product_classifier.ui_backend import (
    AdminRemoteConfig,
    build_c05_engine_if_authorized,
)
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

        status, _ = _post_json(f"{base_url}/api/validate", {}, headers={"Origin": f"http://localhost:{port}"})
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


def test_rejected_posts_answer_cleanly_without_connection_aborts(tmp_path: Path) -> None:
    """Regression (WinError 10053 flake): a POST rejected before its body is read must still get its response.

    The server used to close the socket with the body unread; Windows then sends RST instead of FIN and the
    client sees ConnectionAbortedError instead of 403 (reproduced 5-59% of requests, by body size).
    """
    app = LocalUIApp(tmp_path / "work", demo_step_delay=0.005)
    server = create_server(app, host="127.0.0.1", port=0)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        payload = {"filename": "x.csv", "content_b64": "A" * 70_000}
        for _ in range(50):
            status, body = _post_json(f"http://127.0.0.1:{port}/api/validate", payload,
                                      headers={"Origin": "https://evil.example.invalid"})
            assert status == 403 and "cross-origin" in body["error"].lower()
        status, _ = _post_json(f"http://127.0.0.1:{port}/api/validate", payload)  # Same connection pool still OK.
        assert status == 400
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


class _MockC04Engine:
    """Offline mock implementing `docs/engineering/C04_CONTRACT.md` (INTERRUPTED -> auto-resume -> COMPLETED)."""

    def __init__(self) -> None:
        self._jobs: dict[str, dict] = {}
        self._polls: dict[str, int] = {}

    def start(self, rows: list[dict[str, str]], *, max_rows: int | None = None) -> str:
        jid = "c04job0001"
        self._jobs[jid] = {
            "rows": rows,
            "phase": 1,
            "state": "STARTING",
            "committed": [],
            "resumes": 0,
        }
        self._polls[jid] = 0
        return jid

    def resume(self, job_id: str, *, max_rows: int | None = None) -> str:
        job = self._jobs[job_id]
        assert job["state"] == "INTERRUPTED"
        job["phase"] = 2
        job["resumes"] += 1
        job["state"] = "RUNNING"
        self._polls[job_id] = 0
        return job_id

    def status(self, job_id: str) -> dict:
        job = self._jobs[job_id]
        total = len(job["rows"])
        self._polls[job_id] += 1

        if job["phase"] == 1:
            if self._polls[job_id] == 1:
                job["state"] = "RUNNING"
            else:
                # Commit first 3 rows and stop cleanly as INTERRUPTED
                job["committed"] = [
                    {"row_index": 0, "status": "completed", "classification": "PER", "needs_review": False, "confidence": 0.94, "reason": "V2_PERSONAL_PHOTO", "source_used": "design", "errors": []},
                    {"row_index": 1, "status": "completed", "classification": "PER", "needs_review": False, "confidence": 0.91, "reason": "V2_PERSONAL_NAME", "source_used": "design", "errors": []},
                    {"row_index": 2, "status": "completed", "classification": "FIX", "needs_review": False, "confidence": 0.89, "reason": "V2_GENERIC_ART", "source_used": "thumbnail", "errors": []},
                ]
                job["state"] = "INTERRUPTED"
        else:
            # Phase 2 completes remaining 3 rows (including a C04 technical failure with classification=None)
            job["committed"] = [
                {"row_index": 0, "status": "completed", "classification": "PER", "needs_review": False, "confidence": 0.94, "reason": "V2_PERSONAL_PHOTO", "source_used": "design", "errors": []},
                {"row_index": 1, "status": "completed", "classification": "PER", "needs_review": False, "confidence": 0.91, "reason": "V2_PERSONAL_NAME", "source_used": "design", "errors": []},
                {"row_index": 2, "status": "completed", "classification": "FIX", "needs_review": False, "confidence": 0.89, "reason": "V2_GENERIC_ART", "source_used": "thumbnail", "errors": []},
                {"row_index": 3, "status": "completed", "classification": "PER", "needs_review": True, "confidence": 0.72, "reason": "V2_REVIEW_AMBIGUOUS", "source_used": "design", "errors": []},
                {"row_index": 4, "status": "completed", "classification": "FIX", "needs_review": False, "confidence": 0.90, "reason": "V2_GENERIC_TYPOGRAPHY", "source_used": "design", "errors": []},
                {"row_index": 5, "status": "failed", "classification": None, "needs_review": True, "confidence": 0.0, "reason": "MEDIA_UNREACHABLE", "source_used": "none", "errors": ["HTTP_403", "CONNECT_TIMEOUT"]},
            ]
            job["state"] = "COMPLETED"

        committed = job["committed"]
        per = sum(1 for r in committed if r["status"] == "completed" and r["classification"] == "PER")
        fix = sum(1 for r in committed if r["status"] == "completed" and r["classification"] == "FIX")
        failed = sum(1 for r in committed if r["status"] == "failed")
        return {
            "job_id": job_id,
            "state": job["state"],
            "row_count": total,
            "processed": len(committed),
            "pending": total - len(committed),
            "counts": {"PER": per, "FIX": fix, "failed": failed},
            "devices": ["cuda:0"],
            "setup_seconds": 0.5,
            "elapsed_seconds": 1.2 if job["phase"] == 2 else 0.6,
            "error": None,
        }

    def results(self, job_id: str) -> list[dict]:
        return list(self._jobs[job_id]["committed"])


def test_c04_engine_adapter_fail_closed_and_full_resume_export(tmp_path: Path) -> None:
    """Verify 503 when C05/C04 engine absent, and full Choose->Start->Interrupt->AutoResume->Export when injected."""
    artifacts = generate_all(tmp_path / "fx")
    csv_path = tmp_path / "fx" / artifacts["input_csv_semicolon_bom"]["rel_path"]

    # 1. Without injected engine: /api/config reports engine_available=False and /api/engine/start returns 503
    app_no_engine = LocalUIApp(tmp_path / "work_none")
    srv_none = create_server(app_no_engine, host="127.0.0.1", port=0)
    url_none = f"http://127.0.0.1:{srv_none.server_address[1]}"
    threading.Thread(target=srv_none.serve_forever, daemon=True).start()
    try:
        _, cfg = _get_json(f"{url_none}/api/config")
        assert cfg["engine_available"] is False
        _, upload = _post_json(
            f"{url_none}/api/validate",
            {"filename": "valid.csv", "content_b64": base64.b64encode(csv_path.read_bytes()).decode("ascii")},
        )
        status, err = _post_json(f"{url_none}/api/engine/start", {"upload_job_id": upload["job_id"]})
        assert status == 503
        assert "not connected" in err["error"].lower()
    finally:
        srv_none.shutdown()
        srv_none.server_close()

    # 2. With injected C04 engine: Choose File -> Start -> INTERRUPTED -> Auto-Resume -> COMPLETED -> Export
    mock_engine = _MockC04Engine()
    app = LocalUIApp(
        tmp_path / "work_c04",
        classification_engine=mock_engine,
        engine_poll_interval=0.01,
    )
    server = create_server(app, host="127.0.0.1", port=0)
    base_url = f"http://127.0.0.1:{server.server_address[1]}"
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        _, cfg = _get_json(f"{base_url}/api/config")
        assert cfg["engine_available"] is True

        status, upload = _post_json(
            f"{base_url}/api/validate",
            {"filename": "valid.csv", "content_b64": base64.b64encode(csv_path.read_bytes()).decode("ascii")},
        )
        assert status == 200 and upload["row_count"] == 6

        status, started = _post_json(f"{base_url}/api/engine/start", {"upload_job_id": upload["job_id"]})
        assert status == 200
        assert started["mode"] == "v2_engine"
        assert started["is_demo"] is False
        ejob_id = started["job_id"]

        final = started
        for _ in range(150):
            _, final = _get_json(f"{base_url}/api/engine/job/{ejob_id}")
            if final["state"] in ("COMPLETED", "FAILED"):
                break
            time.sleep(0.02)

        assert final["state"] == "COMPLETED"
        assert mock_engine._jobs["c04job0001"]["resumes"] == 1
        assert final["processed"] == 6
        assert final["pending"] == 0
        assert final["counts"] == {"PER": 3, "FIX": 2, "failed": 1}
        assert final["elapsed_seconds"] == 1.2
        assert final["export_ready"] is True
        assert final["is_partial_export"] is False

        with urllib.request.urlopen(f"{base_url}/api/export/v2_engine/{ejob_id}/failed_csv", timeout=5) as resp:
            fail_rows = list(csv.DictReader(resp.read().decode("utf-8-sig").splitlines(), delimiter=";"))
        assert len(fail_rows) == 1
        assert fail_rows[0]["classification"] == ""
        assert fail_rows[0]["reason"] == "MEDIA_UNREACHABLE"

        with urllib.request.urlopen(f"{base_url}/api/export/v2_engine/{ejob_id}/combined_csv", timeout=5) as resp:
            comb_rows = list(csv.DictReader(resp.read().decode("utf-8-sig").splitlines(), delimiter=";"))
        assert len(comb_rows) == 6
    finally:
        server.shutdown()
        server.server_close()


@pytest.mark.parametrize("selected", [False, True])
def test_real_c05_production_backend_end_to_end_offline(tmp_path: Path, monkeypatch, selected) -> None:
    """End-to-end offline UI test against the ACTUAL C05 ProductionBackend with mocked cloud transport.

    Verifies:
    - Admin config with dual GPU [0, 1], provider_permitted=True, written_approval, data_approval, media_hosts.
    - Unauthorized admin config stays fail-closed (build_c05_engine_if_authorized returns None).
    - Employee workflow: CSV upload -> Validate -> Start (C05 max_rows=2 -> PARTIAL) -> Auto-Resume -> COMPLETED -> Export.
    - Unapproved media host in CSV rejected by C05 prepare_rows (HTTP 400).
    """
    from tests.parity.test_production_backend import HOST, OfflineKaggle, products, write_input

    # 1. Incomplete admin config (missing data_approval) must stay fail-closed
    unauth_cfg = AdminRemoteConfig(
        kaggle_owner="fixture-owner",
        written_approval="PO-APPROVED",
        provider_permitted=True,
        data_approval="",
        media_hosts=(HOST,),
        qwen_devices=(0, 1),
    )
    assert build_c05_engine_if_authorized(unauth_cfg, tmp_path / "unauth_work") is None

    # 2. Authorized admin config with dual GPU [0, 1] loaded from JSON file
    admin_json = tmp_path / "admin_config.json"
    admin_json.write_text(
        json.dumps(
            {
                "kaggle_owner": "fixture-owner",
                "written_approval": "PO-RUN-APPROVED",
                "provider_permitted": True,
                "data_approval": "PO-DATA-APPROVED",
                "media_hosts": [HOST],
                "qwen_devices": [0, 1],
                "max_seconds": 1800,
                "poll_interval_seconds": 0.01,
                "auto_resume": True,
            }
        ),
        encoding="utf-8",
    )
    admin_cfg = AdminRemoteConfig.load(admin_json)
    sim_dir = tmp_path / "kaggle_sim"
    sim_dir.mkdir(parents=True, exist_ok=True)
    cli = OfflineKaggle(sim_dir, monkeypatch)
    cli.scope = "COMPLETE"

    c05_adapter = build_c05_engine_if_authorized(admin_cfg, tmp_path / "work", cli=cli)
    assert c05_adapter is not None

    app = LocalUIApp(
        tmp_path / "work",
        admin_config=admin_cfg,
        classification_engine=c05_adapter,
        engine_poll_interval=0.01,
    )
    server = create_server(app, host="127.0.0.1", port=0)
    base_url = f"http://127.0.0.1:{server.server_address[1]}"
    threading.Thread(target=server.serve_forever, daemon=True).start()

    try:
        # Config exposes non-secret readiness and dual GPU mode without leaking approvals
        _, cfg = _get_json(f"{base_url}/api/config")
        assert cfg["engine_available"] is True
        assert cfg["production_authorized"] is True
        assert cfg["gpu_mode"] == "dual"
        assert "written_approval" not in cfg and "data_approval" not in cfg

        # Upload 4-row synthetic CSV matching approved media host
        inputs_dir = tmp_path / "inputs"
        inputs_dir.mkdir(parents=True, exist_ok=True)
        csv_path = write_input(inputs_dir, "csv", products())
        upload_request = {"filename": "products.csv", "content_b64": base64.b64encode(csv_path.read_bytes()).decode("ascii")}
        if selected:
            status, table = _post_json(f"{base_url}/api/input/inspect", upload_request)
            assert status == 200 and table["last_data_row"] == 4 and table["sheet"] is None
            assert _post_json(f"{base_url}/api/validate", dict(upload_request, selection={"end_row": 5}))[0] == 400
            upload_request["selection"] = {"start_row": 1, "end_row": 4}
        status, upload = _post_json(f"{base_url}/api/validate", upload_request)
        assert status == 200 and upload["row_count"] == 4

        # Start real C05 job with max_rows=2 to exercise PARTIAL -> automatic resume -> COMPLETED
        status, started = _post_json(
            f"{base_url}/api/engine/start",
            {"upload_job_id": upload["job_id"], "max_rows": 2},
        )
        assert status == 200
        assert started["mode"] == "v2_engine"
        assert started["is_demo"] is False
        ejob_id = started["job_id"]

        final = started
        for _ in range(200):
            _, final = _get_json(f"{base_url}/api/engine/job/{ejob_id}")
            if final["state"] in ("COMPLETED", "FAILED"):
                break
            time.sleep(0.02)

        assert final["state"] == "COMPLETED"
        assert final["attempt"] == 2
        assert final["processed"] == 4
        assert final["pending"] == 0
        assert final["counts"] == {"PER": 1, "FIX": 2, "failed": 1}
        assert final["devices"] == [0, 1]
        assert cli.model_configs == [(0, 1), (0, 1)]
        assert final["export_ready"] is True
        assert final["is_partial_export"] is False
        _, detailed = _get_json(f"{base_url}/api/engine/results/{ejob_id}")
        assert detailed["selection"] == upload["selection"]
        assert len(detailed["results"]) == 4
        assert {"reason", "confidence", "source_used", "needs_review", "status", "errors"} <= detailed["results"][0].keys()
        if selected:
            assert [row["source_data_row"] for row in detailed["results"]] == [1, 2, 3, 4]
            assert final["selection"] == upload["selection"]
            assert _post_json(f"{base_url}/api/engine/resume/{ejob_id}", {"selection": {}})[0] == 400

        # Verify exported CSVs (Personalized, Fixed, Failed, Combined)
        with urllib.request.urlopen(f"{base_url}/api/export/v2_engine/{ejob_id}/failed_csv", timeout=5) as resp:
            fail_rows = list(csv.DictReader(resp.read().decode("utf-8-sig").splitlines(), delimiter=";"))
        assert len(fail_rows) == 1
        assert fail_rows[0]["classification"] == ""

        with urllib.request.urlopen(f"{base_url}/api/export/v2_engine/{ejob_id}/combined_csv", timeout=5) as resp:
            comb_rows = list(csv.DictReader(resp.read().decode("utf-8-sig").splitlines(), delimiter=";"))
        assert len(comb_rows) == 4
        assert ("source_data_row" in comb_rows[0]) == selected

        # Unapproved media host in uploaded CSV must be rejected by C05 (HTTP 400)
        bad_rows = [dict(products()[0], designs="https://unapproved.example.invalid/x.png")]
        bad_dir = tmp_path / "inputs_bad"
        bad_dir.mkdir(parents=True, exist_ok=True)
        bad_csv = write_input(bad_dir, "csv", bad_rows)
        _, bad_upload = _post_json(
            f"{base_url}/api/validate",
            {"filename": "bad_host.csv", "content_b64": base64.b64encode(bad_csv.read_bytes()).decode("ascii")},
        )
        status, host_err = _post_json(f"{base_url}/api/engine/start", {"upload_job_id": bad_upload["job_id"]})
        assert status == 400
        assert "unapproved media url" in host_err["error"].lower()
    finally:
        server.shutdown()
        server.server_close()


def test_a04_restart_recovery_partial_resume_and_completed_exports(tmp_path: Path, monkeypatch) -> None:
    """Verify A04 persistent recovery across app restarts:
    1. Run attempt 1 (max_rows=2, auto_resume=False) -> PARTIAL (INTERRUPTED), single GPU default [0].
    2. Simulate full app restart (new C05 adapter + new LocalUIApp on same work_dir).
    3. Verify recovered job appears in /api/engine/jobs with partial export downloadable.
    4. Resume recovered job -> COMPLETED (4/4).
    5. Simulate second restart -> verify COMPLETED job & exports remain downloadable without network.
    """
    from tests.parity.test_production_backend import HOST, OfflineKaggle, products, write_input

    admin_json = tmp_path / "admin_single_gpu.json"
    admin_json.write_text(
        json.dumps(
            {
                "kaggle_owner": "fixture-owner",
                "written_approval": "PO-RUN-APPROVED",
                "provider_permitted": True,
                "data_approval": "PO-DATA-APPROVED",
                "media_hosts": [HOST],
                # qwen_devices omitted -> provisional default single GPU [0]
                "poll_interval_seconds": 0.01,
                "auto_resume": False,
            }
        ),
        encoding="utf-8",
    )
    admin_cfg = AdminRemoteConfig.load(admin_json)
    assert admin_cfg.qwen_devices == (0,)

    work_dir = tmp_path / "persisted_work"
    sim_dir = tmp_path / "sim"
    sim_dir.mkdir(parents=True, exist_ok=True)
    cli = OfflineKaggle(sim_dir, monkeypatch)
    cli.scope = "COMPLETE"

    inputs_dir = tmp_path / "inputs"
    inputs_dir.mkdir(parents=True, exist_ok=True)
    csv_path = write_input(inputs_dir, "csv", products())

    # --- Session 1: Start with max_rows=2 and auto_resume=False -> stops at INTERRUPTED (PARTIAL) ---
    adapter1 = build_c05_engine_if_authorized(admin_cfg, work_dir, cli=cli)
    assert adapter1 is not None
    app1 = LocalUIApp(work_dir, admin_config=admin_cfg, classification_engine=adapter1, engine_poll_interval=0.01)
    srv1 = create_server(app1, host="127.0.0.1", port=0)
    url1 = f"http://127.0.0.1:{srv1.server_address[1]}"
    threading.Thread(target=srv1.serve_forever, daemon=True).start()
    try:
        _, cfg = _get_json(f"{url1}/api/config")
        assert cfg["gpu_mode"] == "single"

        _, upload = _post_json(
            f"{url1}/api/validate",
            {"filename": "batch_a04.csv", "content_b64": base64.b64encode(csv_path.read_bytes()).decode("ascii")},
        )
        status, started = _post_json(
            f"{url1}/api/engine/start",
            {"upload_job_id": upload["job_id"], "max_rows": 2, "auto_resume": False},
        )
        assert status == 200
        job_id = started["job_id"]

        snap1 = started
        for _ in range(150):
            _, snap1 = _get_json(f"{url1}/api/engine/job/{job_id}")
            if snap1["state"] == "INTERRUPTED":
                break
            time.sleep(0.02)
        assert snap1["state"] == "INTERRUPTED"
        assert snap1["processed"] == 2
        assert snap1["pending"] == 2
    finally:
        srv1.shutdown()
        srv1.server_close()

    # --- Session 2 (Restart 1): Recover PARTIAL job from disk, download partial export, then Resume ---
    calls_before_restart = len(cli.calls)
    adapter2 = build_c05_engine_if_authorized(admin_cfg, work_dir, cli=cli)
    assert adapter2 is not None
    app2 = LocalUIApp(work_dir, admin_config=admin_cfg, classification_engine=adapter2, engine_poll_interval=0.01)
    srv2 = create_server(app2, host="127.0.0.1", port=0)
    url2 = f"http://127.0.0.1:{srv2.server_address[1]}"
    threading.Thread(target=srv2.serve_forever, daemon=True).start()
    allow_poll = threading.Event()
    run_lifecycle = app2._run_engine_lifecycle

    def delayed_lifecycle(*args):
        if allow_poll.wait(timeout=10):
            run_lifecycle(*args)

    monkeypatch.setattr(app2, "_run_engine_lifecycle", delayed_lifecycle)
    try:
        # Startup recovery must NOT call Kaggle CLI
        assert len(cli.calls) == calls_before_restart

        status, jobs_resp = _get_json(f"{url2}/api/engine/jobs")
        assert status == 200
        assert len(jobs_resp["jobs"]) == 1
        rec = jobs_resp["jobs"][0]
        assert rec["job_id"] == job_id
        assert rec["filename"] == "batch_a04.csv"
        assert rec["state"] == "INTERRUPTED"
        assert rec["processed"] == 2
        assert rec["export_ready"] is True
        assert rec["is_partial_export"] is True

        # Partial export is downloadable immediately after restart
        with urllib.request.urlopen(f"{url2}/api/export/v2_engine/{job_id}/combined_csv", timeout=5) as resp:
            part_rows = list(csv.DictReader(resp.read().decode("utf-8-sig").splitlines(), delimiter=";"))
        assert len(part_rows) == 2

        # Resume recovered partial job -> COMPLETED (4/4)
        status, resumed = _post_json(f"{url2}/api/engine/resume/{job_id}", {})
        assert status == 200
        assert resumed["state"] == "STARTING"
        assert resumed["remote_state"] == "SUBMITTING"
        assert (resumed["processed"], resumed["verified_attempt"]) == (2, 1)
        assert resumed["artifact_elapsed_seconds"] == rec["artifact_elapsed_seconds"]
        assert _post_json(f"{url2}/api/engine/resume/{job_id}", {})[0] == 409
        allow_poll.set()

        snap2 = resumed
        for _ in range(150):
            _, snap2 = _get_json(f"{url2}/api/engine/job/{job_id}")
            if snap2["state"] == "COMPLETED":
                break
            time.sleep(0.02)
        assert snap2["state"] == "COMPLETED"
        assert snap2["processed"] == 4
        assert snap2["attempt_elapsed_seconds"] == pytest.approx(
            snap2["artifact_elapsed_seconds"] - rec["artifact_elapsed_seconds"]
        )
        assert snap2["counts"] == {"PER": 1, "FIX": 2, "failed": 1}
        assert cli.model_configs == [(0,), (0,)]
    finally:
        allow_poll.set()
        srv2.shutdown()
        srv2.server_close()

    # --- Session 3 (Restart 2): Recover COMPLETED job and download exports with zero network ---
    calls_before_restart2 = len(cli.calls)
    adapter3 = build_c05_engine_if_authorized(admin_cfg, work_dir, cli=cli)
    app3 = LocalUIApp(work_dir, admin_config=admin_cfg, classification_engine=adapter3, engine_poll_interval=0.01)
    srv3 = create_server(app3, host="127.0.0.1", port=0)
    url3 = f"http://127.0.0.1:{srv3.server_address[1]}"
    threading.Thread(target=srv3.serve_forever, daemon=True).start()
    try:
        assert len(cli.calls) == calls_before_restart2
        _, rec3 = _get_json(f"{url3}/api/engine/job/{job_id}")
        assert rec3["state"] == "COMPLETED"
        assert rec3["export_ready"] is True
        assert rec3["is_partial_export"] is False
        assert rec3["attempt_elapsed_seconds"] == snap2["attempt_elapsed_seconds"]

        with urllib.request.urlopen(f"{url3}/api/export/v2_engine/{job_id}/combined_csv", timeout=5) as resp:
            full_rows = list(csv.DictReader(resp.read().decode("utf-8-sig").splitlines(), delimiter=";"))
        assert len(full_rows) == 4
        assert len(cli.calls) == calls_before_restart2
    finally:
        srv3.shutdown()
        srv3.server_close()


def test_a04_unknown_remote_state_and_duplicate_submission_prevention(tmp_path: Path, monkeypatch) -> None:
    """Verify UNKNOWN state is reported honestly and blocks duplicate submit/resume until resolved."""
    from product_classifier.remote import RemoteError
    from tests.parity.test_production_backend import HOST, OfflineKaggle, products, write_input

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
    work_dir = tmp_path / "unknown_work"
    sim_dir = tmp_path / "sim_unknown"
    sim_dir.mkdir(parents=True, exist_ok=True)
    base_cli = OfflineKaggle(sim_dir, monkeypatch)
    fail_status_poll = {"enabled": True}

    def flaky_cli(*args):
        if args[:2] == ("kernels", "status") and fail_status_poll["enabled"]:
            raise RemoteError("Simulated network outage during poll")
        return base_cli(*args)

    inputs_dir = tmp_path / "inputs_unknown"
    inputs_dir.mkdir(parents=True, exist_ok=True)
    csv_path = write_input(inputs_dir, "csv", products())

    adapter = build_c05_engine_if_authorized(admin_cfg, work_dir, cli=flaky_cli)
    app = LocalUIApp(work_dir, admin_config=admin_cfg, classification_engine=adapter, engine_poll_interval=0.01)
    server = create_server(app, host="127.0.0.1", port=0)
    base_url = f"http://127.0.0.1:{server.server_address[1]}"
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        _, upload1 = _post_json(
            f"{base_url}/api/validate",
            {"filename": "first.csv", "content_b64": base64.b64encode(csv_path.read_bytes()).decode("ascii")},
        )
        status, started = _post_json(f"{base_url}/api/engine/start", {"upload_job_id": upload1["job_id"]})
        assert status == 200
        job_id = started["job_id"]

        # Poll settles honestly in UNKNOWN with no fabricated progress
        snap = started
        for _ in range(100):
            _, snap = _get_json(f"{base_url}/api/engine/job/{job_id}")
            if snap["state"] == "UNKNOWN":
                break
            time.sleep(0.02)
        assert snap["state"] == "UNKNOWN"
        assert snap["processed"] is None
        assert "do not resubmit" in (snap["error_message"] or "").lower()

        # Duplicate start MUST be blocked with HTTP 409 Conflict
        _, upload2 = _post_json(
            f"{base_url}/api/validate",
            {"filename": "second.csv", "content_b64": base64.b64encode(csv_path.read_bytes()).decode("ascii")},
        )
        status, dup_err = _post_json(f"{base_url}/api/engine/start", {"upload_job_id": upload2["job_id"]})
        assert status == 409
        assert "duplicate submission blocked" in dup_err["error"].lower()

        # Duplicate resume on UNKNOWN job MUST also be blocked with HTTP 409 Conflict
        status, res_err = _post_json(f"{base_url}/api/engine/resume/{job_id}", {})
        assert status == 409
        assert "duplicate submission blocked" in res_err["error"].lower()

        # Only 1 kernels push occurred so far
        push_count = sum(1 for c in base_cli.calls if c[:2] == ("kernels", "push"))
        assert push_count == 1

        # Network recovers -> continue monitoring existing job completes WITHOUT duplicate push
        fail_status_poll["enabled"] = False
        base_cli.scope = "COMPLETE"
        status, mon = _post_json(f"{base_url}/api/engine/monitor/{job_id}", {})
        assert status == 200

        final = mon
        for _ in range(150):
            _, final = _get_json(f"{base_url}/api/engine/job/{job_id}")
            if final["state"] == "COMPLETED":
                break
            time.sleep(0.02)
        assert final["state"] == "COMPLETED"
        assert final["processed"] == 4
        assert sum(1 for c in base_cli.calls if c[:2] == ("kernels", "push")) == 1
    finally:
        server.shutdown()
        server.server_close()


def test_a04_bug1_concurrent_start_and_resume_across_instances_prevent_duplicate_push(
    tmp_path: Path, monkeypatch
) -> None:
    """Regression test for Bug 1: concurrent start/resume across threads and separate app instances
    must serialize atomically so only ONE remote submission occurs.
    """
    from concurrent.futures import ThreadPoolExecutor

    from tests.parity.test_production_backend import HOST, OfflineKaggle, products, write_input

    admin_cfg = AdminRemoteConfig(
        kaggle_owner="fixture-owner",
        written_approval="PO-RUN-APPROVED",
        provider_permitted=True,
        data_approval="PO-DATA-APPROVED",
        media_hosts=(HOST,),
        qwen_devices=(0,),
        poll_interval_seconds=0.05,
        auto_resume=False,
    )
    work_dir = tmp_path / "concurrent_work"
    sim_dir = tmp_path / "sim_conc"
    sim_dir.mkdir(parents=True, exist_ok=True)
    base_cli = OfflineKaggle(sim_dir, monkeypatch)
    base_cli.scope = "RUNNING"

    def slow_push_cli(*args):
        if args[:2] == ("kernels", "push"):
            # Artificial delay widens the race window that previously allowed 2 pushes
            time.sleep(0.15)
        return base_cli(*args)

    inputs_dir = tmp_path / "inputs_conc"
    inputs_dir.mkdir(parents=True, exist_ok=True)
    csv_path = write_input(inputs_dir, "csv", products())

    # Two SEPARATE LocalUIApp / C05ProductionEngineAdapter instances sharing the same work_dir
    adapter_a = build_c05_engine_if_authorized(admin_cfg, work_dir, cli=slow_push_cli)
    adapter_b = build_c05_engine_if_authorized(admin_cfg, work_dir, cli=slow_push_cli)
    app_a = LocalUIApp(work_dir, admin_config=admin_cfg, classification_engine=adapter_a, engine_poll_interval=0.05)
    app_b = LocalUIApp(work_dir, admin_config=admin_cfg, classification_engine=adapter_b, engine_poll_interval=0.05)

    up_a = app_a.validate_upload("a.csv", csv_path.read_bytes())
    up_b = app_b.validate_upload("b.csv", csv_path.read_bytes())

    barrier = threading.Barrier(2)

    def invoke_start(app_inst: LocalUIApp, up_id: str) -> str:
        barrier.wait()
        try:
            job = app_inst.start_engine_job(up_id, max_rows=2, auto_resume=False)
            return f"ok:{job.job_id}"
        except RuntimeError as exc:
            return f"blocked:{exc}"

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(invoke_start, app_a, up_a.job_id)
        f2 = pool.submit(invoke_start, app_b, up_b.job_id)
        outcomes = [f1.result(), f2.result()]

    ok_outcomes = [o for o in outcomes if o.startswith("ok:")]
    blocked_outcomes = [o for o in outcomes if o.startswith("blocked:")]
    assert len(ok_outcomes) == 1, f"Expected exactly 1 start to succeed, got: {outcomes}"
    assert len(blocked_outcomes) == 1 and "duplicate submission blocked" in blocked_outcomes[0].lower()
    assert sum(1 for c in base_cli.calls if c[:2] == ("kernels", "push")) == 1

    # Complete attempt 1 as PARTIAL, then fire two concurrent resumes across separate instances
    job_id = ok_outcomes[0].split(":", 1)[1]
    base_cli.scope = "COMPLETE"
    for _ in range(150):
        st = app_a.get_engine_job(job_id).to_dict() if job_id in app_a._engine_jobs else app_b.get_engine_job(job_id).to_dict()
        if st["state"] == "INTERRUPTED":
            break
        time.sleep(0.02)

    # Ensure both apps know the recovered PARTIAL job before racing resume
    app_a.recover_persisted_jobs()
    app_b.recover_persisted_jobs()
    # Wait for background thread to release `active` flag
    for _ in range(50):
        if not app_a.get_engine_job(job_id).active and not app_b.get_engine_job(job_id).active:
            break
        time.sleep(0.02)

    base_cli.scope = "RUNNING"
    barrier2 = threading.Barrier(2)

    def invoke_resume(app_inst: LocalUIApp) -> str:
        barrier2.wait()
        try:
            app_inst.resume_engine_job(job_id, auto_resume=False)
            return "ok"
        except RuntimeError as exc:
            return f"blocked:{exc}"

    with ThreadPoolExecutor(max_workers=2) as pool:
        r1 = pool.submit(invoke_resume, app_a)
        r2 = pool.submit(invoke_resume, app_b)
        resume_outcomes = [r1.result(), r2.result()]

    assert resume_outcomes.count("ok") == 1, f"Expected exactly 1 resume to succeed, got: {resume_outcomes}"
    assert sum(1 for c in base_cli.calls if c[:2] == ("kernels", "push")) == 2


def test_a04_bug2_stale_partial_exports_regenerated_on_completed_recovery(
    tmp_path: Path, monkeypatch
) -> None:
    """Regression test for Bug 2: if a crash happens after backend COMPLETED but before
    export regeneration, old PARTIAL files in exports/ must NOT be served as completed exports.
    """
    from product_classifier.production import ProductionBackend
    from tests.parity.test_production_backend import HOST, OfflineKaggle, products, write_input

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
    work_dir = tmp_path / "stale_export_work"
    sim_dir = tmp_path / "sim_stale"
    sim_dir.mkdir(parents=True, exist_ok=True)
    cli = OfflineKaggle(sim_dir, monkeypatch)
    cli.scope = "COMPLETE"

    inputs_dir = tmp_path / "inputs_stale"
    inputs_dir.mkdir(parents=True, exist_ok=True)
    csv_path = write_input(inputs_dir, "csv", products())

    # Step 1: Run attempt 1 (max_rows=2 -> PARTIAL) via UI so exports/ contains 2-row PARTIAL files
    adapter1 = build_c05_engine_if_authorized(admin_cfg, work_dir, cli=cli)
    app1 = LocalUIApp(work_dir, admin_config=admin_cfg, classification_engine=adapter1, engine_poll_interval=0.01)
    up = app1.validate_upload("stale_test.csv", csv_path.read_bytes())
    managed = app1.start_engine_job(up.job_id, max_rows=2, auto_resume=False)
    job_id = managed.job_id
    for _ in range(150):
        if app1.get_engine_job(job_id).to_dict()["state"] == "INTERRUPTED":
            break
        time.sleep(0.02)

    job_dir = adapter1.get_job_dir(job_id)
    partial_csv = job_dir / "exports" / "Combined.csv"
    assert len(list(csv.DictReader(partial_csv.read_text(encoding="utf-8-sig").splitlines(), delimiter=";"))) == 2

    # Step 2: Advance backend directly to COMPLETED (attempt 2, 4/4 rows) WITHOUT updating exports/
    # (simulating crash right after backend fetch_results() completed, before UI export regeneration)
    prod_cfg = admin_cfg.to_production_config()
    direct_backend = ProductionBackend(job_dir, prod_cfg, cli=cli)
    direct_backend.resume()
    direct_backend.poll()
    completed_snap = direct_backend.fetch_results()
    assert completed_snap["state"] == "COMPLETED"
    assert completed_snap["result"]["processed"] == 4
    # Confirm exports/ still has the stale 2-row partial Combined.csv on disk before restart
    assert len(list(csv.DictReader(partial_csv.read_text(encoding="utf-8-sig").splitlines(), delimiter=";"))) == 2

    # Step 3: Restart app -> _hydrate_recovered_export MUST detect mismatch and regenerate all 4 rows
    adapter2 = build_c05_engine_if_authorized(admin_cfg, work_dir, cli=cli)
    app2 = LocalUIApp(work_dir, admin_config=admin_cfg, classification_engine=adapter2, engine_poll_interval=0.01)
    recovered = app2.get_engine_job(job_id).to_dict()
    assert recovered["state"] == "COMPLETED"
    assert recovered["export_ready"] is True
    assert recovered["is_partial_export"] is False

    export_file = app2.get_export_file("v2_engine", job_id, "combined_csv")
    regenerated_rows = list(csv.DictReader(export_file.read_text(encoding="utf-8-sig").splitlines(), delimiter=";"))
    assert len(regenerated_rows) == 4, f"Stale partial export was served instead of regenerated 4 rows: {len(regenerated_rows)}"


def test_a05_vietnamese_ui_localization_and_c03_collapsed(tmp_path: Path) -> None:
    """Verify Vietnamese UI labels, PER/FIX/FAILED display, removed outdated notice, and collapsed admin section."""
    app = LocalUIApp(tmp_path / "work_vi")
    server = create_server(app, host="127.0.0.1", port=0)
    base_url = f"http://127.0.0.1:{server.server_address[1]}"
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with urllib.request.urlopen(f"{base_url}/", timeout=5) as resp:
            assert resp.status == 200
            assert "utf-8" in resp.headers.get("Content-Type", "").lower()
            html = resp.read().decode("utf-8")

        assert '<html lang="vi">' in html
        assert "Phân loại Sản phẩm V2" in html
        assert "Chế độ thử nghiệm" in html
        assert "Phân loại bằng AI thật" in html
        assert "Cá nhân hóa (PER)" in html
        assert "Cố định (FIX)" in html
        assert "Lỗi xử lý (FAILED)" in html
        assert '<details class="card">' in html
        assert "Khu vực Quản trị viên" in html
        assert "until the general production" not in html.lower()
    finally:
        server.shutdown()
        server.server_close()


def test_a06_vietnamese_error_guidance_and_responsive_status_ui(tmp_path: Path) -> None:
    """Verify A06 Vietnamese error guidance (auth, quota, admin setup, media host),
    responsive narrow-screen status CSS, and collapsed admin diagnostics.
    """
    from product_classifier.ui_backend import humanize_error_vi

    assert "xác thực kaggle" in humanize_error_vi("Kaggle CLI request failed (401 unauthorized)").lower()
    assert "hạn mức gpu" in humanize_error_vi("GPU quota limit exceeded (429)").lower()
    assert "cấu hình quản trị viên" in humanize_error_vi("Production classification backend (C05) is not connected").lower()
    assert "tên miền https" in humanize_error_vi("Row 0 contains an invalid or unapproved media URL").lower()
    assert "gửi trùng" in humanize_error_vi("Duplicate submission blocked: existing job active").lower()
    assert "unknown" in humanize_error_vi("Remote status is UNKNOWN. Do not resubmit.").lower()

    app = LocalUIApp(tmp_path / "work_a06")
    server = create_server(app, host="127.0.0.1", port=0)
    base_url = f"http://127.0.0.1:{server.server_address[1]}"
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with urllib.request.urlopen(f"{base_url}/", timeout=5) as resp:
            html = resp.read().decode("utf-8")

        # Responsive narrow-screen status wrapping fix + collapsed technical diagnostics
        assert "repeat(auto-fit, minmax(145px, 1fr))" in html
        assert "@media (max-width: 680px)" in html
        assert "metric-status" in html
        assert "adminDiagLog" in html
        assert "Chưa có số dòng xác minh" in html
        assert 'statusText.textContent = data.user_message_vi || data.error ||' in html
        assert 'showToast(err.user_message_vi || err.error ||' in html
        assert "raw_error:" not in html
        assert 'action: "start_engine", status: resp.status' in html

        # 503 error includes understandable Vietnamese guidance alongside raw error
        artifacts = generate_all(tmp_path / "fx")
        csv_path = tmp_path / "fx" / artifacts["input_csv_semicolon_bom"]["rel_path"]
        _, upload = _post_json(
            f"{base_url}/api/validate",
            {"filename": "valid.csv", "content_b64": base64.b64encode(csv_path.read_bytes()).decode("ascii")},
        )
        status, err = _post_json(f"{base_url}/api/engine/start", {"upload_job_id": upload["job_id"]})
        assert status == 503
        assert "cấu hình quản trị viên" in err.get("user_message_vi", "").lower()
        assert err["error"] != err["user_message_vi"]
    finally:
        server.shutdown()
        server.server_close()
