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
    assert candidates[0] == worker_compatibility_sha256() and candidates[1:] == LEGACY_WORKER_SHA256[::-1]
    # The newest released worker (RC.28, production v22) is the first legacy probe, then RC.27 (v21).
    assert candidates[1] == "712edee498d64c7a80fbd99412f1aef39e1742c36b8c4765909ef5fac3ea243b"
    assert candidates[2] == "997bf661a107c00877ee01dfd4557b63ef79ba1b875baa2a29c51e06939d1109"


@pytest.mark.parametrize(("worker", "calls"), [
    ("712edee498d64c7a80fbd99412f1aef39e1742c36b8c4765909ef5fac3ea243b", 2),  # Production v22.
    ("997bf661a107c00877ee01dfd4557b63ef79ba1b875baa2a29c51e06939d1109", 3),  # Production v21.
])
def test_a_new_machine_reaches_the_released_workers_newest_first(worker, calls):
    probe = Probe(worker)
    assert verify_scope_and_worker(probe, "s" * 64, worker_compatibility_candidates()) == probe.own
    assert len(probe.calls) == calls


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

    # RC.29 release worker (v23, full fingerprint, the value Cập nhật AI deploys). Adds to RC.28 (v22, 712edee4...):
    # the public HTTPS media policy and blocked-row reasons (production_recovery.py, modal_background.py, linux_worker.py);
    # Modal-side only, so the job bundle is RC.27's and RC.28's.
    assert worker_compatibility_sha256() == "bc677a2a496b3afed54dbf963e96eed3a4d491e0bbc7ea89cd6ceb3b2cdc2830"
    v8 ="a350afa33f1815f44e463efe0a0c8b4fac9617f6e0c0745be850257353699dfd"
    rc25 = "39f90a4ee65a732ce7bb487b6d9b3f47b0013f30a2fb6157d691533f3c73f4bd"  # Deployed before the fast engine.
    previous_bundle = "f0393884a4070175c335d97229ef5748865faefd6a507f75529db4bcebaf32d8"
    assert v8 in LEGACY_WORKER_SHA256 and LEGACY_WORKER_BUNDLE_SHA256[v8] == previous_bundle
    assert rc25 in LEGACY_WORKER_SHA256 and LEGACY_WORKER_BUNDLE_SHA256[rc25] == previous_bundle
    v13 = "b18d732ff1563cf60061cd87dbf1fc76326b64e3ba4103bb88999d13e4c86e8e"  # Deployed Fast V2 (rollback target).
    assert v13 in LEGACY_WORKER_SHA256
    assert LEGACY_WORKER_BUNDLE_SHA256[v13] == "eec2dfa99d2f298d779d76e0679e5187745f367622754ccbb5c4e1ee62278940"
    v14 = "dbafcdf744d1aa2975f67d328a7dd010b59d07dcdc6ae01d5e8701312e7deb7f"  # Deployed L4 Fast V2 (deployment 14).
    assert v14 in LEGACY_WORKER_SHA256
    assert LEGACY_WORKER_BUNDLE_SHA256[v14] == "d7e2db2e4d17bb9b03b0b029a4b06d424d23d9d45216c021146a376f1a6327f5"
    v15 = "7622da773e5f8727c1167ddd241823239b75505a57d88293728030ebb8e242ca"  # Deployed L4 Fast V2 (deployment 15).
    assert v15 in LEGACY_WORKER_SHA256
    # Section 15 changed only Modal-side modules, so v15 and v16 share one job bundle.
    assert LEGACY_WORKER_BUNDLE_SHA256[v15] == "e00b2f6fe731640cd61737ea2bbe0ba914f79c5cbf12e4a77ee6649e767ee5d0"
    v16 = "a57964bb048e88f2d1426163dea16c42dae463e28bfed3d942b89c86a408d4ec"  # Deployed L4 Fast V2 (deployment 16).
    # A connected v16 deployment stays identifiable (its own bundle is pinned for its jobs). The worker checks
    # the job bundle against its installed files, so a job prepared on v16 runs only on a v16 deployment.
    assert v16 in LEGACY_WORKER_SHA256
    assert LEGACY_WORKER_BUNDLE_SHA256[v16] == LEGACY_WORKER_BUNDLE_SHA256[v15]
    # Section 17 changed the job bundle (fast_v2 engine/batching/staged, production_worker): new jobs need it.
    assert worker_bundle_sha256() != LEGACY_WORKER_BUNDLE_SHA256[v16]
    # Section 18 (deployment configuration) changed only Modal-side modules: v17 jobs, paused ones included, keep
    # the same bundle and therefore run on the new worker.
    v17 = "a01c373270ec10fa35060b4af32f8c4c1d0bf3f5903c97bd57d2fd19c7b6947a"  # Deployed L4 Fast V2 (deployment 17).
    v17_bundle = "4b96da487a9a5a1cc4d82520c4ae5bac544fdd71eed809b874ab3920cd198aa3"
    assert v17 in LEGACY_WORKER_SHA256 and LEGACY_WORKER_BUNDLE_SHA256[v17] == v17_bundle
    # v18 (deployment 18, the proven section-19 baseline) shares the v17 job bundle and stays identifiable.
    v18 = "c88b4c152c93d1f6f0fc5b70f1978b767d33fef3c760a9912876ede28c3322c4"
    assert v18 in LEGACY_WORKER_SHA256 and LEGACY_WORKER_BUNDLE_SHA256[v18] == v17_bundle
    # Section 19 changed bundle modules (fast_v2 engine/batching): jobs prepared on v18, paused ones included, run
    # only on a v18 deployment; finish or abandon them before Update AI.
    assert worker_bundle_sha256() != v17_bundle
    # v19 (deployment 19, the measured release baseline of section 20) shares the current job bundle: jobs prepared or
    # paused on v19 keep resuming on v19 and on a worker updated from this release (only deploy_config.py changed).
    v19 = "72e3b2e8f1f5eed4a98f82400e9eabf1165e0605ec0af8909037f252c0c6dd9a"
    rc26 = "4cd1b489595ff1fbfd9b58bf2f7ff031fd4a2d13097f8291b22e8a27f55f399b"  # Deployment v20.
    rc26_bundle = "3b91e87ffa98d79bb151af9af14df81d4046d2dd69a53bcf3502e38a8e5b8118"  # Same bundle as v19.
    assert v19 in LEGACY_WORKER_SHA256 and LEGACY_WORKER_BUNDLE_SHA256[v19] == rc26_bundle
    # RC.27 changes the policy: the deployed RC.26 worker stays identifiable but cannot take RC.27 jobs.
    assert rc26 in LEGACY_WORKER_SHA256 and LEGACY_WORKER_BUNDLE_SHA256[rc26] == rc26_bundle != worker_bundle_sha256()
    # RC.28 research changed only Modal-side modules: the deployed RC.27 worker (v21) stays accepted and shares the
    # current job bundle, so jobs prepared or paused on RC.27 resume on the updated worker.
    rc27 = "997bf661a107c00877ee01dfd4557b63ef79ba1b875baa2a29c51e06939d1109"
    assert rc27 in LEGACY_WORKER_SHA256 and LEGACY_WORKER_BUNDLE_SHA256[rc27] == worker_bundle_sha256()
    # RC.29 likewise: production v22 stays accepted and shares the bundle (new Desktop submits to v22 or v23).
    rc28 = "712edee498d64c7a80fbd99412f1aef39e1742c36b8c4765909ef5fac3ea243b"
    assert rc28 in LEGACY_WORKER_SHA256 and LEGACY_WORKER_BUNDLE_SHA256[rc28] == worker_bundle_sha256()


def test_job_bundle_fingerprint_requires_updated_worker_for_new_jobs():
    """A streaming transport changes both hashes. Older workers remain identifiable for history."""
    from product_classifier.production import LEGACY_WORKER_BUNDLE_SHA256, worker_bundle_sha256

    assert worker_bundle_sha256() == "0b9e1d333c66292d26e602b97d6c43b4a977427e19d8fc85397c13b8c989101a"
    v7 = "6f19bf4020fe2b4864b16c588390b163d055d547bd769714f66dc76332429d6c"
    assert LEGACY_WORKER_BUNDLE_SHA256[v7] == "e7a4a04c8784d22a7222c43f8b3d74ce488d1e2999d9e972dfae5dcad045b80f"
    assert set(LEGACY_WORKER_BUNDLE_SHA256) == set(LEGACY_WORKER_SHA256)
    rc20 = "b7ed3f86a0035fab524c168b95d20d11856af1539c2afc334d9e8f1cdc532603"
    assert LEGACY_WORKER_BUNDLE_SHA256[rc20] == "f0393884a4070175c335d97229ef5748865faefd6a507f75529db4bcebaf32d8"
    assert verify_scope_and_worker(Probe(v7), "s" * 64, worker_compatibility_candidates()) == v7
