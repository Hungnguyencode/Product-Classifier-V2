"""The 7-day approval ends while a Cloud job it authorized is unsynced (RC.27 final fix).

Before: restart skipped the expired profile, Connect answered APPROVAL_EXPIRED and Thiết lập AI answered
JOB_ACTIVE_OR_UNKNOWN, so the results stayed on Modal. Now: an observe-only connection (no submit, no resume, no scope
change) syncs the job; then an Owner/Manager renewal keeps the paused job's scope so it continues from its checkpoint.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from product_classifier import modal_connection as mc
from product_classifier import modal_onboarding as mo
from product_classifier import user_messages
from product_classifier.modal_backend import ModalTransport
from product_classifier.production import worker_compatibility_candidates, worker_compatibility_sha256
from product_classifier.remote import RemoteError
from product_classifier.ui_backend import build_managed_modal_engine
from tests.parity.test_production_backend import HOST

AUDIT = "audit-" + "a" * 32
PAST = datetime(2026, 12, 9, 17, 49, 46, tzinfo=timezone.utc)
JOB = "0123456789abcdef"


def _scope(hosts=(HOST,), approval=AUDIT):
    return mo.build_profile_scope(modal_app="pc-c05-r03-v1", modal_environment="main", written_approval=approval,
                                  data_approval=approval, media_hosts=list(hosts), provider_permitted=True)


def _binding(profile):
    return {"workspace": "ws", "app": "pc-c05-r03-v1", "environment": "main", "app_id": "ap-1",
            "deployment_version": 20, "function_id": "fu-run", "volume_id": "vo-jobs", "dict_id": "di-attempts",
            "scope_function_id": "fu-scope", "background_function_id": "fu-bg",
            "scope_sha256": mc.scope_sha(profile.config)}


# --- Real connect(): observe-only mode -----------------------------------------------------------------------------

def _sdk(probes):
    class Handle:
        def __init__(self, object_id):
            self.object_id = object_id

        def hydrate(self):
            return None

        def remote(self, *args):
            probes.append(args)
            return False  # The deployed scope check answers False once an audit approval has ended.

    return SimpleNamespace(
        Client=SimpleNamespace(from_credentials=lambda tid, tsec: SimpleNamespace(workspace="ws", close=lambda: None)),
        Function=SimpleNamespace(from_name=lambda app, fn, *, environment_name, client: Handle(f"fu-{fn}")),
        Volume=SimpleNamespace(from_name=lambda name, *, environment_name, client: Handle(f"vo-{name}")),
        Dict=SimpleNamespace(from_name=lambda name, *, environment_name, client: Handle(f"di-{name}")))


def _real_connect(profile, probes, **kwargs):
    return mc.connect(profile, ("ak", "VALID-SECRET"), sdk=_sdk(probes), workspace_lookup=lambda c: c.workspace,
                      deployment_lookup=lambda c, a, e: ("ap-1", 20), **kwargs)


def test_connect_observes_an_ended_approval_only_when_asked_and_never_submits():
    expired = mc.Profile(id="p", workspace="ws", expires_at=PAST, config=_scope())
    probes = []
    with pytest.raises(mc.ConnectionError, match="^APPROVAL_EXPIRED$"):
        _real_connect(expired, probes)
    with pytest.raises(mc.ConnectionError, match="^APPROVAL_EXPIRED$"):
        _real_connect(expired, probes, reconcile_only=True)  # The legacy-worker observe mode is not widened.
    with pytest.raises(ValueError):
        _real_connect(expired, probes, observe_expired=True)  # Only together with reconcile_only.
    transport = _real_connect(expired, probes, reconcile_only=True, observe_expired=True)
    assert transport.reconcile_only and transport.observe_expired and probes == []
    assert transport.binding["scope_sha256"] == mc.scope_sha(expired.config)
    transport.check()  # Later checks still verify workspace and deployment, without the ended scope probe.
    with pytest.raises(RemoteError):
        transport.submit_attempt({"job_id": JOB, "attempt": 1}, b"{}", b"")
    unapproved = mc.Profile(id="q", workspace="ws", expires_at=PAST, config=mo.build_profile_scope(
        modal_app="pc-c05-r03-v1", modal_environment="main"))
    with pytest.raises(mc.ConnectionError, match="^APPROVAL_REQUIRED$"):
        _real_connect(unapproved, probes, reconcile_only=True, observe_expired=True)


def test_observe_only_connection_still_refuses_another_workspace():
    expired = mc.Profile(id="p", workspace="other-ws", expires_at=PAST, config=_scope())
    with pytest.raises(mc.ConnectionError, match="^WORKSPACE_MISMATCH$"):
        _real_connect(expired, [], reconcile_only=True, observe_expired=True)


# --- Engine: restart, connect, start, resume, renew ----------------------------------------------------------------

@pytest.fixture
def expired_job(tmp_path, monkeypatch):
    cfg_dir = tmp_path / "config"
    mo.save_profile_entry(cfg_dir, profile_id="personal-rc5", workspace="ws", scope=_scope(),
                          expires_at=(datetime.now(timezone.utc) + timedelta(days=1)).isoformat())
    mo.write_credentials_atomic(cfg_dir, "personal-rc5", "ak", "VALID-SECRET")
    raw = json.loads((cfg_dir / "modal-profiles.json").read_text(encoding="utf-8"))
    raw["personal-rc5"]["expires_at"] = PAST.isoformat()
    (cfg_dir / "modal-profiles.json").write_text(json.dumps(raw), encoding="utf-8")
    (cfg_dir / "last-profile.json").write_text(json.dumps({"profile_id": "personal-rc5"}), encoding="utf-8")
    profile = mc.ModalProfiles(cfg_dir).profiles()["personal-rc5"]
    job = {"job_id": JOB, "state": "RUNNING", "modal_connection": _binding(profile), "media_hosts": [HOST]}
    connects = []

    def fake_connect(prof, credentials, *, reconcile_only=False, observe_expired=False, **kw):
        # Same contract as the real connect (tested above): an ended approval only in observe-only mode.
        if prof.expires_at <= datetime.now(timezone.utc) and not observe_expired:
            raise mc.ConnectionError("APPROVAL_EXPIRED")
        connects.append({"reconcile_only": reconcile_only, "observe_expired": observe_expired})
        return SimpleNamespace(client=SimpleNamespace(close=lambda: None), check=lambda: None, binding=_binding(prof),
                               reconcile_only=reconcile_only, observe_expired=observe_expired,
                               worker_sha256=worker_compatibility_sha256())

    monkeypatch.setattr(mc, "connect", fake_connect)
    monkeypatch.setattr(mo, "inspect_workspace", lambda prof, c, **kw: {
        "profile_id": prof.id, "account_verified": True, "workspace_matches": True, "infrastructure_ready": True,
        "approval_expired": True, "approval_ready": False, "readiness_state": "APPROVAL_EXPIRED"})
    runs = []
    monkeypatch.setattr(mo, "guided_setup", lambda prof, pair, **kw: runs.append(kw) or {"inspection": {}})
    engine = build_managed_modal_engine(tmp_path / "work", cfg_dir)
    backend = SimpleNamespace(status=lambda: dict(job), abandonment=lambda: None, root=tmp_path / "job")
    engine._backends[JOB] = backend
    monkeypatch.setattr(engine, "_get_backend", lambda job_id: backend)
    monkeypatch.setattr(engine, "find_active_or_unknown_job",
                        lambda: (JOB, job["state"]) if job["state"] == "RUNNING" else None)
    stored = {p.name: p.read_bytes() for p in [cfg_dir / "modal-profiles.json",
                                                *sorted((cfg_dir / "modal-credentials").iterdir())]}
    return SimpleNamespace(engine=engine, job=job, connects=connects, runs=runs, cfg_dir=cfg_dir, stored=stored,
                           profile=profile)


def _unchanged(f):
    files = [f.cfg_dir / "modal-profiles.json", *sorted((f.cfg_dir / "modal-credentials").iterdir())]
    return {p.name: p.read_bytes() for p in files} == f.stored


def _observing(status):
    return (status["state"], status["observe_only"], status["approval_expired"], status["can_start"],
            status["error"]) == ("CONNECTED", True, True, False, None)


def test_restart_observes_the_unsynced_job_of_an_ended_approval(expired_job):
    assert expired_job.engine.restore_connection() == "personal-rc5"
    assert expired_job.connects == [{"reconcile_only": True, "observe_expired": True}]
    assert _observing(expired_job.engine.connection_status())
    assert _unchanged(expired_job) and not (expired_job.cfg_dir / "modal-scope-audit").exists()  # Nothing renewed.


def test_connect_observes_and_replaces_a_session_that_ended_while_open(expired_job):
    engine = expired_job.engine
    ended = mc.ModalProfiles(expired_job.cfg_dir).profiles()["personal-rc5"]
    engine._connection = (ended, SimpleNamespace(client=SimpleNamespace(close=lambda: None), binding=_binding(ended)),
                          engine._credential_digest(engine.profiles.credentials(ended)))
    assert engine.connection_status()["state"] == "INVALID"  # A normal session whose approval ended.
    assert _observing(engine.change_connection("select", "personal-rc5"))


def test_observe_only_never_starts_resumes_renews_or_changes_scope(expired_job):
    engine = expired_job.engine
    engine.change_connection("select", "personal-rc5")
    with pytest.raises(RuntimeError, match="Duplicate submission blocked"):  # Running: only monitored, as before.
        engine.resume(JOB)
    expired_job.job["state"] = "PARTIAL"  # Synced: no job active any more.
    with pytest.raises(RemoteError, match="chỉ để theo dõi"):
        engine.start([{"provider": "P", "title": "T", "product_type": "Mug", "size": "M", "thumbnail": "",
                       "designs": f"https://{HOST}/a.png"}], filename="x.csv")
    with pytest.raises(RemoteError, match="chỉ để theo dõi"):
        engine.resume(JOB)
    assert user_messages.is_user_facing(user_messages.APPROVAL_EXPIRED_OBSERVE_ONLY)
    assert _unchanged(expired_job)


def test_renewal_waits_for_the_sync_and_then_keeps_the_paused_job_scope(expired_job):
    engine = expired_job.engine
    engine.change_connection("select", "personal-rc5")
    setup = dict(confirm_workspace="ws", acknowledge_cost_and_permissions=True, upload_sha256=None,
                 expected_app="pc-c05-r03-v1", expected_environment="main")
    with pytest.raises(mc.ConnectionError, match="^JOB_ACTIVE_OR_UNKNOWN$"):  # Still running: sync first.
        engine.start_workspace_setup("personal-rc5", action="setup_ai", hosts=(), **setup)
    expired_job.job["state"] = "PARTIAL"
    paused = engine.connection_status()["profiles"][0]["paused_jobs"]
    assert paused == [{"job_id": JOB, "media_hosts": [HOST]}]
    with pytest.raises(mc.ConnectionError, match="^RESUMABLE_JOB_SCOPE_LOCKED$") as caught:  # New hosts: refused.
        engine.start_workspace_setup("personal-rc5", action="setup_ai", hosts=("cdn.other.example",), **setup)
    assert JOB in caught.value.detail and "giữ nguyên nguồn ảnh" in caught.value.detail
    with pytest.raises(mc.ConnectionError, match="^RESUMABLE_JOB_SCOPE_LOCKED$"):  # Update AI stays locked.
        engine.start_workspace_setup("personal-rc5", action="update_ai", hosts=(), **setup)
    started = engine.start_workspace_setup("personal-rc5", action="setup_ai", hosts=(), **setup)
    snap = started
    import time
    deadline = time.monotonic() + 5
    while snap["state"] not in ("COMPLETED", "FAILED") and time.monotonic() < deadline:
        time.sleep(0.01)
        snap = engine.get_workspace_setup(started["setup_id"])
    assert snap["state"] == "COMPLETED"
    assert expired_job.runs == [{"directory": expired_job.cfg_dir, "action": "setup_ai", "hosts": (HOST,),
                                 "upload_sha256": None, "keep_deployment": True}]


def test_a_valid_profile_without_jobs_connects_normally(expired_job, monkeypatch):
    raw = json.loads((expired_job.cfg_dir / "modal-profiles.json").read_text(encoding="utf-8"))
    raw["personal-rc5"]["expires_at"] = "2099-01-01T00:00:00+00:00"
    (expired_job.cfg_dir / "modal-profiles.json").write_text(json.dumps(raw), encoding="utf-8")
    expired_job.job["state"] = "COMPLETED"
    status = expired_job.engine.change_connection("select", "personal-rc5")
    assert (status["state"], status["observe_only"], status["can_start"]) == ("CONNECTED", False, True)
    assert expired_job.connects == [{"reconcile_only": False, "observe_expired": False}]


# --- guided_setup: a renewal that keeps the scope -------------------------------------------------------------------

@pytest.fixture
def renewal(tmp_path, monkeypatch):
    profile = mo.save_profile_entry(tmp_path, profile_id="personal-rc5", workspace="ws", scope=_scope(),
                                    expires_at="2099-01-01T00:00:00+00:00")
    profile = mc.Profile(id=profile.id, workspace=profile.workspace, expires_at=PAST, config=profile.config)
    state = {"deploys": 0, "secrets": [], "probe": [], "connect": [], "worker": worker_compatibility_sha256(),
             "scope": mc.scope_sha(profile.config),
             "inspect": {"storage": {"all_ready": True}, "model_cache": {"status": "ready"}}}

    class Probe:
        def remote(self, scope, worker=None, *rest):
            state["probe"].append((scope, worker))
            return scope == state["scope"] and worker == state["worker"]

    sdk = SimpleNamespace(
        Client=SimpleNamespace(from_credentials=lambda *a: SimpleNamespace(close=lambda: None)),
        Function=SimpleNamespace(from_name=lambda *a, **kw: Probe()),
        Secret=SimpleNamespace(objects=SimpleNamespace(create=lambda *a, **kw: None),
                               from_name=lambda *a, **kw: SimpleNamespace(update=state["secrets"].append)))
    monkeypatch.setattr(mo, "_check_sdk_runtime", lambda sdk_=None: sdk)
    monkeypatch.setattr(mo, "inspect_workspace", lambda p, c, **kw: {
        "workspace_matches": True, "infrastructure_ready": True,
        "deployment": {"exists": True, "run_gpu_ready": True, "scope_fn_ready": True},
        "environment": {"exists": True}, **state["inspect"]})
    monkeypatch.setattr(mo, "_role_and_identity", lambda c, ws: {"workspace_id": "w", "actor_sha256": "b" * 64,
                                                                 "role": "manager"})
    monkeypatch.setattr(mo, "deploy_workspace_infrastructure", lambda *a, **kw: state.__setitem__(
        "deploys", state["deploys"] + 1))
    monkeypatch.setattr(mo, "bootstrap_workspace_model_cache", lambda *a, **kw: pytest.fail("no GPU preflight"))
    monkeypatch.setattr(mc, "connect", lambda p, c, **kw: state["connect"].append(kw) or SimpleNamespace(
        client=SimpleNamespace(close=lambda: None)))
    return SimpleNamespace(profile=profile, state=state, directory=tmp_path)


def test_renewal_with_a_paused_job_keeps_the_scope_and_only_moves_the_end(renewal):
    before = mc.scope_sha(renewal.profile.config)
    result = mo.guided_setup(renewal.profile, ("ak", "VALID-SECRET"), directory=renewal.directory,
                             action="setup_ai", hosts=(HOST,), keep_deployment=True)
    saved = mc.ModalProfiles(renewal.directory).profiles()["personal-rc5"]
    assert saved.config == renewal.profile.config and mc.scope_sha(saved.config) == before  # Same binding.
    assert timedelta(days=6, hours=23) < saved.expires_at - datetime.now(timezone.utc) <= timedelta(days=7)
    audit = json.loads((renewal.directory / "modal-scope-audit" / f"{result['audit_id']}.json").read_text("utf-8"))
    assert audit["renews"] == AUDIT and audit["media_hosts"] == [HOST] and audit["role"] == "manager"
    assert audit["confirmed_data_authority"] is True and audit["id"] != AUDIT
    payload = renewal.state["secrets"][-1]
    assert json.loads(payload["C05_MODAL_ADMIN_JSON"])["written_approval"] == AUDIT
    assert payload["C05_MODAL_SCOPE_EXPIRES_AT"] == saved.expires_at.isoformat()
    assert renewal.state["deploys"] == 0
    assert renewal.state["connect"][-1]["expected_worker_sha256"] == worker_compatibility_candidates()


def test_renewal_with_a_paused_job_never_redeploys_an_other_worker(renewal):
    renewal.state["worker"] = "f" * 64  # Not a released worker of this Desktop.
    with pytest.raises(mc.ConnectionError):
        mo.guided_setup(renewal.profile, ("ak", "VALID-SECRET"), directory=renewal.directory,
                        action="setup_ai", hosts=(HOST,), keep_deployment=True)
    assert renewal.state["deploys"] == 0


@pytest.mark.parametrize("problem", ["hosts", "external", "storage", "cache"])
def test_renewal_that_would_change_the_scope_is_refused_before_any_approval(renewal, problem):
    profile, hosts = renewal.profile, (HOST,)
    if problem == "hosts":
        hosts = (HOST, "cdn.other.example")
    if problem == "external":
        profile = mc.Profile(id=profile.id, workspace="ws", expires_at=PAST, config=_scope(approval="IT-2026-001"))
    if problem == "storage":
        renewal.state["inspect"]["storage"] = {"all_ready": False}
    if problem == "cache":
        renewal.state["inspect"]["model_cache"] = {"status": "missing"}
    with pytest.raises(mc.ConnectionError, match="^RESUMABLE_JOB_SCOPE_LOCKED$"):
        mo.guided_setup(profile, ("ak", "VALID-SECRET"), directory=renewal.directory, action="setup_ai",
                        hosts=hosts, keep_deployment=True)
    assert not (renewal.directory / "modal-scope-audit").exists() and renewal.state["secrets"] == []
    assert renewal.state["deploys"] == 0


def test_renewal_of_an_automatic_policy_scope_keeps_it_and_claims_no_named_hosts(tmp_path, renewal):
    auto = mo.save_profile_entry(tmp_path / "auto", profile_id="personal-rc5", workspace="ws",
                                 scope=_scope(hosts=(mo.AUTO_POLICY_HOST,)), expires_at="2099-01-01T00:00:00+00:00")
    auto = mc.Profile(id=auto.id, workspace="ws", expires_at=PAST, config=auto.config)
    renewal.state["scope"] = mc.scope_sha(auto.config)
    result = mo.guided_setup(auto, ("ak", "VALID-SECRET"), directory=tmp_path / "auto", action="setup_ai",
                             hosts=(mo.AUTO_POLICY_HOST,), keep_deployment=True)
    saved = mc.ModalProfiles(tmp_path / "auto").profiles()["personal-rc5"]
    assert saved.config == auto.config
    audit = json.loads((tmp_path / "auto" / "modal-scope-audit" / f"{result['audit_id']}.json").read_text("utf-8"))
    assert audit["media_hosts"] == [mo.AUTO_POLICY_HOST] and audit["confirmed_data_authority"] is False
