"""RC.28 (PO 2026-12-11): Cập nhật AI reconciles an ``unverified`` attempt without asking only when, at once,
(1) its last Volume write is older than the deployed background timeout over every provider retry plus a margin,
(2) it ended on this machine or Modal no longer knows its call, and (3) the app has no running container, queued
work or running input. Everything else is asked (dialog) or blocked exactly as before. Each branch is pinned."""
import ast
import inspect
from pathlib import Path
from types import SimpleNamespace

import pytest

from product_classifier import modal_onboarding as mo
from product_classifier.modal_connection import ConnectionError
from tests.ui.test_rc28_update_guard import INPUT, LOST, ReadOnlyLedger, ReadOnlyVolume, receipt

NOW = 2_000_000_000.0
LIFETIME = 4 * (29100 + 0) + 3 * 30  # Deployed timeout_secs 29100 (production v22, read 2026-12-11), 3 retries.
OLD = NOW - LIFETIME - mo.STALE_ATTEMPT_MARGIN_SECONDS - 60
YOUNG = NOW - 600


class ListedVolume(ReadOnlyVolume):
    def __init__(self, files=None, *, mtime=OLD, listable=True):
        super().__init__(files)
        self.mtime, self.listable, self.listed = mtime, listable, []

    def listdir(self, path, recursive=False):
        self.listed.append(path)
        if not self.listable:
            raise OSError("listing unavailable")
        if self.mtime is None:
            return []
        return [SimpleNamespace(path=f"{path.strip('/')}/x.json", mtime=self.mtime)]


def run(monkeypatch, entries, *, calls=None, volume=None, local=None, lifetime=LIFETIME, running=0, backlog=0,
        inputs=0, confirmed=None, now=NOW):
    from modal_proto import api_pb2

    class Stub:
        async def AppList(self, req, *, timeout, retry):
            return api_pb2.AppListResponse(apps=[api_pb2.AppListResponse.AppListItem(
                app_id="ap-x", state=api_pb2.APP_STATE_DEPLOYED, n_running_tasks=running)])

    monkeypatch.setattr(mo, "_call_status", lambda client, call: (calls or {}).get(call, "unknown"))
    monkeypatch.setattr(mo, "UPDATE_CONTAINER_DRAIN_SECONDS", 0.05)
    monkeypatch.setattr(mo, "UPDATE_CONTAINER_POLL_SECONDS", 0.01)
    stats = SimpleNamespace(get_current_stats=lambda: SimpleNamespace(backlog=backlog, num_running_inputs=inputs))
    return mo._assert_update_idle(SimpleNamespace(_stub=Stub()), ReadOnlyLedger(entries), "ap-x", "main",
                                  jobs=volume if volume is not None else ListedVolume(), functions=[stats],
                                  confirmed=confirmed, lifetime=lifetime, now=now,
                                  local_session=(lambda job_id: (local or {}).get(job_id)))


def lost_running():  # The cd56d29f.../a1 shape: RUNNING in the ledger, Modal no longer knows the call.
    return {f"run:{LOST}": receipt(LOST, "RUNNING", call="fc-lost"), f"submit:{LOST}": INPUT}


def no_worker_record():  # Claimed, never started: no call id to ask the provider about.
    return {f"submit:{LOST}": INPUT}


def test_stale_and_call_not_found_is_reconciled_without_asking(monkeypatch):
    [record] = run(monkeypatch, lost_running(), calls={"fc-lost": "not_found"})
    assert (record["key"], record["source"], record["reason"]) == (LOST, "reconciled", "stale_call_not_found")
    seen = record["evidence"]["stale_check"]
    assert seen["age_seconds"] > seen["lifetime_seconds"] + seen["margin_seconds"]
    assert seen["provider_idle"] is True and seen["lifetime_seconds"] == LIFETIME


@pytest.mark.parametrize("local", [{"attempt": 1, "state": "COMPLETED"}, {"attempt": 1, "state": "FAILED"},
                                   {"attempt": 2, "state": "RUNNING"}])  # Attempt 1 superseded locally.
def test_stale_and_ended_on_this_machine_is_reconciled(monkeypatch, local):
    [record] = run(monkeypatch, no_worker_record(), local={LOST.split("/")[0]: local})
    assert record["reason"] == "stale_local_ended" and record["evidence"]["stale_check"]["local"] == local


def test_within_the_timeout_it_is_still_asked(monkeypatch):
    with pytest.raises(ConnectionError) as caught:
        run(monkeypatch, lost_running(), calls={"fc-lost": "not_found"}, volume=ListedVolume(mtime=YOUNG))
    assert caught.value.code == "ATTEMPT_UNVERIFIED" and caught.value.attempts[0]["key"] == LOST


def test_just_inside_the_margin_it_is_still_asked(monkeypatch):
    edge = NOW - LIFETIME - mo.STALE_ATTEMPT_MARGIN_SECONDS + 1
    with pytest.raises(ConnectionError, match="ATTEMPT_UNVERIFIED"):
        run(monkeypatch, lost_running(), calls={"fc-lost": "not_found"}, volume=ListedVolume(mtime=edge))


@pytest.mark.parametrize("local", [None, {"attempt": 1, "state": "RUNNING"}, {"attempt": 1, "state": "UNKNOWN"},
                                   {"attempt": 1, "state": "SUBMITTING"}, {"attempt": "1", "state": "COMPLETED"}])
def test_stale_but_neither_ended_locally_nor_unknown_to_the_provider_is_asked(monkeypatch, local):
    with pytest.raises(ConnectionError, match="ATTEMPT_UNVERIFIED"):
        run(monkeypatch, no_worker_record(), local={LOST.split("/")[0]: local} if local else None)


@pytest.mark.parametrize("volume", [ListedVolume(mtime=None), ListedVolume(listable=False), ReadOnlyVolume()])
def test_missing_age_evidence_is_asked(monkeypatch, volume):
    with pytest.raises(ConnectionError, match="ATTEMPT_UNVERIFIED"):
        run(monkeypatch, lost_running(), calls={"fc-lost": "not_found"}, volume=volume)


def test_an_unreadable_deployed_timeout_disables_it(monkeypatch):
    with pytest.raises(ConnectionError, match="ATTEMPT_UNVERIFIED"):
        run(monkeypatch, lost_running(), calls={"fc-lost": "not_found"}, lifetime=None)


def test_the_evidence_the_operator_confirms_does_not_change_with_time(monkeypatch):
    """Regression: an age in the digest made every confirmation stale by the time it was sent."""
    digests = []
    for now in (NOW, NOW + 60):
        with pytest.raises(ConnectionError) as caught:
            run(monkeypatch, lost_running(), calls={"fc-lost": "not_found"}, volume=ListedVolume(mtime=YOUNG),
                now=now)
        digests.append(caught.value.attempts[0]["evidence_sha256"])
    assert digests[0] == digests[1]


def test_the_operator_confirmation_still_works_when_it_is_asked(monkeypatch):
    with pytest.raises(ConnectionError) as caught:
        run(monkeypatch, lost_running(), calls={"fc-lost": "not_found"}, volume=ListedVolume(mtime=YOUNG))
    digest = caught.value.attempts[0]["evidence_sha256"]
    [record] = run(monkeypatch, lost_running(), calls={"fc-lost": "not_found"}, volume=ListedVolume(mtime=YOUNG),
                   confirmed={LOST: digest})
    assert record["source"] == "operator_confirmed"


def test_a_running_call_blocks_however_old(monkeypatch):
    with pytest.raises(ConnectionError) as caught:
        run(monkeypatch, lost_running(), calls={"fc-lost": "running"})
    assert caught.value.code == "JOB_ACTIVE_OR_UNKNOWN" and caught.value.error_type == "attempt_running"


def test_disagreeing_records_block_however_old(monkeypatch):
    files = {f"/{LOST}/receipt.json": receipt(LOST, call="fc-other")}
    with pytest.raises(ConnectionError) as caught:
        run(monkeypatch, lost_running(), calls={"fc-lost": "not_found"}, volume=ListedVolume(files))
    assert caught.value.error_type == "attempt_conflict"


@pytest.mark.parametrize(("running", "backlog", "inputs", "error_type"), [
    (1, 0, 0, "container_active"), (0, 1, 0, "queue_active"), (0, 0, 1, "queue_active")])
def test_anything_running_on_the_app_blocks_first(monkeypatch, running, backlog, inputs, error_type):
    with pytest.raises(ConnectionError) as caught:
        run(monkeypatch, lost_running(), calls={"fc-lost": "not_found"}, running=running, backlog=backlog,
            inputs=inputs)
    assert caught.value.error_type == error_type


def test_the_age_is_taken_from_the_newest_write_of_the_attempt_and_its_input():
    volume = ListedVolume(mtime=OLD)
    assert mo._last_activity(volume, LOST) == OLD
    assert volume.listed == [f"/{LOST}", f"/{LOST.split('/')[0]}/background"]


# --- The lifetime comes from the deployment; only the retry count comes from the (fingerprinted) source. ---

class FunctionGetStub:
    def __init__(self, function_id="fu-bg", timeout=29100, startup=0, fail=False):
        self.args = function_id, timeout, startup, fail

    async def FunctionGet(self, request, *, retry, timeout):
        from modal_proto import api_pb2

        function_id, seconds, startup, fail = self.args
        if fail:
            raise OSError("unavailable")
        assert request.object_tag == mo.BACKGROUND_FUNCTION and request.app_name == "pc-c05-r03-v1"
        return api_pb2.FunctionGetResponse(function_id=function_id, function=api_pb2.FunctionData(
            timeout_secs=seconds, startup_timeout_secs=startup))


@pytest.mark.parametrize(("stub", "expected"), [
    (FunctionGetStub(), 4 * 29100 + 3 * 30),
    (FunctionGetStub(startup=120), 4 * (29100 + 120) + 3 * 30),
    (FunctionGetStub(timeout=600), 4 * 600 + 3 * 30),
    (FunctionGetStub(function_id="fu-other"), None),  # Another deployment than the hydrated one.
    (FunctionGetStub(timeout=0), None),
    (FunctionGetStub(fail=True), None)])
def test_the_lifetime_is_read_from_the_deployed_function(stub, expected):
    client = SimpleNamespace(_stub=stub)
    assert mo._background_lifetime_seconds(client, "pc-c05-r03-v1", "main", "fu-bg") == expected


def test_the_retry_count_matches_the_deployed_source():
    source = Path(inspect.getsourcefile(mo)).with_name("modal_app_entry.py").read_text(encoding="utf-8")
    retries = [node for node in ast.walk(ast.parse(source)) if isinstance(node, ast.Call)
               and getattr(node.func, "attr", None) == "Retries"]
    assert len(retries) == 1
    values = {keyword.arg: keyword.value.value for keyword in retries[0].keywords}
    assert values == {"max_retries": mo.BACKGROUND_MAX_RETRIES, "max_delay": mo.BACKGROUND_RETRY_MAX_DELAY_SECONDS}
