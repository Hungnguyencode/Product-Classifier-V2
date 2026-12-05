"""Section 16: a paused job must neither strand its operator nor block the AI update forever.

Incident (desktop, worker "v15", rows 4380-4400): the job was started before Update AI, paused with an empty
checkpoint ({"initialized": False}, 0 verified rows), Resume answered with a generic technical error, and Update AI
refused to run because an interrupted job existed.
"""

import json
from types import SimpleNamespace

import pytest

from product_classifier import modal_onboarding as mo
from product_classifier import user_messages
from product_classifier.modal_connection import ConnectionError
from product_classifier.production import (
    ABANDON_FILE, LEGACY_WORKER_SHA256, WORKERS_WITHOUT_EMPTY_CHECKPOINT_RESUME,
)
from product_classifier.remote import RemoteError
from product_classifier.ui_backend import humanize_error_vi
from tests.parity.test_modal_background import background  # noqa: F401  (pytest fixture)

V6, V15 = LEGACY_WORKER_SHA256[0], LEGACY_WORKER_SHA256[-1]


def paused_before_model_load(b):
    """The exact incident state: a SAFE_PAUSE before the first model setup, verified 0 rows."""
    job = b.backend.prepare_rows(b.rows)
    submitted = b.backend.submit()
    with b.backend._writer():
        b.backend.pause()
    b.execute(b.sdk.calls[submitted["modal_call_id"]])
    b.backend.poll()
    paused = b.backend.fetch_results()
    assert paused["state"] == "PARTIAL" and paused["result"]["processed"] == 0
    assert paused["result"]["runtime"] == {"initialized": False}
    return job


def legacy(b, fingerprint):
    """The Desktop connection after Update AI was *not* run: a pinned older worker, bundle still matching."""
    b.transport.legacy_worker = True
    b.transport.worker_sha256 = fingerprint
    b.transport.worker_bundle_sha256 = b.backend.status()["bundle_sha256"]


def test_only_the_v6_worker_is_known_to_reject_an_empty_checkpoint_resume():
    assert WORKERS_WITHOUT_EMPTY_CHECKPOINT_RESUME == {V6}
    assert V15 not in WORKERS_WITHOUT_EMPTY_CHECKPOINT_RESUME


def test_incident_resume_on_the_pinned_v15_worker_is_accepted(background):  # noqa: F811
    b = background
    paused_before_model_load(b)
    legacy(b, V15)
    second = b.backend.resume()  # Used to raise "Worker hiện tại chưa tiếp tục được ... chạy lại phiên mới".
    b.execute(b.sdk.calls[second["modal_call_id"]])
    b.backend.poll()
    assert b.backend.fetch_results()["state"] == "COMPLETED"
    assert len(b.backend.results()) == 6


@pytest.mark.parametrize("fingerprint", [V6, None])
def test_the_v6_and_an_unidentified_legacy_worker_are_still_refused_with_an_actionable_message(background, fingerprint):  # noqa: F811
    b = background
    paused_before_model_load(b)
    legacy(b, fingerprint)
    with pytest.raises(RemoteError) as caught:
        b.backend.resume()
    assert str(caught.value) == user_messages.EMPTY_CHECKPOINT_OLD_WORKER
    assert "Bỏ phiên" in str(caught.value) and "Cập nhật AI" in str(caught.value)
    assert len(b.sdk.calls) == 1  # Nothing was submitted.
    assert humanize_error_vi(str(caught.value)) == str(caught.value)  # Reaches the screen, not "lỗi kỹ thuật".


def test_client_authored_messages_pass_through_but_unknown_errors_stay_generic():
    for text in (user_messages.JOB_ABANDONED, user_messages.WORKER_BUNDLE_MISMATCH,
                 user_messages.ABANDON_NOT_ALLOWED, user_messages.WORKER_UPDATE_REQUIRED):
        assert humanize_error_vi(text) == text
    leaked = "Traceback ... https://example.invalid/secret?sig=abc"
    assert humanize_error_vi(leaked) == humanize_error_vi("some unrecognised internal failure")
    assert "sig=abc" not in humanize_error_vi(leaked)


def test_abandon_requires_exact_confirmation_and_keeps_every_result_byte(background):  # noqa: F811
    b = background
    job = paused_before_model_load(b)
    root = b.backend.root
    before = {p.name: p.read_bytes() for p in root.iterdir() if p.is_file()}
    for wrong in ("", "wrong", job["job_id"].upper(), None):
        with pytest.raises(ValueError, match="mã phiên"):
            b.backend.abandon(wrong)
    assert not (root / ABANDON_FILE).exists()
    record = b.backend.abandon(job["job_id"])
    assert record["attempt"] == 1 and record["confirmed"] == "job_id" and record["processed"] == 0
    assert b.backend.abandon(job["job_id"]) == record  # Idempotent.
    after = {p.name: p.read_bytes() for p in root.iterdir() if p.is_file() and p.name != ABANDON_FILE}
    assert after == before  # job.json, input, bundle and the verified archive are untouched.
    assert len(b.backend.results()) == 0 and b.backend.status()["state"] == "PARTIAL"


def test_an_abandoned_job_cannot_be_resumed_but_can_be_reopened(background):  # noqa: F811
    b = background
    job = paused_before_model_load(b)
    b.backend.abandon(job["job_id"])
    with pytest.raises(RemoteError) as caught:
        b.backend.resume()
    assert str(caught.value) == user_messages.JOB_ABANDONED and len(b.sdk.calls) == 1
    with pytest.raises(ValueError):
        b.backend.reopen("nope")
    b.backend.reopen(job["job_id"])
    assert b.backend.abandonment() is None
    assert list(b.backend.root.glob(f"{ABANDON_FILE}.reopened-*"))  # The decision is kept as history.
    second = b.backend.resume()
    b.execute(b.sdk.calls[second["modal_call_id"]])
    b.backend.poll()
    assert b.backend.fetch_results()["state"] == "COMPLETED"


def test_only_a_stopped_job_with_verified_results_can_be_abandoned(background):  # noqa: F811
    b = background
    job = b.backend.prepare_rows(b.rows)
    with pytest.raises(RemoteError, match="Chỉ bỏ được phiên"):
        b.backend.abandon(job["job_id"])  # PREPARED
    b.backend.submit()
    with pytest.raises(RemoteError, match="Chỉ bỏ được phiên"):
        b.backend.abandon(job["job_id"])  # A call is in flight.


def test_a_stale_abandon_record_is_ignored_once_the_job_moves_on(background):  # noqa: F811
    b = background
    job = paused_before_model_load(b)
    b.backend.abandon(job["job_id"])
    path = b.backend.root / ABANDON_FILE
    record = json.loads(path.read_text())
    for field, value in (("attempt", 2), ("input_sha256", "0" * 64), ("job_id", "f" * 16), ("version", 2)):
        path.write_text(json.dumps(dict(record, **{field: value})))
        assert b.backend.abandonment() is None
    path.write_text("{not json")
    assert b.backend.abandonment() is None


# --- Update AI no longer deadlocks -------------------------------------------------------------------------

JOB, INPUT = "a" * 16, "b" * 64


class Ledger(dict):
    pass


def _guard(monkeypatch, *, abandoned, outcome="PARTIAL", attempts=1, claim_for_latest=INPUT, running=0):
    """Run the real remote guard against a ledger holding finished attempts of one job (idle provider)."""
    from modal_proto import api_pb2

    class Stub:
        async def AppList(self, req, *, timeout, retry):
            return api_pb2.AppListResponse(apps=[api_pb2.AppListResponse.AppListItem(
                app_id="ap-x", state=api_pb2.APP_STATE_DEPLOYED, n_running_tasks=running)])

    entries = {}
    for n in range(1, attempts + 1):
        key = f"{JOB}/a{n}"
        claim = claim_for_latest if n == attempts else INPUT
        entries[f"submit:{key}"] = claim
        entries[f"run:{key}"] = dict(key=key, state="OUTPUT_READY", input_sha256=claim, call_id=f"fc-{n}",
                                     function_id="fu", artifact_sha256="c" * 64,
                                     outcome=outcome if n == attempts else "PARTIAL")
    monkeypatch.setattr(mo, "UPDATE_CONTAINER_DRAIN_SECONDS", 0.05)
    monkeypatch.setattr(mo, "UPDATE_CONTAINER_POLL_SECONDS", 0.01)
    client = SimpleNamespace(_stub=Stub())
    mo._assert_update_idle(client, Ledger(entries), "ap-x", "main", jobs=None, functions=(), abandoned=abandoned)


def test_update_guard_still_blocks_a_paused_job_that_was_not_abandoned(monkeypatch):
    with pytest.raises(ConnectionError) as caught:
        _guard(monkeypatch, abandoned={})
    assert caught.value.code == "JOB_ACTIVE_OR_UNKNOWN" and "Bỏ phiên" in caught.value.detail  # Actionable.


def test_update_guard_lets_an_abandoned_paused_job_through_only_for_that_exact_attempt_and_input(monkeypatch):
    _guard(monkeypatch, abandoned={JOB: (1, INPUT)})  # Explicit, matching: the deadlock is gone.
    for wrong in ({JOB: (2, INPUT)}, {JOB: (1, "c" * 64)}, {"f" * 16: (1, INPUT)}):
        with pytest.raises(ConnectionError) as caught:
            _guard(monkeypatch, abandoned=wrong)
        assert caught.value.code == "JOB_ACTIVE_OR_UNKNOWN"


def test_abandoning_attempt_one_does_not_cover_a_newer_resumed_attempt(monkeypatch):
    with pytest.raises(ConnectionError):  # The job was resumed after being abandoned elsewhere: a2 is PARTIAL too.
        _guard(monkeypatch, abandoned={JOB: (1, INPUT)}, attempts=2)
    _guard(monkeypatch, abandoned={JOB: (2, INPUT)}, attempts=2)


def test_an_abandonment_never_relaxes_the_active_work_rules(monkeypatch):
    with pytest.raises(ConnectionError) as caught:  # A container is still running: blocks, abandoned or not.
        _guard(monkeypatch, abandoned={JOB: (1, INPUT)}, running=1)
    assert caught.value.code == "JOB_ACTIVE_OR_UNKNOWN"
    with pytest.raises(ConnectionError):  # The claim does not match the recorded input.
        _guard(monkeypatch, abandoned={JOB: (1, INPUT)}, claim_for_latest="d" * 64)


# --- The operator's path through the local HTTP API -------------------------------------------------------

def test_http_abandon_reopen_resume_refusal_and_restart_coordinator_skips_abandoned(tmp_path):
    import threading

    from product_classifier.local_ui import LocalUIApp, create_server
    from product_classifier.production import ProductionBackend
    from product_classifier.ui_backend import build_managed_modal_engine
    from tests.parity.test_production_backend import products
    from tests.ui.test_local_ui import _get_json, _post_json
    from tests.ui.test_modal_onboarding import _approved_scope

    config_dir = tmp_path / "config"
    scope = _approved_scope(app="pc-co", env="main")
    mo.save_profile_entry(config_dir, profile_id="company-a", workspace="company-a", scope=scope,
                          expires_at="2099-01-01T00:00:00+00:00")
    mo.write_credentials_atomic(config_dir, "company-a", "ak-a", "VALID-SECRET")
    engine = build_managed_modal_engine(tmp_path / "work", config_dir)
    backend = ProductionBackend(engine.jobs_root / "c05_stuck", scope)
    job = backend.prepare_rows(products())
    backend._save(dict(job, state="PARTIAL", attempt=1, modal_background=1))
    jid = job["job_id"]
    app = LocalUIApp(tmp_path / "work", classification_engine=engine)
    with create_server(app, port=0) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        url = f"http://127.0.0.1:{server.server_port}"
        headers = {"Origin": url}
        try:
            listed = {j["job_id"]: j for j in _get_json(url + "/api/engine/jobs")[1]["jobs"]}
            assert listed[jid]["state"] == "INTERRUPTED" and listed[jid]["abandoned"] is False
            # Unconfirmed / wrongly confirmed requests change nothing.
            for body in ({}, {"confirm_job_id": "wrong"}, {"confirm_job_id": jid, "extra": 1}):
                code, data = _post_json(url + f"/api/engine/abandon/{jid}", body, headers=headers)
                assert code == 400 and not (backend.root / ABANDON_FILE).exists(), data
            assert _post_json(url + "/api/engine/abandon/" + "f" * 16, {"confirm_job_id": "f" * 16},
                              headers=headers)[0] == 404
            code, data = _post_json(url + f"/api/engine/abandon/{jid}", {"confirm_job_id": jid}, headers=headers)
            assert code == 200 and data["abandoned"] is True and data["state"] == "INTERRUPTED"
            # Resume is refused with the actionable message, and nothing was started.
            code, data = _post_json(url + f"/api/engine/resume/{jid}", {}, headers=headers)
            assert code >= 400 and user_messages.JOB_ABANDONED in json.dumps(data, ensure_ascii=False)
            # The restart coordinator never picks an abandoned job up again, even with auto_resume on.
            managed = app.get_engine_job(jid)
            managed.auto_resume, managed.pause_requested = True, False
            monitored = []
            app.monitor_engine_job = lambda job_id, **kw: monitored.append(job_id)
            assert app._is_managed_modal()  # Otherwise the assertion below would hold vacuously.
            app.recover_modal_coordination()
            assert monitored == []  # Abandoned: never re-attached or auto-resumed.
            code, data = _post_json(url + f"/api/engine/reopen/{jid}", {"confirm_job_id": jid}, headers=headers)
            assert code == 200 and data["abandoned"] is False
            app.recover_modal_coordination()
            assert monitored == [] and managed.pause_requested  # Reopened = paused: it waits for an explicit Resume.
            managed.pause_requested = False  # Control: without the abandonment the normal rules apply again.
            app.recover_modal_coordination()
            assert monitored == [jid]
            assert _post_json(url + f"/api/engine/reopen/{jid}", {"confirm_job_id": jid},
                              headers=headers)[0] == 409  # Not abandoned any more.
        finally:
            server.shutdown()
            thread.join(timeout=5)
