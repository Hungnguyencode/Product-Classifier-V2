import pytest

from product_classifier.modal_connection import ConnectionError, verify_scope_and_worker
from product_classifier.modal_backend import ModalTransport
from product_classifier.production import (
    LEGACY_WORKER_SHA256, worker_compatibility_candidates, worker_compatibility_sha256,
)
from product_classifier.remote import RemoteError


class Probe:
    """Deployed worker: confirms only its own source fingerprint."""

    def __init__(self, own, scope="s" * 64):
        self.own, self.scope, self.calls = own, scope, []

    def remote(self, scope, worker=None):
        self.calls.append(worker)
        return scope == self.scope and (worker is None or worker == self.own)


def test_candidates_start_with_current_and_pin_released_worker():
    candidates = worker_compatibility_candidates()
    assert candidates[0] == worker_compatibility_sha256() and candidates[1:] == LEGACY_WORKER_SHA256


def test_released_v6_worker_is_accepted_and_pinned_by_its_own_fingerprint():
    probe = Probe(LEGACY_WORKER_SHA256[0])
    assert verify_scope_and_worker(probe, "s" * 64, worker_compatibility_candidates()) == LEGACY_WORKER_SHA256[0]


def test_unknown_worker_is_still_reported_as_outdated():
    with pytest.raises(ConnectionError) as caught:
        verify_scope_and_worker(Probe("f" * 64), "s" * 64, worker_compatibility_candidates())
    assert caught.value.code == "WORKER_VERSION_MISMATCH"


def test_reconcile_only_transport_refuses_new_attempts():
    transport = ModalTransport("app", "main")
    transport.reconcile_only = True
    with pytest.raises(RemoteError):
        transport.submit_attempt({}, b"", b"")
