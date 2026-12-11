"""RC.28 update guard: reconcile attempts whose ledger entries expired, name the blocking session, never write.

The incident (2026-12-11): Cập nhật AI stopped with "Attempt 8a4f…/a91 has no verified terminal receipt" although
that attempt finished on 2026-12-02. Modal Dict entries expire after 7 days without access; its ``submit:`` claim
was gone while the worker's own ledger and Volume receipts were still there. A second attempt was RUNNING in the
ledger with a function call Modal no longer knows (NotFoundError). These tests pin every verdict."""

import json
from collections.abc import Mapping
from types import SimpleNamespace

import modal
import pytest

from product_classifier import modal_onboarding as mo
from product_classifier.modal_connection import ConnectionError

DONE = "8a4fa1194cce4c10/a91"
LOST = "cd56d29f5e9f48b1/a1"
INPUT, ART = "b" * 64, "c" * 64


class ReadOnlyLedger(Mapping):
    """A Dict that cannot be written: the guard must only read."""

    def __init__(self, entries):
        self._entries = dict(entries)

    def __getitem__(self, key):
        return self._entries[key]

    def __iter__(self):
        return iter(self._entries)

    def __len__(self):
        return len(self._entries)


class ReadOnlyVolume:
    def __init__(self, files=None, fail=False):
        self.files, self.fail, self.reads = dict(files or {}), fail, []

    def read_file(self, path):
        self.reads.append(path)
        if self.fail:
            raise OSError("volume unavailable")
        if path not in self.files:
            raise FileNotFoundError(path)
        yield json.dumps(self.files[path]).encode()


def receipt(key, state="OUTPUT_READY", *, call="fc-1", function="fu-1", outcome="COMPLETED", input_sha=INPUT):
    out = dict(key=key, state=state, input_sha256=input_sha, call_id=call, function_id=function)
    if state == "OUTPUT_READY":
        out.update(artifact_sha256=ART, outcome=outcome)
    return out


def guard(monkeypatch, entries, *, files=None, calls=None, running=0, backlog=0, confirmed=None, abandoned=None,
          volume=None):
    from modal_proto import api_pb2

    class Stub:
        async def AppList(self, req, *, timeout, retry):
            return api_pb2.AppListResponse(apps=[api_pb2.AppListResponse.AppListItem(
                app_id="ap-x", state=api_pb2.APP_STATE_DEPLOYED, n_running_tasks=running)])

    asked = []

    def status(client, call):
        asked.append(call)
        return (calls or {}).get(call, "unknown")

    monkeypatch.setattr(mo, "_call_status", status)
    monkeypatch.setattr(mo, "UPDATE_CONTAINER_DRAIN_SECONDS", 0.05)
    monkeypatch.setattr(mo, "UPDATE_CONTAINER_POLL_SECONDS", 0.01)
    stats = SimpleNamespace(get_current_stats=lambda: SimpleNamespace(backlog=backlog, num_running_inputs=0))
    volume = volume or ReadOnlyVolume(files)
    records = mo._assert_update_idle(SimpleNamespace(_stub=Stub()), ReadOnlyLedger(entries), "ap-x", "main",
                                     jobs=volume, functions=[stats], abandoned=abandoned, confirmed=confirmed)
    return records, asked


def incident_entries():
    """The production shape seen read-only on 2026-12-11 (ids kept, contents synthetic)."""
    return {f"run:{DONE}": receipt(DONE, call="fc-done"),  # submit:… expired; worker receipts remain.
            f"run:{LOST}": receipt(LOST, "RUNNING", call="fc-lost"), f"submit:{LOST}": INPUT}


def incident_files():
    return {f"/{DONE}/receipt.json": receipt(DONE, call="fc-done"),
            f"/{DONE}/started.json": receipt(DONE, "RUNNING", call="fc-done"),
            f"/{LOST}/started.json": receipt(LOST, "RUNNING", call="fc-lost")}


def test_verified_attempts_pass_without_any_record(monkeypatch):
    records, asked = guard(monkeypatch, {f"run:{DONE}": receipt(DONE), f"submit:{DONE}": INPUT})
    assert records == [] and asked == []


def test_expired_claim_with_agreeing_worker_receipts_is_reconciled(monkeypatch):
    records, asked = guard(monkeypatch, {f"run:{DONE}": receipt(DONE, call="fc-done")}, files=incident_files())
    [record] = records
    assert (record["key"], record["source"], record["reason"]) == (DONE, "reconciled",
                                                                   "claim_expired_worker_receipts_agree")
    assert record["evidence"]["claim"] is None and record["evidence"]["volume_receipt"]["call_id"] == "fc-done"
    assert asked == []  # Two worker records agree; no provider call needed.


@pytest.mark.parametrize(("status", "outcome"), [("ended", "reconciled"), ("running", "JOB_ACTIVE_OR_UNKNOWN"),
                                                 ("not_found", "ATTEMPT_UNVERIFIED")])
def test_expired_claim_with_a_single_ledger_receipt_asks_the_provider(monkeypatch, status, outcome):
    entries = {f"run:{DONE}": receipt(DONE, call="fc-done")}
    if outcome == "reconciled":
        [record], _ = guard(monkeypatch, entries, calls={"fc-done": status})
        assert record["source"] == "reconciled" and record["reason"] == "claim_expired_provider_call_ended"
        return
    with pytest.raises(ConnectionError) as caught:
        guard(monkeypatch, entries, calls={"fc-done": status})
    assert caught.value.code == outcome and caught.value.attempts[0]["key"] == DONE


def test_a_call_the_provider_reports_running_blocks_and_cannot_be_confirmed(monkeypatch):
    entries = {f"run:{LOST}": receipt(LOST, "RUNNING", call="fc-lost"), f"submit:{LOST}": INPUT}
    with pytest.raises(ConnectionError) as caught:
        guard(monkeypatch, entries, calls={"fc-lost": "running"})
    error = caught.value
    assert (error.code, error.stage, error.error_type) == ("JOB_ACTIVE_OR_UNKNOWN", "update_guard", "attempt_running")
    assert LOST in error.detail and error.attempts[0]["verdict"] == "running"
    with pytest.raises(ConnectionError, match="JOB_ACTIVE_OR_UNKNOWN"):
        guard(monkeypatch, entries, calls={"fc-lost": "running"},
              confirmed={LOST: error.attempts[0]["evidence_sha256"]})


def test_the_incident_blocks_only_on_the_lost_call_then_passes_with_an_exact_confirmation(monkeypatch):
    with pytest.raises(ConnectionError) as caught:
        guard(monkeypatch, incident_entries(), files=incident_files(), calls={"fc-lost": "not_found"})
    error = caught.value
    assert (error.code, error.error_type) == ("ATTEMPT_UNVERIFIED", "attempt_unverified")
    [item] = error.attempts  # a91 is reconciled automatically; only the lost call needs a human.
    assert (item["key"], item["verdict"], item["reason"]) == (LOST, "unverified", "call_not_found")
    assert "cd56d29f5e9f48b1/a1" in error.detail
    digest = item["evidence_sha256"]
    for wrong in ({LOST: "0" * 64}, {DONE: digest}, {}):
        with pytest.raises(ConnectionError, match="ATTEMPT_UNVERIFIED"):
            guard(monkeypatch, incident_entries(), files=incident_files(), calls={"fc-lost": "not_found"},
                  confirmed=wrong)
    records, _ = guard(monkeypatch, incident_entries(), files=incident_files(), calls={"fc-lost": "not_found"},
                       confirmed={LOST: digest})
    assert sorted((r["key"], r["source"]) for r in records) == [(DONE, "reconciled"), (LOST, "operator_confirmed")]


def test_a_confirmation_lapses_when_the_provider_evidence_changes(monkeypatch):
    with pytest.raises(ConnectionError) as caught:
        guard(monkeypatch, incident_entries(), files=incident_files(), calls={"fc-lost": "not_found"})
    digest = caught.value.attempts[0]["evidence_sha256"]
    moved = incident_entries()
    moved[f"run:{LOST}"] = receipt(LOST, "RUNNING", call="fc-lost", function="fu-2")
    with pytest.raises(ConnectionError, match="ATTEMPT_UNVERIFIED"):
        guard(monkeypatch, moved, files=incident_files(), calls={"fc-lost": "not_found"}, confirmed={LOST: digest})


@pytest.mark.parametrize("case", ["claim_differs", "volume_disagrees", "other_key", "volume_not_terminal"])
def test_conflicting_records_block_and_cannot_be_confirmed(monkeypatch, case):
    entries = {f"run:{DONE}": receipt(DONE, call="fc-done"), f"submit:{DONE}": INPUT}
    files = {}
    if case == "claim_differs":
        entries[f"submit:{DONE}"] = "d" * 64
    elif case == "volume_disagrees":
        del entries[f"submit:{DONE}"]
        files = {f"/{DONE}/receipt.json": receipt(DONE, call="fc-other")}
    elif case == "other_key":
        entries[f"run:{DONE}"] = receipt(LOST, call="fc-done")
    else:
        entries[f"run:{DONE}"] = receipt(DONE, "RUNNING", call="fc-done")
        files = {f"/{DONE}/receipt.json": receipt(DONE, "RUNNING", call="fc-done")}
    with pytest.raises(ConnectionError) as caught:
        guard(monkeypatch, entries, files=files, calls={"fc-done": "ended"})
    error = caught.value
    assert (error.code, error.error_type) == ("JOB_ACTIVE_OR_UNKNOWN", "attempt_conflict")
    with pytest.raises(ConnectionError, match="JOB_ACTIVE_OR_UNKNOWN"):
        guard(monkeypatch, entries, files=files, calls={"fc-done": "ended"},
              confirmed={DONE: error.attempts[0]["evidence_sha256"]})


def test_provider_activity_blocks_before_any_attempt_and_is_never_confirmable(monkeypatch):
    for kwargs, error_type in (({"backlog": 1}, "queue_active"), ({"running": 1}, "container_active")):
        with pytest.raises(ConnectionError) as caught:
            guard(monkeypatch, {f"run:{DONE}": receipt(DONE), f"submit:{DONE}": INPUT},
                  confirmed={DONE: "0" * 64}, **kwargs)
        assert (caught.value.code, caught.value.error_type) == ("JOB_ACTIVE_OR_UNKNOWN", error_type)


def test_unreadable_volume_and_malformed_keys_block(monkeypatch):
    with pytest.raises(ConnectionError) as caught:
        guard(monkeypatch, {f"run:{DONE}": receipt(DONE)}, volume=ReadOnlyVolume(fail=True))
    assert (caught.value.code, caught.value.error_type) == ("UPDATE_ACTIVITY_UNKNOWN", "volume_unreadable")
    with pytest.raises(ConnectionError) as caught:
        guard(monkeypatch, {"submit:not-an-attempt": INPUT})
    assert (caught.value.code, caught.value.error_type) == ("JOB_ACTIVE_OR_UNKNOWN", "attempt_conflict")


def test_a_reconciled_partial_still_needs_the_exact_abandonment(monkeypatch):
    entries = {f"run:{DONE}": receipt(DONE, call="fc-done", outcome="PARTIAL")}
    files = {f"/{DONE}/receipt.json": receipt(DONE, call="fc-done", outcome="PARTIAL")}
    with pytest.raises(ConnectionError) as caught:
        guard(monkeypatch, entries, files=files)
    assert caught.value.error_type == "attempt_paused" and caught.value.attempts[0]["verdict"] == "paused"
    job, attempt = DONE.split("/a")
    records, _ = guard(monkeypatch, entries, files=files, abandoned={job: (int(attempt), INPUT)})
    assert records[0]["source"] == "reconciled"


def test_claim_without_any_worker_record_is_undetermined(monkeypatch):
    with pytest.raises(ConnectionError) as caught:
        guard(monkeypatch, {f"submit:{LOST}": INPUT})
    assert caught.value.code == "ATTEMPT_UNVERIFIED" and caught.value.attempts[0]["reason"] == "no_worker_record"


@pytest.mark.parametrize(("raised", "expected"), [
    (None, "ended"), (modal.exception.FunctionTimeoutError("x"), "ended"), (modal.exception.RemoteError("x"), "ended"),
    (TimeoutError(), "running"), (modal.exception.TimeoutError("x"), "running"),
    (modal.exception.NotFoundError("No Function Call with ID found"), "not_found"),
    (modal.exception.InputCancellation("x"), "unknown"), (ValueError("x"), "unknown"),
])
def test_call_status_maps_every_provider_answer(monkeypatch, raised, expected):
    class Call:
        def get(self, timeout):
            assert timeout == 0
            if raised is not None:
                raise raised

    monkeypatch.setattr(modal.FunctionCall, "from_id", lambda call_id, client=None: Call())
    assert mo._call_status(object(), "fc-1") == expected
    assert mo._call_ended(object(), "fc-1") is (expected == "ended")
    assert mo._call_status(object(), None) == "unknown"


def test_update_never_deploys_when_the_guard_blocks_or_the_audit_cannot_be_written(monkeypatch):
    """Order: guard -> audit callback -> deploy. A refusal at either step leaves Modal untouched."""
    order = []
    monkeypatch.setattr(mo, "_require_workspace_setup_approval", lambda profile: None)
    monkeypatch.setattr(mo, "_check_sdk_runtime", lambda: sdk)
    monkeypatch.setattr(mo, "_role_and_identity", lambda *a: None)
    monkeypatch.setattr(mo, "lookup_deployment", lambda *a: ("ap-x", 21))
    monkeypatch.setattr(mo, "verify_scope_and_worker", lambda *a, **k: (_ for _ in ()).throw(
        ConnectionError("WORKER_VERSION_MISMATCH")))
    monkeypatch.setattr(mo, "_deploy_packaged_app", lambda *a: order.append("deploy"))
    handle = SimpleNamespace(hydrate=lambda: None, object_id="x")
    sdk = SimpleNamespace(Client=SimpleNamespace(from_credentials=lambda *a: SimpleNamespace(close=lambda: None)),
                          Dict=SimpleNamespace(from_name=lambda *a, **k: handle),
                          Volume=SimpleNamespace(from_name=lambda *a, **k: handle),
                          Function=SimpleNamespace(from_name=lambda *a, **k: handle),
                          exception=modal.exception)
    profile = SimpleNamespace(workspace="ws", config=SimpleNamespace(modal_app="pc", modal_environment="main"))
    monkeypatch.setattr(mo, "scope_sha", lambda cfg: "s")
    blocked = ConnectionError("ATTEMPT_UNVERIFIED", stage="update_guard", attempts=[{"key": LOST}])
    monkeypatch.setattr(mo, "_assert_update_idle", lambda *a, **k: (order.append("guard"), (_ for _ in ()).throw(blocked)))
    with pytest.raises(ConnectionError, match="ATTEMPT_UNVERIFIED"):
        mo.update_existing_worker(profile, ("a", "b"), expected_deployment=("ap-x", 21))
    assert order == ["guard"]
    order.clear()

    def audit(records):
        order.append("audit")
        raise OSError("disk full")

    monkeypatch.setattr(mo, "_assert_update_idle", lambda *a, **k: (order.append("guard"), [{"key": DONE}])[1])
    with pytest.raises(OSError):
        mo.update_existing_worker(profile, ("a", "b"), expected_deployment=("ap-x", 21), on_guard_records=audit)
    assert order == ["guard", "audit"]


def test_blocking_attempts_are_named_with_their_local_session(tmp_path):
    from product_classifier.ui_backend import C05ProductionEngineAdapter

    job_id = DONE.split("/")[0]
    folder = tmp_path / "c05_db0e54cf93a4"
    backend = SimpleNamespace(status=lambda: {"created_at": "2026-12-02T17:51:00+00:00", "row_count": 4409,
                                              "state": "COMPLETED", "attempt": 186})
    engine = SimpleNamespace(_backends={job_id: backend}, _job_dirs={job_id: folder},
                             _scan_persisted_jobs=lambda: False)
    engine._local_session = lambda jid: C05ProductionEngineAdapter._local_session(engine, jid)
    error = ConnectionError("ATTEMPT_UNVERIFIED", stage="update_guard", attempts=[
        {"key": DONE, "job_id": job_id, "attempt": 91, "verdict": "unverified", "reason": "call_not_found"},
        {"key": LOST, "job_id": LOST.split("/")[0], "attempt": 1, "verdict": "running", "reason": None}])
    C05ProductionEngineAdapter._name_blocking_sessions(engine, error)
    assert error.attempts[0]["local_session"] == {"folder": "c05_db0e54cf93a4", "created_at": "2026-12-02T17:51:00+00:00",
                                                  "row_count": 4409, "state": "COMPLETED", "attempt": 186}
    assert error.attempts[1]["local_session"] is None
    assert "c05_db0e54cf93a4" in error.detail and "4409 dòng" in error.detail and "a91" in error.detail
    assert "không có phiên cục bộ" in error.detail and "đang chạy trên Modal" in error.detail
