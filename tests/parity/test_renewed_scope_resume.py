"""An approval that ends while a Cloud job runs: the worker stops at a durable checkpoint (AUTHORIZATION_ENDED). After
an Owner/Manager renewal that keeps the scope (same approval reference, hosts and deployment, so the same binding),
the same job continues from that checkpoint, bounded by the renewed end. The deployed worker itself refuses any other
binding, and an observe-only connection can never submit."""
from __future__ import annotations

import time

import pytest

from product_classifier import modal_background
from product_classifier.modal_backend import ModalTransport
from product_classifier.modal_connection import scope_sha
from product_classifier.production import ProductionBackend
from product_classifier.remote import RemoteError
from tests.parity.test_modal_backend import FakeVolume
from tests.parity.test_modal_background import background  # noqa: F401


def _reconnect(b, *, expires_in, **binding):
    """What Connect returns after the renewal: the verified binding and the approval's (new) end."""
    transport = ModalTransport(b.backend.admin.modal_app, b.backend.admin.modal_environment, sdk=b.sdk,
                               client=object(), binding=dict(b.transport.binding, **binding))
    transport.authorization_expires_at = time.time() + expires_in
    return ProductionBackend(b.backend.root, b.backend.admin, transport=transport), transport


def _run(b, backend, call_id):
    config = backend.admin
    call = b.sdk.calls[call_id]
    outcome = modal_background.execute_background(
        call.key, call.object_id, b.sdk.volume.root, b.sdk.volume, b.sdk.cache, FakeVolume(b.sdk.cache), b.sdk.ledger,
        config, lambda digest: digest == scope_sha(config))
    call.completed = True
    backend.poll()
    return outcome


def _stop_at_authorization_end(b, monkeypatch):
    monkeypatch.setattr(modal_background, "WINDOW_ROWS", 1)
    commit = modal_background.Run.checkpoint

    def approval_ends_after_first_window(self, *args, **kwargs):
        commit(self, *args, **kwargs)
        if self.state["normal"]["processed"] == 1:
            self.job["modal_authorization_expires_at"] = time.time() - 1  # The 7-day approval ends now.

    monkeypatch.setattr(modal_background.Run, "checkpoint", approval_ends_after_first_window)
    b.backend.prepare_rows(b.rows)
    job = b.backend.submit()
    b.execute(b.sdk.calls[job["modal_call_id"]])
    monkeypatch.setattr(modal_background.Run, "checkpoint", commit)
    b.backend.poll()
    partial = b.backend.fetch_results()
    assert partial["state"] == "PARTIAL" and partial["result"]["stop_reason"] == "AUTHORIZATION_ENDED"
    assert 0 < partial["result"]["processed"] < len(b.rows)
    return partial


def test_after_a_renewal_that_keeps_the_scope_the_same_job_continues_from_its_checkpoint(background, monkeypatch):  # noqa: F811
    b = background
    partial = _stop_at_authorization_end(b, monkeypatch)
    done_before = b.backend.results()
    renewed, transport = _reconnect(b, expires_in=7 * 86400)
    attempt = renewed.resume()
    assert attempt["job_id"] == partial["job_id"] and attempt["attempt"] == partial["attempt"] + 1
    assert attempt["modal_authorization_expires_at"] == transport.authorization_expires_at  # The renewed end.
    _run(b, renewed, attempt["modal_call_id"])
    final = renewed.fetch_results()
    assert final["state"] == "COMPLETED" and len(renewed.results()) == len(b.rows)
    assert renewed.results()[:len(done_before)] == done_before  # Rows done before the end are kept, not redone.
    assert len(b.sdk.calls) == 2  # One job, two attempts: no duplicate submission.


def test_the_worker_refuses_to_continue_a_job_under_another_binding(background, monkeypatch):  # noqa: F811
    b = background
    _stop_at_authorization_end(b, monkeypatch)
    renewed, _ = _reconnect(b, expires_in=7 * 86400, scope_sha256="0" * 64)  # A renewal that changed the scope.
    with pytest.raises(PermissionError):
        renewed.resume()  # The client already refuses; the deployed worker would also refuse (state.json binding).


def test_without_a_renewal_the_continued_attempt_stops_again_at_once(background, monkeypatch):  # noqa: F811
    b = background
    _stop_at_authorization_end(b, monkeypatch)
    stale, _ = _reconnect(b, expires_in=-1)
    attempt = stale.resume()
    _run(b, stale, attempt["modal_call_id"])
    again = stale.fetch_results()
    assert again["state"] == "PARTIAL" and again["result"]["stop_reason"] == "AUTHORIZATION_ENDED"


def test_observe_only_transport_cannot_submit_or_resume(background, monkeypatch):  # noqa: F811
    b = background
    _stop_at_authorization_end(b, monkeypatch)
    observe, transport = _reconnect(b, expires_in=-1)
    transport.reconcile_only = True
    calls = len(b.sdk.calls)
    with pytest.raises(RemoteError):
        observe.resume()  # New jobs go through the same _start guard and are refused the same way.
    assert len(b.sdk.calls) == calls
