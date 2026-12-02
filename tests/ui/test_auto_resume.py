"""Offline checks for the local Modal coordinator, with a deterministic remote."""
import threading
import time
from types import SimpleNamespace

from product_classifier.local_ui import LocalUIApp
from product_classifier.ui_backend import C05ProductionEngineAdapter


def wait_for_idle(job):
    deadline = time.monotonic() + 5
    while job.active and time.monotonic() < deadline:
        time.sleep(0.01)
    assert not job.active, job.to_dict()


class Remote(C05ProductionEngineAdapter):
    jid = "a" * 16

    def __init__(self, root):
        self.path = root / self.jid
        self.path.mkdir()
        self.profiles = SimpleNamespace()
        self.calls = []
        self.state = "STARTING"
        self.processed = 0
        self.rows = None
        self.release = threading.Event()

    def discover_jobs(self):
        return [{"job_id": self.jid, "job_dir": self.path, "status": self.local_status(self.jid)}] if self.rows else []

    def get_job_dir(self, job_id):
        return self.path

    def get_verified_artifact_fingerprint(self, job_id):
        return None

    def load_input_snapshot(self, job_id):
        return {"rows": self.rows}

    def require_remote_job(self, job_id):
        assert job_id == self.jid

    def start(self, rows, **kwargs):
        self.rows = rows
        self.calls.append(1)
        return self.jid

    def resume(self, job_id, **kwargs):
        assert self.state == "INTERRUPTED"
        self.calls.append(len(self.calls) + 1)
        self.state = "STARTING"

    def local_status(self, job_id):
        return {"state": self.state, "provider": "modal", "attempt": len(self.calls), "processed": self.processed,
                "row_count": len(self.rows), "counts": {"PER": self.processed, "FIX": 0, "failed": 0}}

    def status(self, job_id):
        if self.state == "STARTING" and self.release.is_set():
            self.processed = min(len(self.calls), len(self.rows))
            self.state = "COMPLETED" if self.processed == len(self.rows) else "INTERRUPTED"
        return self.local_status(job_id)

    def results(self, job_id):
        return [{"row_index": i, "status": "completed", "classification": "PER"} for i in range(self.processed)]


def start(root, remote, mode=None):
    app = LocalUIApp(root, classification_engine=remote, engine_poll_interval=0.001)
    up = app.validate_upload("test.csv", b"provider;title;product_type;size;thumbnail;designs\n"
                             b"P;a;T;;https://images.invalid/a;\nP;b;T;;https://images.invalid/b;\nP;c;T;;https://images.invalid/c;\n")
    return app, app.start_engine_job(up.job_id, auto_resume=mode)


def test_safe_pause_survives_restart_and_resume_uses_same_job(tmp_path):
    remote = Remote(tmp_path)
    app, job = start(tmp_path, remote)
    assert app.pause_engine_job(job.job_id).to_dict()["pause_requested"]
    remote.release.set()
    wait_for_idle(job)
    assert remote.calls == [1] and job.to_dict()["processed"] == 1
    restart = LocalUIApp(tmp_path, classification_engine=remote, engine_poll_interval=0.001)
    restart.recover_modal_coordination()
    recovered = restart.get_engine_job(job.job_id)
    assert recovered.pause_requested and not recovered.active
    resumed = restart.resume_engine_job(job.job_id)
    wait_for_idle(resumed)
    assert remote.calls == [1, 2, 3] and resumed.to_dict()["state"] == "COMPLETED"


def test_reconnect_recovers_existing_attempt_without_browser_or_duplicate_submit(tmp_path, monkeypatch):
    monkeypatch.setattr("product_classifier.local_ui.MODAL_RECOVERY_DELAYS", (0.001, 0.001))
    remote = Remote(tmp_path)
    normal_status = remote.status
    remote.status = lambda jid: {"state": "UNKNOWN", "attempt": 1, "processed": None}
    app, first = start(tmp_path, remote)
    wait_for_idle(first)
    assert remote.calls == [1] and first.to_dict()["state"] == "UNKNOWN"
    restart = LocalUIApp(tmp_path, classification_engine=remote, engine_poll_interval=0.001)
    remote.status = normal_status
    remote.release.set()
    restart.recover_modal_coordination()
    recovered = restart.get_engine_job(first.job_id)
    wait_for_idle(recovered)
    assert remote.calls == [1, 2, 3]
    assert recovered.to_dict()["processed"] == 3
