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


# --- Automatic Recovery media methods ---------------------------------------------------------------------
from types import SimpleNamespace

from product_classifier.production_media import MediaAccessError, MediaResponseError
from product_classifier.production_recovery import RecoveryMedia, rewrite_url
from product_classifier.remote_artifacts import sha256

HOSTS = {"fineartamerica.com", "www.dropbox.com"}


def test_rewrite_only_within_approved_hosts_and_never_changes_host():
    assert rewrite_url("http://fineartamerica.com/a.jpg?x=1", HOSTS) == "https://fineartamerica.com/a.jpg?x=1"
    assert rewrite_url("https://www.dropbox.com/scl/fi/a/b.png?rlkey=k", HOSTS).endswith("rlkey=k&dl=1")
    assert rewrite_url("https://www.dropbox.com/s/a/b.png?dl=0", HOSTS) is None  # Handled by the transport.
    assert rewrite_url("http://other.example/a.jpg", HOSTS) is None
    assert rewrite_url("http://fineartamerica.com:8080/a.jpg", HOSTS) is None
    assert rewrite_url("http://u@fineartamerica.com/a.jpg", HOSTS) is None


def _recovery(fetch, *, sources=None, seconds=1800, clock=None):
    slept = []
    media = RecoveryMedia(HOSTS, retry_sources=sources, sleep=slept.append, jitter=lambda: 0, seconds=seconds,
                          **({"clock": clock} if clock else {}))
    media.transport = SimpleNamespace(hosts=frozenset(HOSTS), fetch=fetch)
    return media, slept


def test_recovery_retries_transient_failures_with_growing_backoff_then_succeeds():
    calls = []

    def fetch(url):
        calls.append(url)
        if len(calls) < 3:
            raise MediaResponseError("rate_limited", "429")
        return b"ok", "image/png"

    url = "http://fineartamerica.com/a.png"
    media, slept = _recovery(fetch, sources=[[sha256(url.encode())]])
    media._local.approved = {sha256(url.encode())}
    assert media._fetch(url) == (b"ok", "image/png")
    assert calls == ["https://fineartamerica.com/a.png"] * 3 and slept == [2, 8]


def test_recovery_does_not_retry_permanent_or_unselected_sources():
    calls = []

    def fetch(url):
        calls.append(url)
        raise MediaResponseError("access_denied", "403")

    url = "https://www.dropbox.com/s/a/b.png?dl=1"
    media, slept = _recovery(fetch, sources=[[sha256(url.encode())]])
    media._local.approved = {sha256(url.encode())}
    with pytest.raises(MediaResponseError):
        media._fetch(url)
    assert len(calls) == 1 and not slept
    with pytest.raises(MediaAccessError):
        media._fetch("https://www.dropbox.com/s/other.png?dl=1")


def test_recovery_stops_at_its_time_budget():
    now = [0.0]

    def fetch(url):
        now[0] += 1000
        raise TimeoutError()

    url = "https://fineartamerica.com/a.png"
    media, _ = _recovery(fetch, sources=[[sha256(url.encode())]], seconds=1500, clock=lambda: now[0])
    media._local.approved = {sha256(url.encode())}
    with pytest.raises(MediaAccessError, match="budget"):
        media._fetch(url)


def test_first_pass_marks_rewritable_sources_as_eligible_without_changing_the_first_pass():
    def fetch(url):
        raise MediaAccessError("Media URL is outside the approved HTTPS hosts")

    media, _ = _recovery(fetch)
    loaded = media.load_row(7, {"designs": "http://fineartamerica.com/a.png", "thumbnail": ""})
    assert not loaded["artworks"] and media.eligible == {7: [sha256(b"http://fineartamerica.com/a.png")]}


def test_worker_fingerprint_change_must_be_released_deliberately():
    """Changing any worker-side file changes this value. When it does, deliberately publish the worker: append the
    previously deployed fingerprint to LEGACY_WORKER_SHA256 (so deployed workers stay accepted) and update this pin."""
    from product_classifier.production import LEGACY_WORKER_BUNDLE_SHA256, worker_bundle_sha256

    assert worker_compatibility_sha256() == "39f90a4ee65a732ce7bb487b6d9b3f47b0013f30a2fb6157d691533f3c73f4bd"
    v8 ="a350afa33f1815f44e463efe0a0c8b4fac9617f6e0c0745be850257353699dfd"
    assert v8 in LEGACY_WORKER_SHA256 and LEGACY_WORKER_BUNDLE_SHA256[v8] == worker_bundle_sha256()


def test_job_bundle_fingerprint_requires_updated_worker_for_new_jobs():
    """A streaming transport changes both hashes. Older workers remain identifiable for history."""
    from product_classifier.production import LEGACY_WORKER_BUNDLE_SHA256, worker_bundle_sha256

    assert worker_bundle_sha256() == "f0393884a4070175c335d97229ef5748865faefd6a507f75529db4bcebaf32d8"
    v7 = "6f19bf4020fe2b4864b16c588390b163d055d547bd769714f66dc76332429d6c"
    assert LEGACY_WORKER_BUNDLE_SHA256[v7] == "e7a4a04c8784d22a7222c43f8b3d74ce488d1e2999d9e972dfae5dcad045b80f"
    assert set(LEGACY_WORKER_BUNDLE_SHA256) == set(LEGACY_WORKER_SHA256)
    rc20 = "b7ed3f86a0035fab524c168b95d20d11856af1539c2afc334d9e8f1cdc532603"
    assert LEGACY_WORKER_BUNDLE_SHA256[rc20] == worker_bundle_sha256()
    assert verify_scope_and_worker(Probe(v7), "s" * 64, worker_compatibility_candidates()) == v7
