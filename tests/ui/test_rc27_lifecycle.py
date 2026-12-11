"""RC.25/RC.26 lifecycle kept in RC.27: restart restores the saved connection without a token or Thiết lập AI, and the
in-place media scope confirmation never touches a running or paused job, its checkpoint, or the connection it uses.

Window close, remote continuation, pause/resume, checkpoint and recovery have their own suites (test_rc25_desktop_edition,
test_auto_resume, test_modal_background, test_recovery_background, test_interrupted_job_deadlock, test_modal_backend).
"""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from product_classifier import modal_connection as mc
from product_classifier.local_ui import LocalUIApp
from product_classifier.ui_backend import build_managed_modal_engine
from tests.ui.test_connection_expiry import _setup, _unchanged, guided, workspace  # noqa: F401

BINDING = {"workspace": "ws", "app": "pc-c05-r03-v1", "environment": "main"}


def _restart(ws):
    """A fresh process: new engine on the same data directory, nothing kept in memory."""
    return build_managed_modal_engine(ws.cfg_dir.parent / "work", ws.cfg_dir)


def test_restart_restores_the_last_connected_profile_without_token_or_setup(workspace):
    workspace.engine.change_connection("select", "fresh")
    saved = json.loads((workspace.cfg_dir / "last-profile.json").read_text(encoding="utf-8"))
    # Only an id and public fingerprints; RC.28 Desktop adds when it was last verified (no credential).
    assert {key: saved[key] for key in ("profile_id", "worker_sha256")} == {"profile_id": "fresh", "worker_sha256": "w" * 64}
    assert saved.keys() <= {"profile_id", "worker_sha256", "verified"}
    assert set(saved.get("verified", {})) <= {"profile_sha256", "binding", "verified_at"}
    engine = _restart(workspace)
    assert engine.restore_connection() == "fresh"
    status = engine.connection_status()
    assert status["state"] == "CONNECTED" and status["profile_id"] == "fresh"
    assert workspace.calls["connect"] == ["fresh", "fresh"]  # The same verified Connect, with the stored credentials.
    assert not (workspace.cfg_dir / "modal-scope-audit").exists()  # No Thiết lập AI, no approval granted.
    assert _unchanged(workspace)


def test_restart_never_uses_an_expired_profile(workspace):
    (workspace.cfg_dir / "last-profile.json").write_text(json.dumps({"profile_id": "personal-rc5"}), encoding="utf-8")
    engine = _restart(workspace)
    assert engine.restore_connection() == "fresh"  # The only valid profile; the expired one is skipped, not probed.
    assert "personal-rc5" not in workspace.calls["connect"]
    assert _unchanged(workspace)


def test_restart_reconnects_to_the_binding_of_a_job_still_running_on_modal(workspace, monkeypatch):
    # The app was closed (or the PC shut down) while a job ran on Modal: the remote job is not cancelled, and the
    # restart reconnects to the same workspace/app/environment so monitoring and result download can continue.
    engine = _restart(workspace)
    job = SimpleNamespace(status=lambda: {"state": "RUNNING", "modal_connection": BINDING}, abandonment=lambda: None)
    engine._backends["0123456789abcdef"] = job
    monkeypatch.setattr(engine, "find_active_or_unknown_job", lambda: ("0123456789abcdef", "RUNNING"))
    monkeypatch.setattr(engine, "_get_backend", lambda job_id: job)
    assert engine.restore_connection() == "fresh"
    assert engine.connection_status()["profile_id"] == "fresh"


def test_app_start_reconnects_then_resumes_monitoring(tmp_path):
    order = []
    engine = SimpleNamespace(profiles=object(), restore_connection=lambda: order.append("restore"))
    app = LocalUIApp(tmp_path, classification_engine=engine)
    app._is_managed_modal = lambda: True
    app.recover_modal_coordination = lambda **kw: order.append("monitor")
    app.restore_modal_session()
    assert order == ["restore", "monitor"]


def test_scope_confirmation_never_releases_a_connection_with_a_paused_job(guided, monkeypatch):
    engine = guided.engine
    engine.change_connection("select", "fresh")
    checkpoint = guided.cfg_dir.parent / "checkpoint.sqlite3"
    checkpoint.write_bytes(b"durable rows")
    paused = SimpleNamespace(status=lambda: {"state": "PARTIAL", "job_id": "0123456789abcdef",
                                             "modal_connection": BINDING}, abandonment=lambda: None)
    engine._backends["0123456789abcdef"] = paused
    with pytest.raises(mc.ConnectionError, match="^RESUMABLE_JOB_SCOPE_LOCKED$"):
        _setup(engine)
    assert engine.connection_status()["state"] == "CONNECTED"
    assert guided.runs == [] and checkpoint.read_bytes() == b"durable rows"
    assert _unchanged(guided)
