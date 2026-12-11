"""RC.28 Desktop (PO 2026-12-11): opening the app with a saved connection.

* While the saved account reconnects, the UI says "Đang kết nối lại…", never "Demo", and Connect is locked; a
  user action during that time is answered RECONNECTING instead of the generic busy error.
* A saved connection that was verified at its last connect and has not changed since (profile, scope, approval and
  its end, credentials present, a worker this Desktop accepts, no job to reconcile) is usable at once while it is
  verified again in the background. A failed verification ends that state and its reason is reported.
* A submission waits for that verification and then runs every check exactly as before.
"""
from __future__ import annotations

import json
import logging
import re
import threading
import time
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from product_classifier import modal_connection as mc
from product_classifier import production
from product_classifier.ui_backend import build_managed_modal_engine
from tests.ui.test_connection_expiry import workspace  # noqa: F401

WORKER = "w" * 64
APP_JS = Path(__file__).resolve().parents[2] / "src" / "product_classifier" / "ui_assets" / "app.js"


@pytest.fixture
def saved(workspace, monkeypatch):
    """The last session connected `fresh` successfully; this Desktop accepts its worker."""
    monkeypatch.setattr(production, "worker_compatibility_candidates", lambda: (WORKER,))
    workspace.engine.change_connection("select", "fresh")
    workspace.calls["connect"].clear()
    return workspace


def _restart(ws):
    return build_managed_modal_engine(ws.cfg_dir.parent / "work", ws.cfg_dir)


def _gate_connect(monkeypatch, *, error=None):
    """Hold the background verification until released; then succeed or fail with ``error``."""
    gate, entered = threading.Event(), threading.Event()

    def connect(profile, credentials, **kw):
        entered.set()
        assert gate.wait(10)
        if error is not None:
            raise error
        return SimpleNamespace(client=SimpleNamespace(close=lambda: None), check=lambda: None,
                               worker_sha256=WORKER, binding={"workspace": "ws", "app": "pc-c05-r03-v1",
                                                              "environment": "main"})

    monkeypatch.setattr(mc, "connect", connect)
    return gate, entered


def _start_restore(engine):
    thread = threading.Thread(target=engine.restore_connection, daemon=True)
    thread.start()
    return thread


def test_a_full_connect_records_its_verification_without_any_credential(saved):
    raw = (saved.cfg_dir / "last-profile.json").read_text(encoding="utf-8")
    record = json.loads(raw)
    assert record["profile_id"] == "fresh" and record["worker_sha256"] == WORKER
    assert set(record["verified"]) == {"profile_sha256", "binding", "verified_at"}
    assert record["verified"]["binding"] == {"workspace": "ws", "app": "pc-c05-r03-v1", "environment": "main"}
    assert "VALID-SECRET" not in raw and "ak-fresh" not in raw


def test_a_verified_saved_connection_is_usable_at_once_and_verified_in_the_background(saved, monkeypatch, caplog):
    gate, entered = _gate_connect(monkeypatch)
    engine = _restart(saved)
    caplog.set_level(logging.INFO, logger="product_classifier.ui_backend")
    thread = _start_restore(engine)
    assert entered.wait(5)
    status = engine.connection_status()
    assert status["state"] == "CONNECTED" and status["verifying"] is True and status["restoring"] is True
    assert status["profile_id"] == "fresh" and status["can_start"] is True and status["error"] is None
    assert status["binding"]["workspace"] == "ws"
    assert engine._connection is None  # Nothing can be submitted on it before the verification ends.
    gate.set()
    thread.join(5)
    status = engine.connection_status()
    assert status["state"] == "CONNECTED" and status["verifying"] is False and status["restoring"] is False
    assert status["restore_failure"] is None and engine._connection is not None
    messages = [record.getMessage() for record in caplog.records]
    assert any(m.startswith("Saved Modal connection usable while verifying") for m in messages)
    assert any(m.startswith("Saved Modal connection verified") for m in messages)


def test_a_failed_background_verification_ends_the_usable_state_with_its_reason(saved, monkeypatch):
    gate, entered = _gate_connect(monkeypatch, error=mc.ConnectionError("AUTHENTICATION_FAILED"))
    engine = _restart(saved)
    thread = _start_restore(engine)
    assert entered.wait(5) and engine.connection_status()["verifying"] is True
    gate.set()
    thread.join(5)
    status = engine.connection_status()
    assert status["state"] == "DISCONNECTED" and status["verifying"] is False and status["can_start"] is False
    assert status["restore_failure"] == "AUTHENTICATION_FAILED" and engine._connection is None


def test_an_error_without_a_code_is_still_reported(saved, monkeypatch):
    gate, _ = _gate_connect(monkeypatch, error=OSError("offline"))
    gate.set()
    engine = _restart(saved)
    engine.restore_connection()
    assert engine.connection_status()["restore_failure"] == "RESTORE_FAILED"


def _assert_reconnecting_only(saved, monkeypatch, engine):
    gate, entered = _gate_connect(monkeypatch)
    thread = _start_restore(engine)
    assert entered.wait(5)
    status = engine.connection_status()
    assert status["state"] == "DISCONNECTED" and status["restoring"] is True and status["verifying"] is False
    assert status["can_start"] is False
    gate.set()
    thread.join(5)
    assert engine.connection_status()["state"] == "CONNECTED"


@pytest.mark.parametrize("change", ["no_record", "profile", "credentials", "worker", "binding"])
def test_anything_changed_since_the_last_verification_waits_for_the_full_connect(saved, monkeypatch, change):
    path = saved.cfg_dir / "last-profile.json"
    record = json.loads(path.read_text(encoding="utf-8"))
    if change == "no_record":
        record.pop("verified")  # RC.28 and older wrote no verification record.
    elif change == "profile":
        raw = json.loads((saved.cfg_dir / "modal-profiles.json").read_text(encoding="utf-8"))
        raw["fresh"]["expires_at"] = (mc.datetime.fromisoformat(raw["fresh"]["expires_at"])
                                      + timedelta(days=1)).isoformat()  # A renewal changes the scope's end.
        (saved.cfg_dir / "modal-profiles.json").write_text(json.dumps(raw), encoding="utf-8")
    elif change == "credentials":
        for item in (saved.cfg_dir / "modal-credentials").iterdir():
            if "fresh" in item.name:
                item.unlink()
    elif change == "worker":
        record["worker_sha256"] = "x" * 64
    elif change == "binding":
        record["verified"]["binding"]["workspace"] = "other"
    path.write_text(json.dumps(record), encoding="utf-8")
    engine = _restart(saved)
    if change == "credentials":
        assert engine._provisional_connection() is None
        return
    _assert_reconnecting_only(saved, monkeypatch, engine)


def test_an_ended_approval_is_never_shown_as_usable(saved, monkeypatch):
    engine = _restart(saved)
    profile = engine.profiles.profiles()["fresh"]
    ended = replace(profile, expires_at=mc.datetime.now(mc.timezone.utc) - timedelta(seconds=1))
    monkeypatch.setattr(engine.profiles, "profiles", lambda: {"fresh": ended})
    assert engine._provisional_connection() is None


def test_a_job_to_reconcile_always_waits_for_the_full_connect(saved, monkeypatch):
    engine = _restart(saved)
    monkeypatch.setattr(engine, "find_active_or_unknown_job", lambda: ("0123456789abcdef", "UNKNOWN"))
    assert engine._provisional_connection() is None


def test_user_actions_during_the_reconnect_are_answered_reconnecting(saved, monkeypatch):
    gate, entered = _gate_connect(monkeypatch)
    engine = _restart(saved)
    thread = _start_restore(engine)
    assert entered.wait(5)
    for action in (lambda: engine.change_connection("select", "fresh"), lambda: engine.change_connection("check"),
                   lambda: engine.inspect_profile("fresh")):
        with pytest.raises(mc.ConnectionError, match="^RECONNECTING$"):
            action()
    gate.set()
    thread.join(5)
    assert engine.change_connection("check")["state"] == "CONNECTED"


def test_a_submission_waits_for_the_verification_then_checks_as_before(saved, monkeypatch):
    gate, entered = _gate_connect(monkeypatch)
    engine = _restart(saved)
    thread = _start_restore(engine)
    assert entered.wait(5)
    seen = {}

    def submit():
        seen["background"] = engine.supports_background_jobs()  # The first call the submit path makes.
        seen["connection"] = engine._connection is not None

    worker = threading.Thread(target=submit)
    worker.start()
    time.sleep(0.3)
    assert worker.is_alive() and not seen  # Still waiting on the verification.
    gate.set()
    worker.join(5)
    thread.join(5)
    assert seen["connection"] is True


def test_start_waits_before_taking_the_submission_lock():
    from product_classifier import ui_backend

    source = Path(ui_backend.__file__).read_text(encoding="utf-8")
    start = source[source.index("    def start(\n"):]
    assert start.index("self.await_restore()") < start.index("with _submission_lock(self.jobs_root):")
    assert ui_backend.RESTORE_WAIT_SECONDS >= 60


def test_await_restore_returns_at_once_without_a_reconnect(saved):
    engine = _restart(saved)
    began = time.monotonic()
    engine.await_restore(timeout=5)
    assert time.monotonic() - began < 1


def test_the_ui_never_shows_demo_while_reconnecting_and_locks_connect():
    js = APP_JS.read_text(encoding="utf-8")
    badges = js[js.index("function renderGlobalConfigBadges()"):js.index("// --- Screen 1: Dashboard")]
    reconnect = badges.index('mc.restoring && !mc.verifying')
    assert reconnect < badges.index("Chưa kết nối · Demo")
    branch = badges[reconnect:badges.index("if (mc.supported === true) {", reconnect)]
    assert "Đang kết nối lại…" in branch and "Demo" not in branch
    panel = js[js.index("function renderCloudConnection()"):]
    assert re.search(r"connectBtn\.disabled = [^;]*restoring", panel)
    assert re.search(r"sel\.disabled = [^;]*restoring", panel)
    assert "Đã kết nối · đang xác minh" in panel
    assert "RECONNECTING:" in js and "restore_failure" in js
    html = (APP_JS.parent / "index.html").read_text(encoding="utf-8")
    assert '<span id="headerModeBadge" class="badge">Đang kiểm tra kết nối…</span>' in html
