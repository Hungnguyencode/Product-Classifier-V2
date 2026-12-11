"""RC.28 release compatibility, pinned by full fingerprint: Desktop RC.28 with worker RC.28 (712edee4...), with the
RC.27 worker of production v21 (997bf661...) and with the RC.26 worker (4cd1b489...). Staging evidence for the first
two pairs: docs/RC28_HANDOVER_VI.md (s5-N-1..5 and s5-S-1)."""
import pytest

from product_classifier.production import (LEGACY_WORKER_BUNDLE_SHA256, LEGACY_WORKER_SHA256, worker_bundle_sha256,
                                           worker_compatibility_sha256)
from tests.ui.test_rc28_presubmit import CONFIG, world  # noqa: F401  (fixture)

RC28 = "712edee498d64c7a80fbd99412f1aef39e1742c36b8c4765909ef5fac3ea243b"
RC27 = "997bf661a107c00877ee01dfd4557b63ef79ba1b875baa2a29c51e06939d1109"
RC26 = "4cd1b489595ff1fbfd9b58bf2f7ff031fd4a2d13097f8291b22e8a27f55f399b"
BUNDLE = "0b9e1d333c66292d26e602b97d6c43b4a977427e19d8fc85397c13b8c989101a"  # RC.27 = RC.28 job bundle.


def test_the_release_pins_the_full_fingerprints():
    assert worker_compatibility_sha256() == RC28 and worker_bundle_sha256() == BUNDLE
    assert RC28 not in LEGACY_WORKER_SHA256  # The current worker is accepted as current, never as legacy.
    assert {RC27, RC26} <= set(LEGACY_WORKER_SHA256)
    assert LEGACY_WORKER_BUNDLE_SHA256[RC27] == BUNDLE
    assert LEGACY_WORKER_BUNDLE_SHA256[RC26] == "3b91e87ffa98d79bb151af9af14df81d4046d2dd69a53bcf3502e38a8e5b8118"


def test_desktop_rc28_with_worker_rc28(world):  # noqa: F811
    world.worker = RC28
    transport = world.connect()
    assert world.probes == [(RC28, CONFIG)]  # One combined probe: scope, fingerprint and baked configuration.
    assert not transport.legacy_worker and transport.worker_sha256 == RC28
    assert transport.worker_bundle_sha256 == BUNDLE


@pytest.mark.parametrize(("worker", "bundle", "probes"), [
    (RC27, BUNDLE, 3),  # Combined probe (False: not RC.28), then the current fingerprint, then RC.27.
    (RC26, "3b91e87ffa98d79bb151af9af14df81d4046d2dd69a53bcf3502e38a8e5b8118", 4),
])
def test_desktop_rc28_with_a_released_worker_on_a_new_machine(world, worker, bundle, probes):  # noqa: F811
    world.worker = worker
    transport = world.connect()
    assert transport.legacy_worker and transport.worker_sha256 == worker
    assert transport.worker_bundle_sha256 == bundle  # Jobs are prepared for the bundle that worker verifies.
    assert len(world.probes) == probes  # Before RC.28's newest-first order: 16 probes for RC.27 (76 s measured).
    world.probes.clear()
    transport.check()  # Every later submit: the pinned worker only.
    assert world.probes == [(worker, None)]
