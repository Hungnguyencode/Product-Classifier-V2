"""RC.28 after the v22 deploy (session c893134ac8eb48b9, 2026-12-11).

1. With 21/21 rows verified, the UI turned red ("Tạm mất kết nối ... (UNKNOWN)") for one poll and then completed.
   desktop.log: RUNNING -> UNKNOWN {"reason": "CALL_DONE_NO_RECEIPT"} at 12:38:08.633, COMPLETED 3.9 s later. No
   exception: the poll read the ledger/Volume receipts, the worker then published its receipt and returned, and the
   poll's call-status read saw the call ended. Root fix: read the receipts once more after seeing the call end.
   Display: a failed poll shows amber "Đang kết nối lại…" with the last verified state until the 6th consecutive
   failure.
2. "Gửi → Hoàn tất" showed "Chưa có dữ liệu" although job.json held both marks: the UI payload (EngineManagedJob.
   to_dict) dropped ``timing``. The submit mark is now also written with the attempt's first record (SUBMITTING)."""
from __future__ import annotations

import json
import threading
import time
from types import SimpleNamespace

import pytest

from product_classifier import local_ui
from product_classifier.local_ui import LocalUIApp
from product_classifier.modal_backend import ModalTransport
from product_classifier.remote import RemoteError
from tests.parity.test_modal_background import background  # noqa: F401  (fixture)
from tests.ui.test_auto_resume import Remote, start, wait_for_idle

JOB, INPUT, ART = "c893134ac8eb48b9", "b" * 64, "c" * 64
KEY = f"{JOB}/a1"
RELEASED_DELAYS = local_ui.MODAL_RECOVERY_DELAYS
UNKNOWN_ERROR = ("Remote status is UNKNOWN (last known: RUNNING). Do not resubmit; retry monitoring to verify "
                 "existing attempt.")
TIMING = {"submit_to_completed_seconds": 76.7, "submit_seconds": 7.9, "queue_and_container_seconds": 9.5,
          "setup_seconds": 23.5, "inference_seconds": 22.8, "worker_seconds": 52.3, "sync_seconds": 6.9}


# --- 1a. The poll race, at the transport. ---

class Errors:
    class FunctionTimeoutError(Exception):
        pass

    class TimeoutError(Exception):
        pass

    class RemoteError(Exception):
        pass


def _receipt(state, **extra):
    return dict(key=KEY, input_sha256=INPUT, call_id="fc-1", function_id="fu-1", state=state, **extra)


class Provider:
    """Ledger, Volume and call of one attempt. ``publish`` is what the worker does just before its call returns."""

    def __init__(self, *, publish_during_poll=True, published=None):
        self.published = None
        self.publish_during_poll = publish_during_poll
        self.terminal = published or _receipt("OUTPUT_READY", artifact_sha256=ART, outcome="COMPLETED")

    def get(self, key, default=None):
        if key == f"run:{KEY}":
            return self.published or _receipt("RUNNING")
        return default

    def read_file(self, path):
        if path == f"/{KEY}/receipt.json" and self.published:
            yield json.dumps(self.published).encode()
        elif path == f"/{KEY}/started.json":
            yield json.dumps(_receipt("RUNNING")).encode()
        else:
            raise FileNotFoundError(path)

    def call(self, call_id, **kwargs):
        def get(timeout):
            if self.publish_during_poll:
                self.published = self.terminal  # Published and returned after the receipts were read.
            return None

        return SimpleNamespace(get=get)


def _poll(provider):
    sdk = SimpleNamespace(exception=Errors, FunctionCall=SimpleNamespace(from_id=provider.call))
    transport = ModalTransport("pc-c05-r03-v1", "main", sdk=sdk, client=object(), binding={})
    transport.resources = lambda cached=False: (None, provider, provider)
    return transport.poll_attempt({"job_id": JOB, "attempt": 1, "modal_background": 1, "input_sha256": INPUT,
                                   "modal_call_id": "fc-1", "modal_function_id": "fu-1", "state": "RUNNING",
                                   "row_count": 21})


def test_a_call_that_ends_during_the_poll_is_read_as_its_published_receipt():
    answer = _poll(Provider())
    assert answer["state"] == "OUTPUT_READY" and answer["modal_artifact_sha256"] == ART


def test_a_failed_receipt_published_during_the_poll_is_failed():
    assert _poll(Provider(published=_receipt("FAILED")))["state"] == "FAILED"


def test_an_ended_call_with_no_receipt_at_all_stays_unknown():
    provider = Provider(publish_during_poll=False)
    assert _poll(provider) == {"modal_function_id": "fu-1", "modal_call_id": "fc-1", "state": "UNKNOWN",
                               "unknown_reason": "CALL_DONE_NO_RECEIPT"}


@pytest.mark.parametrize("field", ["call_id", "input_sha256", "key"])
def test_a_late_receipt_for_another_call_or_input_is_a_mismatch(field):
    wrong = dict(_receipt("OUTPUT_READY", artifact_sha256=ART), **{field: "other"})
    assert _poll(Provider(published=wrong)) == {"state": "UNKNOWN", "unknown_reason": "RECEIPT_MISMATCH"}


# --- 1b. Display: amber while retrying, red only past the threshold. ---

class Flaky(Remote):
    """RUNNING with 3/3 rows verified, then ``failures`` UNKNOWN polls, then COMPLETED."""

    def __init__(self, root, failures):
        super().__init__(root)
        self.plan = ["RUNNING"] + ["UNKNOWN"] * failures + ["COMPLETED"]
        self.views, self.job, self.go = [], None, threading.Event()

    def status(self, job_id):
        self.go.wait(5)
        if self.job is not None:
            self.views.append(self.job.to_dict())  # What the UI shows after the previous observation.
        state = self.plan.pop(0) if self.plan else "COMPLETED"
        self.processed = len(self.rows)
        snap = dict(self.local_status(job_id), state=state, remote_state=state)
        if state == "UNKNOWN":
            snap.update(remote_state="UNKNOWN", last_known_state="RUNNING", error=UNKNOWN_ERROR)
        if state == "COMPLETED":
            snap["timing"] = TIMING
        return snap


def _run(tmp_path, monkeypatch, failures):
    monkeypatch.setattr(local_ui, "MODAL_RECOVERY_DELAYS", (0.001,) * 8)
    monkeypatch.setattr(local_ui, "BACKGROUND_RECHECK_DELAYS", ())
    remote = Flaky(tmp_path, failures)
    app, job = start(tmp_path, remote)
    remote.job = job
    remote.go.set()
    wait_for_idle(job)
    return remote.views, job.to_dict()


def test_one_failed_poll_is_amber_reconnecting_with_the_verified_progress(tmp_path, monkeypatch):
    views, final = _run(tmp_path, monkeypatch, failures=1)
    during = views[2]  # After RUNNING, then the failed poll.
    assert during["reconnecting"] is True and during["observed_state"] == "UNKNOWN"
    assert during["state"] == "RUNNING" and during["remote_state"] == "RUNNING"  # Never "Chưa xác định".
    assert during["processed"] == 3 and during["error_message"] is None and during["user_message_vi"] == ""
    assert final["state"] == "COMPLETED" and final["reconnecting"] is False and final["poll_failures"] == 0
    assert final["timing"] == TIMING


def test_red_unknown_only_from_the_sixth_consecutive_failure(tmp_path, monkeypatch):
    views, _ = _run(tmp_path, monkeypatch, failures=7)
    unknown = [view for view in views if view["observed_state"] == "UNKNOWN"]
    assert [view["reconnecting"] for view in unknown] == [True] * 5 + [False] * 2
    assert [view["state"] for view in unknown] == ["RUNNING"] * 5 + ["UNKNOWN"] * 2
    assert "UNKNOWN" in unknown[-1]["user_message_vi"]  # Past the threshold: the former red message.
    assert local_ui.UNKNOWN_ALERT_FAILURES == 6 and sum(RELEASED_DELAYS[:5]) == 30


def test_out_of_retries_is_red_even_below_the_threshold(tmp_path, monkeypatch):
    monkeypatch.setattr(local_ui, "MODAL_RECOVERY_DELAYS", (0.001,) * 2)
    monkeypatch.setattr(local_ui, "BACKGROUND_RECHECK_DELAYS", ())
    remote = Flaky(tmp_path, failures=10)
    app, job = start(tmp_path, remote)
    remote.job = job
    remote.go.set()
    wait_for_idle(job)
    final = job.to_dict()
    assert final["state"] == "UNKNOWN" and final["reconnecting"] is False


# --- 2. Gửi → Hoàn tất reaches the UI, survives reopening, and the submit mark is written first. ---

def test_timing_reaches_the_ui_and_survives_reopening_the_app(tmp_path, monkeypatch):
    views, final = _run(tmp_path, monkeypatch, failures=0)
    assert final["timing"] == TIMING
    remote = Remote.__new__(Remote)  # A new process over the same job folder (no new submit).
    remote.path, remote.profiles, remote.calls = tmp_path / Remote.jid, SimpleNamespace(), [1]
    remote.rows, remote.state, remote.processed, remote.release = [{}] * 3, "COMPLETED", 3, threading.Event()
    remote.local_status = lambda job_id: {"state": "COMPLETED", "provider": "modal", "attempt": 1, "processed": 3,
                                          "row_count": 3, "counts": {"PER": 0, "FIX": 3, "failed": 0},
                                          "timing": TIMING}
    reopened = LocalUIApp(tmp_path, classification_engine=remote, engine_poll_interval=0.001)
    [item] = reopened.list_engine_jobs()
    assert reopened.get_engine_job(item["job_id"]).to_dict()["timing"] == TIMING


def test_the_submit_mark_is_saved_before_the_spawn_and_never_sent_to_the_worker(background, monkeypatch):  # noqa: F811
    b = background
    b.backend.prepare_rows(b.rows)
    sent, seen = [], []

    def lost(job, data, checkpoint):
        sent.append(dict(job))
        seen.append(json.loads((b.backend.root / "job.json").read_text(encoding="utf-8")))
        raise RemoteError("Modal submission could not be confirmed. Monitor this existing attempt.")

    monkeypatch.setattr(b.backend.transport, "submit_attempt", lost)
    before = time.time()
    with pytest.raises(RemoteError):
        b.backend.submit()
    [record] = seen  # job.json while the spawn was in flight.
    assert record["state"] == "SUBMITTING" and before - 1 <= record["submit_requested_at"] <= time.time()
    assert "submit_requested_at" not in sent[0] and "results_ready_at" not in sent[0]
    assert b.backend.status()["submit_requested_at"] == record["submit_requested_at"]  # Kept after the loss.
