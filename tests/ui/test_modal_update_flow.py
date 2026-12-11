"""Exercise update through the local HTTP API and the real SDK-facing control flow."""

import base64
import json
import threading
import time
from types import SimpleNamespace

import modal
import pytest
from modal_proto import api_pb2

from product_classifier import modal_connection as mc
from product_classifier import modal_onboarding as mo
from product_classifier.local_ui import LocalUIApp, create_server
from product_classifier.production import (
    LEGACY_WORKER_SHA256, ProductionBackend, ProductionConfig, worker_bundle_sha256, worker_compatibility_sha256,
)
from product_classifier.production_recovery import PUBLIC_HTTPS
from product_classifier.ui_backend import build_managed_modal_engine
from tests.parity.test_production_backend import HOST, products
from tests.ui.test_local_ui import _get_json, _post_json
from tests.ui.test_modal_onboarding import _approved_scope


@pytest.mark.parametrize(("scenario", "failure"), [
    ("stale_running", None), ("volume_receipt", None), ("local_stale", None),
    ("queue", "JOB_ACTIVE_OR_UNKNOWN"), ("partial", "JOB_ACTIVE_OR_UNKNOWN"),
    ("paused_not_abandoned", "RESUMABLE_JOB_SCOPE_LOCKED"), ("paused_abandoned", None),
    ("paused_abandoned_but_resumed_remotely", "JOB_ACTIVE_OR_UNKNOWN"),
    ("unknown_call", "JOB_ACTIVE_OR_UNKNOWN"), ("conflicting_receipt", "JOB_ACTIVE_OR_UNKNOWN"),
    # RC.28: Modal Dict entries expire after 7 days without access, and old call records disappear.
    ("claim_expired_receipts_agree", None), ("call_not_found", "ATTEMPT_UNVERIFIED"),
    ("call_not_found_confirmed", None), ("call_not_found_evidence_changed", "ATTEMPT_UNVERIFIED"),
    # RC.28 final: older than the deployed timeout over every retry, call unknown to Modal, app idle: no dialog.
    ("stale_call_not_found", None),
    ("stuck_container", "JOB_ACTIVE_OR_UNKNOWN"), ("deploy_error", "DEPLOY_FAILED"), ("wrong_bundle", "WORKER_BUNDLE_MISMATCH"),
])
def test_update_reconciles_remote_and_preserves_or_replaces_connection(tmp_path, monkeypatch, scenario, failure):
    config_dir = tmp_path / "config"
    cfg = _approved_scope()
    profile = mo.save_profile_entry(config_dir, profile_id="company", workspace="company-ws",
                                    scope=cfg, expires_at="2099-01-01T00:00:00+00:00")
    mo.write_credentials_atomic(config_dir, profile.id, "ak-fixture", "PRIVATE-SECRET")
    scope_hash = mc.scope_sha(cfg)
    current_worker = worker_compatibility_sha256()
    bundle = worker_bundle_sha256()
    version = 7
    old_worker = LEGACY_WORKER_SHA256[1]
    idle_probe = 0
    polls = 0
    monkeypatch.setattr(mo, "UPDATE_CONTAINER_DRAIN_SECONDS", 0.2)
    monkeypatch.setattr(mo, "UPDATE_CONTAINER_POLL_SECONDS", 0.01)
    deploys, submissions, checked_bundles, secret_hosts = [], [], [], []
    key = "a" * 16 + "/a1"
    started = dict(key=key, state="RUNNING", input_sha256="b" * 64, call_id="fc-old", function_id="fu-old")
    entries = {f"submit:{key}": started["input_sha256"], f"run:{key}": started}
    remote_files = {f"/{key}/started.json": started}
    paused = scenario.startswith("paused_")
    if scenario == "claim_expired_receipts_agree":
        del entries[f"submit:{key}"]
    if scenario in ("volume_receipt", "partial", "conflicting_receipt", "claim_expired_receipts_agree"):
        remote_files[f"/{key}/receipt.json"] = dict(
            started, state="OUTPUT_READY", artifact_sha256="c" * 64,
            outcome="PARTIAL" if scenario == "partial" else "COMPLETED",
            call_id="fc-other" if scenario == "conflicting_receipt" else started["call_id"],
        )

    class Stub:
        async def AppList(self, req, *, timeout, retry):
            nonlocal idle_probe, polls
            polls += 1
            if scenario != "stuck_container" and polls > 2:
                idle_probe = 0  # The single-use probe container finishes shutting down.
            return api_pb2.AppListResponse(apps=[api_pb2.AppListResponse.AppListItem(
                app_id="ap-company", state=api_pb2.APP_STATE_DEPLOYED, n_running_tasks=idle_probe)])

        async def FunctionGet(self, req, *, retry, timeout):  # The deployed background function (timeout 8h05m).
            return api_pb2.FunctionGetResponse(function_id=f"fu-{req.object_tag}-{version}",
                                               function=api_pb2.FunctionData(timeout_secs=29100))

    def make_client(token, secret):
        assert (token, secret) == ("ak-fixture", "PRIVATE-SECRET")
        client = SimpleNamespace(_stub=Stub(), closed=False)
        client.close = lambda: setattr(client, "closed", True)
        return client

    class Handle:
        def __init__(self, name, client):
            self.name, self.client = name, client
            self.object_id = name if name.startswith("pc-") else f"fu-{name}-{version}"

        def hydrate(self):
            assert not self.client.closed

        def items(self):
            return entries.items()

        def listdir(self, path, recursive=False):  # Last write: 2 days ago for the stale case, else just now.
            age = 2 * 86400 if scenario == "stale_call_not_found" else 0
            return [SimpleNamespace(path=path.strip("/") + "/started.json", mtime=int(time.time() - age))]

        def read_file(self, path):
            if path not in remote_files:
                raise FileNotFoundError()
            yield json.dumps(remote_files[path]).encode()

        def get_current_stats(self):
            return SimpleNamespace(backlog=int(self.name == "run_background" and scenario == "queue"),
                                   num_running_inputs=0,
                                   num_total_runners=0)  # Provider runner count omits the terminating probe.

        def remote(self, scope, worker=None, expected_bundle=None):
            nonlocal idle_probe
            assert self.name == "check_connection_scope"
            idle_probe = 1  # AppList still counts the probe container after the response.
            if expected_bundle is not None:
                checked_bundles.append(expected_bundle)
                if scenario == "wrong_bundle":
                    return False
            pin = old_worker if version == 7 else current_worker
            return scope == scope_hash and worker in (None, pin) and expected_bundle in (None, bundle)

    def resource(name, *function, client, environment_name):
        assert environment_name == cfg.modal_environment
        return Handle(function[0] if function else name, client)

    class Secret:  # RC.29: Update AI moves the scope to the public HTTPS media policy (PO 2026-12-11).
        @staticmethod
        def from_name(name, *, environment_name, client):
            assert name == f"{cfg.modal_app}-scope" and not client.closed
            return Secret()

        def update(self, payload):
            nonlocal scope_hash
            scope = ProductionConfig(**json.loads(payload["C05_MODAL_ADMIN_JSON"]))
            secret_hosts.append(list(scope.media_hosts))
            scope_hash = mc.scope_sha(scope)

    sdk = SimpleNamespace(__name__="modal", exception=modal.exception, Secret=Secret,
                          Client=SimpleNamespace(from_credentials=make_client),
                          Function=SimpleNamespace(from_name=resource),
                          Volume=SimpleNamespace(from_name=resource), Dict=SimpleNamespace(from_name=resource))
    identity = lambda *args: ("ap-company", version)
    real_connect = mc.connect

    def connect(saved, credentials, **kwargs):
        kwargs.setdefault("expected_worker_sha256", mc.worker_compatibility_candidates())
        return real_connect(saved, credentials, sdk=sdk, workspace_lookup=lambda _: profile.workspace,
                            deployment_lookup=identity, **{k: v for k, v in kwargs.items() if k != "sdk"})

    def inspect(*args, **kwargs):
        return {"profile_id": profile.id, "infrastructure_ready": True,
                "deployment": {"app_id": "ap-company", "deployment_version": version}}

    def deploy(*args):
        nonlocal version
        deploys.append(True)
        if scenario == "deploy_error":
            raise mc.ConnectionError("DEPLOY_FAILED", stage="deploy_app")
        version = 8

    monkeypatch.setattr(mc, "connect", connect)
    monkeypatch.setattr(mo, "_check_sdk_runtime", lambda: sdk)
    monkeypatch.setattr(mo, "lookup_deployment", identity)
    monkeypatch.setattr(mo, "_role_and_identity", lambda *args: None)
    monkeypatch.setattr(mo, "inspect_workspace", inspect)
    monkeypatch.setattr(mo, "_deploy_packaged_app", deploy)
    monkeypatch.setattr(mo, "_call_status", lambda client, call: (
        "running" if scenario == "unknown_call" else "not_found" if "call_not_found" in scenario
        else "ended" if call == "fc-old" else "unknown"))
    engine = build_managed_modal_engine(tmp_path / "work", config_dir)
    engine._connection = (profile, connect(profile, engine.profiles.credentials(profile)),
                          engine._credential_digest(engine.profiles.credentials(profile)))
    engine._inspections[profile.id] = dict(inspect(), readiness_state="WORKER_VERSION_MISMATCH",
                                          worker_update_available=True)
    old_client = engine._connection[1].client
    if paused:
        # Section 16: the incident. A job paused with a verified PARTIAL result (here 0 rows) on the connected
        # deployment; the provider's own receipt agrees. Only an explicit abandon may stop it blocking the update.
        backend = ProductionBackend(engine.jobs_root / "c05_fixture", cfg, transport=engine._connection[1])
        job = backend.prepare_rows(products())
        backend._save(dict(job, state="PARTIAL", attempt=1))
        paused_key = f"{job['job_id']}/a1"
        remote_input = job["input_sha256"] if scenario != "paused_abandoned_but_resumed_remotely" else "e" * 64
        started = dict(key=paused_key, state="OUTPUT_READY", input_sha256=remote_input, call_id="fc-old",
                       function_id="fu-old", artifact_sha256="c" * 64, outcome="PARTIAL")
        entries.clear()
        entries.update({f"submit:{paused_key}": remote_input, f"run:{paused_key}": started})
        engine._scan_persisted_jobs()
        if scenario != "paused_not_abandoned":
            engine.abandon(job["job_id"], confirm_job_id=job["job_id"])
    if scenario == "local_stale":
        backend = ProductionBackend(engine.jobs_root / "c05_fixture", cfg, transport=engine._connection[1])
        job = backend.prepare_rows(products())
        backend._save(dict(job, state="RUNNING", attempt=1, modal_call_id="fc-old"))
    app = LocalUIApp(tmp_path / "work", classification_engine=engine)

    def submit(self, job, data, checkpoint):
        submissions.append(job["bundle_sha256"])
        return {"modal_call_id": "fc-new", "modal_function_id": self.binding["background_function_id"]}

    monkeypatch.setattr(mc.ModalTransport, "submit_attempt", submit)
    monkeypatch.setattr(mc.ModalTransport, "poll_attempt",
                        lambda self, job: {"state": "FAILED" if job.get("modal_call_id") == "fc-old" else "QUEUED"})
    with create_server(app, port=0) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        url = f"http://127.0.0.1:{server.server_port}"
        try:
            assert _get_json(url + "/api/config")[1]["engine_available"] is False
            status, setup = _post_json(url + "/api/modal/onboarding/setup/start", {
                "profile_id": profile.id, "action": "update_ai", "confirm_workspace": profile.workspace,
                "app": cfg.modal_app, "environment": cfg.modal_environment, "upload_job_id": None,
                "hosts": [], "acknowledge_cost_and_permissions": True,
            }, headers={"Origin": url})
            if scenario == "paused_not_abandoned":  # Refused before any setup starts, with an actionable detail.
                assert status == 400 and setup["error"] == "RESUMABLE_JOB_SCOPE_LOCKED", setup
                assert "Bỏ phiên" in setup["error_detail"] and not deploys and not submissions
                return
            assert status == 200, setup

            def wait(setup):
                end = time.monotonic() + 5
                while setup["state"] not in ("COMPLETED", "FAILED") and time.monotonic() < end:
                    _, setup = _get_json(url + "/api/modal/onboarding/setup/status/" + setup["setup_id"])
                    time.sleep(0.02)
                return setup

            setup = wait(setup)
            audit = config_dir / "audit" / "update_guard.jsonl"
            if scenario.startswith("call_not_found"):
                # Undetermined: blocked before any deploy, named, typed and confirmable with the evidence shown.
                assert setup["state"] == "FAILED" and setup["error"] == "ATTEMPT_UNVERIFIED", setup
                assert setup["error_stage"] == "update_guard" and setup["error_type"] == "attempt_unverified"
                [item] = setup["error_attempts"]
                assert (item["key"], item["verdict"], item["reason"]) == (key, "unverified", "call_not_found")
                assert item["local_session"] is None and key.split("/")[0] in setup["error_detail"]
                assert not deploys and not audit.exists()
                if scenario != "call_not_found":
                    if scenario == "call_not_found_evidence_changed":  # The ledger moved after the operator looked.
                        entries[f"run:{key}"] = dict(started, function_id="fu-newer")
                    _, connection = _get_json(url + "/api/modal/connection")
                    status, setup = _post_json(url + "/api/modal/onboarding/setup/start", {
                        "profile_id": profile.id, "action": "update_ai", "confirm_workspace": profile.workspace,
                        "app": cfg.modal_app, "environment": cfg.modal_environment, "upload_job_id": None,
                        "hosts": [], "acknowledge_cost_and_permissions": True,
                        "confirm_attempts": [{"key": key, "evidence_sha256": item["evidence_sha256"]}],
                    }, headers={"Origin": url})
                    assert status == 200, setup
                    setup = wait(setup)
            _, connection = _get_json(url + "/api/modal/connection")
            assert "PRIVATE-SECRET" not in json.dumps([setup, connection])
            if scenario == "paused_abandoned":
                assert backend.status()["state"] == "PARTIAL" and backend.abandonment() is not None
                assert (backend.root / "job.json").is_file()  # History kept; nothing was deleted.
            if scenario in ("claim_expired_receipts_agree", "call_not_found_confirmed", "stale_call_not_found"):
                [record] = [json.loads(line) for line in audit.read_text(encoding="utf-8").splitlines()]
                assert record["key"] == key and record["deployment_version"] == 7
                assert record["source"] == ("operator_confirmed" if scenario == "call_not_found_confirmed"
                                            else "reconciled")
                if scenario == "stale_call_not_found":
                    assert record["reason"] == "stale_call_not_found"
                    assert record["evidence"]["stale_check"]["lifetime_seconds"] == 4 * 29100 + 3 * 30
                assert "PRIVATE-SECRET" not in audit.read_text(encoding="utf-8")
                assert entries[f"run:{key}"] == started  # Nothing on Modal was rewritten or deleted.
            elif scenario != "call_not_found_evidence_changed":
                assert not audit.exists()
            if failure:
                assert setup["state"] == "FAILED" and setup["error"] == failure
                assert connection["state"] == ("INVALID" if scenario == "wrong_bundle" else "CONNECTED")
                assert not old_client.closed
                assert not connection["can_start"] and not submissions
                assert len(deploys) == int(scenario in ("deploy_error", "wrong_bundle"))
                assert not secret_hosts  # A failed update never touches the scope.
            else:
                assert setup["state"] == "COMPLETED" and old_client.closed and len(deploys) == 1
                assert connection["binding"]["deployment_version"] == 8 and connection["can_start"]
                assert checked_bundles == [bundle]
                # An externally approved scope (IT ticket) keeps its host list: only a Desktop-managed one moves to
                # the public HTTPS policy (tests/ui/test_rc29_public_https.py).
                assert not secret_hosts and engine.profiles.profiles()[profile.id].config.media_hosts == (HOST,)
                if scenario == "local_stale":
                    assert backend.status()["state"] == "FAILED"
                assert _get_json(url + "/api/config")[1]["production_authorized"] is True
                raw = f"provider;title;product_type;size;thumbnail;designs\nP;T;T;S;;https://{HOST}/a.png\n"
                code, upload = _post_json(url + "/api/validate", {
                    "filename": "fixture.csv", "content_b64": base64.b64encode(raw.encode()).decode(),
                })
                assert code == 200
                code, _ = _post_json(url + "/api/engine/start", {"upload_job_id": upload["job_id"]})
                assert code == 200 and submissions == [bundle]
        finally:
            server.shutdown()
            thread.join(timeout=5)
