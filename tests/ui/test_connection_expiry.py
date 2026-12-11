"""Connect must say why it failed: expired approval, missing approval, rejected token, network, old worker.

Regression for RC.27 acceptance: an expired 7-day approval made Connect fall back silently with a generic
APPROVAL_REQUIRED, the inspection still reported approval_ready=True and the renewal button stayed hidden.
"""
from __future__ import annotations

import json
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from product_classifier import modal_connection as mc
from product_classifier import modal_onboarding as mo
from product_classifier.ui_backend import build_managed_modal_engine
from tests.parity.test_production_backend import HOST

PAST = datetime(2026, 12, 9, 17, 49, 46, tzinfo=timezone.utc)


def _scope(approval="audit-0123456789abcdef"):
    return mo.build_profile_scope(modal_app="pc-c05-r03-v1", modal_environment="main", written_approval=approval,
                                  data_approval=approval, media_hosts=[HOST], provider_permitted=True)


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    """Saved profiles: personal-rc5 (expired audit approval), fresh (valid), pending (never approved)."""
    cfg_dir = tmp_path / "config"
    future = (datetime.now(timezone.utc) + timedelta(days=5)).isoformat()
    for pid, scope in (("personal-rc5", _scope()), ("fresh", _scope()),
                       ("pending", mo.build_profile_scope(modal_app="pc-c05-r03-v1", modal_environment="main"))):
        mo.save_profile_entry(cfg_dir, profile_id=pid, workspace="ws", scope=scope, expires_at=future)
        mo.write_credentials_atomic(cfg_dir, pid, f"ak-{pid}", "VALID-SECRET")
    raw = json.loads((cfg_dir / "modal-profiles.json").read_text(encoding="utf-8"))
    raw["personal-rc5"]["expires_at"] = PAST.isoformat()
    (cfg_dir / "modal-profiles.json").write_text(json.dumps(raw), encoding="utf-8")
    calls = {"connect": [], "inspect": [], "discover": []}
    behaviour = {"connect": None, "lookup": None}

    def fake_discover(profile, credentials):
        calls["discover"].append(profile.id)
        if behaviour["lookup"] is not None:
            raise behaviour["lookup"]
        return profile

    def fake_inspect(profile, credentials, **kw):
        calls["inspect"].append(profile.id)
        expired = profile.expires_at <= datetime.now(timezone.utc)
        summary = mo.profile_approval_summary(profile)
        return {"profile_id": profile.id, "expected_workspace": "ws", "actual_workspace": "ws",
                "account_verified": True, "workspace_matches": True, "infrastructure_ready": True,
                "approval_expired": expired, "approval_ready": summary["approved_for_ai"] and not expired,
                "readiness_state": "APPROVAL_EXPIRED" if expired else "INFRASTRUCTURE_PRESENT",
                "deployment": {"app": "pc-c05-r03-v1", "exists": True, "app_id": "ap-fixture",
                               "deployment_version": 20},
                "environment": {"target": "main", "exists": True}}

    def fake_connect(profile, credentials, **kw):
        calls["connect"].append(profile.id)
        if behaviour["connect"] is not None:
            raise behaviour["connect"]
        return SimpleNamespace(client=SimpleNamespace(close=lambda: None), check=lambda: None,
                               worker_sha256="w" * 64, binding={"workspace": "ws", "app": "pc-c05-r03-v1",
                                                                "environment": "main"})

    monkeypatch.setattr(mo, "discover_target", fake_discover)
    monkeypatch.setattr(mo, "inspect_workspace", fake_inspect)
    monkeypatch.setattr(mc, "connect", fake_connect)
    engine = build_managed_modal_engine(tmp_path / "work", cfg_dir)
    stored = {p.name: p.read_bytes() for p in [cfg_dir / "modal-profiles.json",
                                                *sorted((cfg_dir / "modal-credentials").iterdir())]}
    return SimpleNamespace(engine=engine, cfg_dir=cfg_dir, calls=calls, behaviour=behaviour, stored=stored)


def _unchanged(ws):
    files = [ws.cfg_dir / "modal-profiles.json", *sorted((ws.cfg_dir / "modal-credentials").iterdir())]
    return {p.name: p.read_bytes() for p in files} == ws.stored


def test_expired_profile_reports_expiry_without_touching_credentials_or_provider_scope(workspace):
    with pytest.raises(mc.ConnectionError, match="^APPROVAL_EXPIRED$"):
        workspace.engine.change_connection("select", "personal-rc5")
    assert workspace.calls["connect"] == []  # An expired scope is never used, not even to probe.
    status = workspace.engine.connection_status()
    assert status["state"] == "DISCONNECTED"
    profiles = {p["profile_id"]: p for p in status["profiles"]}
    assert profiles["personal-rc5"]["approval"]["expired"] is True
    assert profiles["personal-rc5"]["approval"]["approved_for_ai"] is True  # References are kept for renewal.
    inspection = profiles["personal-rc5"]["last_inspection"]
    assert inspection["readiness_state"] == "APPROVAL_EXPIRED"
    assert inspection["approval_ready"] is False and inspection["approval_expired"] is True
    assert _unchanged(workspace)
    assert not (workspace.cfg_dir / "modal-scope-audit").exists()  # No approval is granted by connecting.


def test_valid_profile_connects_and_unapproved_profile_still_needs_approval(workspace):
    assert workspace.engine.change_connection("select", "fresh")["state"] == "CONNECTED"
    profiles = {p["profile_id"]: p for p in workspace.engine.connection_status()["profiles"]}
    assert profiles["fresh"]["approval"]["expired"] is False
    workspace.engine.change_connection("disconnect")
    with pytest.raises(mc.ConnectionError, match="^APPROVAL_REQUIRED$"):
        workspace.engine.change_connection("select", "pending")
    assert workspace.calls["connect"] == ["fresh"]
    assert _unchanged(workspace)


def test_old_worker_is_reported_as_worker_mismatch_with_update_offered(workspace):
    workspace.behaviour["connect"] = mc.ConnectionError("WORKER_VERSION_MISMATCH")
    with pytest.raises(mc.ConnectionError, match="^WORKER_VERSION_MISMATCH$"):
        workspace.engine.change_connection("select", "fresh")
    profiles = {p["profile_id"]: p for p in workspace.engine.connection_status()["profiles"]}
    assert profiles["fresh"]["last_inspection"]["readiness_state"] == "WORKER_VERSION_MISMATCH"
    assert workspace.engine.connection_status()["state"] == "DISCONNECTED"
    assert _unchanged(workspace)


@pytest.mark.parametrize(("failure", "code"), [
    (OSError("unreachable"), "NETWORK_UNAVAILABLE"),
    (TimeoutError("slow"), "NETWORK_UNAVAILABLE"),
    (RuntimeError("rejected"), "AUTHENTICATION_FAILED"),
])
def test_unreachable_modal_is_not_reported_as_a_rejected_token(workspace, failure, code):
    workspace.behaviour["lookup"] = failure
    with pytest.raises(mc.ConnectionError, match=f"^{code}$"):
        workspace.engine.change_connection("select", "personal-rc5")
    assert _unchanged(workspace)


def test_lookup_failure_code_classifies_sdk_errors():
    from modal import exception as modal_exc
    from modal._utils.grpc_utils import RetryTimeoutError

    status = lambda name: SimpleNamespace(name=name)
    rejected = type("AuthError", (Exception,), {})()
    assert mc.lookup_failure_code(rejected) == "AUTHENTICATION_FAILED"
    assert mc.lookup_failure_code(type("GRPCError", (Exception,), {"status": status("UNAUTHENTICATED")})()) \
        == "AUTHENTICATION_FAILED"
    for exc in (modal_exc.ConnectionError("x"), RetryTimeoutError("x"), ConnectionResetError(),
                type("GRPCError", (Exception,), {"status": status("UNAVAILABLE")})()):
        assert mc.lookup_failure_code(exc) == "NETWORK_UNAVAILABLE", exc
    assert mc.lookup_failure_code(ValueError("Missing workspace name")) == "AUTHENTICATION_FAILED"
    assert mc.lookup_failure_code(mc.ConnectionError("WORKSPACE_MISMATCH")) == "WORKSPACE_MISMATCH"


def test_inspection_approval_ready_follows_expiry_and_network(tmp_path):
    profile = mo.save_profile_entry(tmp_path, profile_id="co", workspace="ws", scope=_scope(),
                                    expires_at="2099-01-01T00:00:00+00:00")
    sdk = SimpleNamespace(Client=SimpleNamespace(from_credentials=lambda *a: SimpleNamespace(close=lambda: None)))

    def inspect(prof, lookup):
        return mo.inspect_workspace(prof, ("ak-co", "VALID-SECRET"), sdk=sdk, workspace_lookup=lookup,
                                    deployment_lookup=lambda *a: (_ for _ in ()).throw(LookupError()),
                                    environments_lookup=lambda *a: ["main"])

    valid = inspect(profile, lambda c: "ws")
    assert valid["approval_ready"] is True and valid["approval_expired"] is False
    expired = inspect(replace(profile, expires_at=PAST), lambda c: "ws")
    assert expired["approval_ready"] is False and expired["approval_expired"] is True
    assert expired["readiness_state"] == "APPROVAL_EXPIRED"

    def offline(client):
        raise OSError("unreachable")

    def rejected(client):
        raise RuntimeError("rejected")

    assert inspect(profile, offline)["readiness_state"] == "NETWORK_UNAVAILABLE"
    assert inspect(profile, rejected)["readiness_state"] == "AUTHENTICATION_FAILED"
    assert inspect(profile, offline)["account_verified"] is False


# --- One Thiết lập AI flow: re-confirming the connected profile no longer needs Disconnect, setup, Connect. ---

def _setup(engine, profile_id="fresh", **overrides):
    args = dict(action="setup_ai", confirm_workspace="ws", acknowledge_cost_and_permissions=True,
                hosts=("cdn.example.com",), upload_sha256="a" * 64, expected_app="pc-c05-r03-v1",
                expected_environment="main")
    args.update(overrides)
    return engine.start_workspace_setup(profile_id, **args)


def _wait(engine, setup_id):
    import time
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        snap = engine.get_workspace_setup(setup_id)
        if snap["state"] in ("COMPLETED", "FAILED"):
            return snap
        time.sleep(0.01)
    raise AssertionError("setup did not finish")


@pytest.fixture
def guided(workspace, monkeypatch):
    runs = []

    def fake_guided_setup(profile, credentials, *, directory, action, hosts=(), upload_sha256=None, keep_deployment=False):
        # The real guided_setup checks the Owner/Manager role, writes the audit, updates the scope secret and redeploys
        # the worker only on a fingerprint mismatch (tests/ui/test_modal_onboarding.py). Here: what the engine does.
        runs.append({"profile": profile.id, "action": action, "hosts": hosts,
                     "connected_during_setup": workspace.engine.connection_status()["state"]})
        if workspace.behaviour.get("setup") is not None:
            raise workspace.behaviour["setup"]
        return {"audit_id": "audit-" + "f" * 32, "inspection": {"profile_id": profile.id}}

    monkeypatch.setattr(mo, "guided_setup", fake_guided_setup)
    workspace.runs = runs
    return workspace


def test_setup_on_the_connected_profile_releases_it_and_connect_restores_it(guided):
    engine = guided.engine
    assert engine.change_connection("select", "fresh")["state"] == "CONNECTED"
    started = _setup(engine)
    assert started["released_connection"] is True
    assert engine.connection_status()["state"] == "DISCONNECTED"  # Released like Disconnect, before any provider change.
    assert _wait(engine, started["setup_id"])["state"] == "COMPLETED"
    assert guided.runs == [{"profile": "fresh", "action": "setup_ai", "hosts": ("cdn.example.com",),
                            "connected_during_setup": "DISCONNECTED"}]
    # The UI reconnects through the normal verified Connect; nothing is connected implicitly.
    assert engine.connection_status()["state"] == "DISCONNECTED"
    assert engine.change_connection("select", "fresh")["state"] == "CONNECTED"
    assert guided.calls["connect"] == ["fresh", "fresh"]
    assert _unchanged(guided)  # The fake setup writes nothing: credentials and profiles are untouched by the engine.


def test_failed_setup_leaves_the_profile_reconnectable(guided):
    engine = guided.engine
    engine.change_connection("select", "fresh")
    guided.behaviour["setup"] = mc.ConnectionError("ROLE_NOT_ALLOWED")
    started = _setup(engine)
    snap = _wait(engine, started["setup_id"])
    assert snap["state"] == "FAILED" and snap["error"] == "ROLE_NOT_ALLOWED"
    assert engine.change_connection("select", "fresh")["state"] == "CONNECTED"
    assert _unchanged(guided)


@pytest.mark.parametrize(("overrides", "code"), [
    ({"acknowledge_cost_and_permissions": False}, "ADMIN_CONFIRMATION_REQUIRED"),
    ({"confirm_workspace": "other"}, "ADMIN_CONFIRMATION_REQUIRED"),
    ({"expected_app": "pc-other"}, "PROFILE_CHANGED"),
    ({"action": "update_ai"}, "PROFILE_IN_USE"),
])
def test_refused_setup_keeps_the_connection(guided, overrides, code):
    engine = guided.engine
    engine.change_connection("select", "fresh")
    with pytest.raises(mc.ConnectionError, match=f"^{code}$"):
        _setup(engine, **overrides)
    assert engine.connection_status()["state"] == "CONNECTED"
    assert guided.runs == []


def test_setup_never_releases_a_connection_with_a_job_running(guided, monkeypatch):
    engine = guided.engine
    engine.change_connection("select", "fresh")
    monkeypatch.setattr(engine, "find_active_or_unknown_job", lambda: ("0123456789abcdef", "RUNNING"))
    with pytest.raises(mc.ConnectionError, match="^JOB_ACTIVE_OR_UNKNOWN$"):
        _setup(engine)
    assert engine.connection_status()["state"] == "CONNECTED"
    assert guided.runs == []


def test_setup_on_another_profile_keeps_the_current_connection(guided):
    engine = guided.engine
    engine.change_connection("select", "fresh")
    started = _setup(engine, "personal-rc5", hosts=())
    assert "released_connection" not in started
    assert _wait(engine, started["setup_id"])["state"] == "COMPLETED"
    assert engine.connection_status()["profile_id"] == "fresh"


def test_approval_summary_marks_guided_profiles(tmp_path):
    guided_profile = mo.save_profile_entry(tmp_path, profile_id="g", workspace="ws", scope=_scope(),
                                           expires_at="2099-01-01T00:00:00+00:00")
    external = mo.save_profile_entry(tmp_path, profile_id="e", workspace="ws", scope=_scope("IT-APPROVAL-2026-001"),
                                     expires_at="2099-01-01T00:00:00+00:00")
    assert mo.profile_approval_summary(guided_profile)["guided"] is True
    assert mo.profile_approval_summary(external)["guided"] is False


def test_the_connection_is_released_before_the_setup_thread_can_run(guided, monkeypatch):
    """Regression (flaky under load in the full suite): the setup thread was started before the connection was
    released, so a thread scheduled at once ran the setup while still connected. Run it synchronously."""
    class Immediate:
        def __init__(self, target, daemon=None, name=None):
            self.target = target

        def start(self):
            self.target()

    monkeypatch.setattr(mo.threading, "Thread", Immediate)
    engine = guided.engine
    assert engine.change_connection("select", "fresh")["state"] == "CONNECTED"
    started = _setup(engine)
    assert started["state"] == "COMPLETED" and started["released_connection"] is True
    assert guided.runs[0]["connected_during_setup"] == "DISCONNECTED"
