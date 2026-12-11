"""RC.29 release compatibility, pinned by full fingerprint: the new Desktop with worker RC.29 (v23, bc677a2a...), with
the RC.28 worker of production v22 (712edee4...), with RC.27 (v21, 997bf661...) and with RC.26 (4cd1b489...).
v22 and v23 share the job bundle, so the new Desktop submits to either (v22 keeps its exact host list).
RC.28 evidence for the older pairs: docs/RC28_HANDOVER_VI.md (s5-N-1..5 and s5-S-1)."""
import pytest

from product_classifier.production import (LEGACY_WORKER_BUNDLE_SHA256, LEGACY_WORKER_SHA256, worker_bundle_sha256,
                                           worker_compatibility_sha256)
from product_classifier.ui_backend import C05ProductionEngineAdapter
from tests.ui.test_rc28_presubmit import CONFIG, world  # noqa: F401  (fixture)

RC29 = "bc677a2a496b3afed54dbf963e96eed3a4d491e0bbc7ea89cd6ceb3b2cdc2830"  # v23 (Cập nhật AI deploys this).
RC28 = "712edee498d64c7a80fbd99412f1aef39e1742c36b8c4765909ef5fac3ea243b"  # Production v22.
RC27 = "997bf661a107c00877ee01dfd4557b63ef79ba1b875baa2a29c51e06939d1109"
RC26 = "4cd1b489595ff1fbfd9b58bf2f7ff031fd4a2d13097f8291b22e8a27f55f399b"
BUNDLE = "0b9e1d333c66292d26e602b97d6c43b4a977427e19d8fc85397c13b8c989101a"  # RC.27 = RC.28 = RC.29 job bundle.


def test_the_release_pins_the_full_fingerprints():
    assert worker_compatibility_sha256() == RC29 and worker_bundle_sha256() == BUNDLE
    assert RC29 not in LEGACY_WORKER_SHA256  # The current worker is accepted as current, never as legacy.
    assert LEGACY_WORKER_SHA256[-1] == RC28 and {RC27, RC26} <= set(LEGACY_WORKER_SHA256)
    assert LEGACY_WORKER_BUNDLE_SHA256[RC28] == LEGACY_WORKER_BUNDLE_SHA256[RC27] == BUNDLE
    assert LEGACY_WORKER_BUNDLE_SHA256[RC26] == "3b91e87ffa98d79bb151af9af14df81d4046d2dd69a53bcf3502e38a8e5b8118"


def test_new_desktop_with_worker_v23(world):  # noqa: F811
    world.worker = RC29
    transport = world.connect()
    assert world.probes == [(RC29, CONFIG)]  # One combined probe: scope, fingerprint and baked configuration.
    assert not transport.legacy_worker and transport.worker_sha256 == RC29
    assert transport.worker_bundle_sha256 == BUNDLE and C05ProductionEngineAdapter._connection_can_submit(transport)


def test_new_desktop_with_worker_v22_still_submits(world):  # noqa: F811
    """Before the PO presses Cập nhật AI (and after a rollback to v22) the new Desktop keeps working on v22."""
    world.worker = RC28
    transport = world.connect()
    assert transport.legacy_worker and transport.worker_sha256 == RC28
    assert world.probes == [(RC29, CONFIG), (RC29, None), (RC28, None)]  # Newest released worker is probed first.
    assert transport.worker_bundle_sha256 == BUNDLE and C05ProductionEngineAdapter._connection_can_submit(transport)
    world.probes.clear()
    transport.check()  # Every later submit: the pinned v22 worker only.
    assert world.probes == [(RC28, None)]


@pytest.mark.parametrize(("worker", "bundle", "probes", "submits"), [
    (RC27, BUNDLE, 4, True),
    (RC26, "3b91e87ffa98d79bb151af9af14df81d4046d2dd69a53bcf3502e38a8e5b8118", 5, False),
])
def test_new_desktop_with_an_older_released_worker(world, worker, bundle, probes, submits):  # noqa: F811
    world.worker = worker
    transport = world.connect()
    assert transport.legacy_worker and transport.worker_sha256 == worker
    assert transport.worker_bundle_sha256 == bundle  # Jobs are prepared for the bundle that worker verifies.
    assert len(world.probes) == probes
    assert C05ProductionEngineAdapter._connection_can_submit(transport) is submits
    world.probes.clear()
    transport.check()
    assert world.probes == [(worker, None)]
