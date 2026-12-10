"""RC.28: the Desktop's 17-20 s between "submit" and the spawn (phase-2 staging, every job).

Measured cause: ~17 sequential Modal round trips of ~0.5 s from the Desktop plus two calls to the single-use scope
container (~4.6 s each, a cold container per call). Now: the read-only lookups are sent at once and checked in the
former order, and scope + worker fingerprint + baked configuration are confirmed by one scope call when the deployed
worker is the current one. Every check still runs; any failure is classified by the former calls.
"""
from __future__ import annotations

import asyncio
import threading
import time
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from product_classifier import modal_connection as mc
from product_classifier import modal_onboarding as mo
from product_classifier.modal_backend import ModalTransport
from product_classifier.production import LEGACY_WORKER_SHA256, worker_compatibility_candidates, \
    worker_compatibility_sha256
from product_classifier.remote import RemoteError

CONFIG = "c" * 64
RPC = 0.05


def _profile(workspace="ws"):
    scope = mo.build_profile_scope(modal_app="pc-c05-r03-v1", modal_environment="main",
                                   written_approval="audit-" + "a" * 32, data_approval="audit-" + "a" * 32,
                                   media_hosts=["images.example.invalid"], provider_permitted=True)
    return mc.Profile(id="p", workspace=workspace, expires_at=datetime.now(timezone.utc) + timedelta(days=1),
                      config=scope)


class World:
    """What is deployed, plus a log of every call the Desktop makes."""

    def __init__(self, profile):
        self.scope = mc.scope_sha(profile.config)
        self.worker, self.config, self.workspace, self.identity = worker_compatibility_sha256(), CONFIG, "ws", (
            "ap-1", 21)
        self.ids = {}
        self.probes, self.events = [], []
        self.lock = threading.Lock()

    def log(self, name):
        with self.lock:
            self.events.append((name, time.perf_counter()))

    def handle(self, object_id):
        world = self

        class Handle:
            def __init__(self):
                self.object_id = None

            def hydrate(self):
                world.log("hydrate")
                time.sleep(RPC)
                self.object_id = world.ids.get(object_id, object_id)

            def remote(self, scope, worker=None, bundle=None, config=None):  # check_connection_scope semantics.
                world.probes.append((worker, config))
                world.log("probe")
                if scope != world.scope:
                    return False
                if worker is None:
                    return bundle is None and config is None
                return worker == world.worker and config in (None, world.config)

            def put(self, *a, **k):
                world.log("put")
                return True

        return Handle()

    def sdk(self):
        return SimpleNamespace(
            Client=SimpleNamespace(from_credentials=lambda *a: SimpleNamespace(close=lambda: None)),
            Function=SimpleNamespace(from_name=lambda app, name, **kw: self.handle(f"fu-{name}")),
            Volume=SimpleNamespace(from_name=lambda name, **kw: self.handle(f"vo-{name}")),
            Dict=SimpleNamespace(from_name=lambda name, **kw: self.handle(f"di-{name}")))

    def workspace_lookup(self, client):
        self.log("workspace")
        time.sleep(RPC)
        return self.workspace

    def deployment_lookup(self, client, app, env):
        self.log("deployment")
        time.sleep(RPC)
        return self.identity


@pytest.fixture
def world(monkeypatch):
    monkeypatch.setattr(mc, "WORKER_HINTS", {})  # A fresh Desktop process.
    profile = _profile()
    w = World(profile)

    def connect(**kwargs):
        options = dict(expected_worker_sha256=worker_compatibility_candidates(), expected_config_sha256=CONFIG)
        options.update(kwargs)
        return mc.connect(profile, ("ak", "secret"), sdk=w.sdk(), workspace_lookup=w.workspace_lookup,
                          deployment_lookup=w.deployment_lookup, **options)

    w.connect = connect
    return w


def test_current_worker_is_confirmed_by_one_scope_call(world):
    transport = world.connect()
    assert world.probes == [(worker_compatibility_sha256(), CONFIG)]  # Connect: one call instead of two.
    world.probes.clear()
    transport.check()
    assert world.probes == [(worker_compatibility_sha256(), CONFIG)]  # Every submit: one call instead of two.
    assert transport.last_check_timing["combined_probe"] == 1.0 and not transport.legacy_worker


def test_a_different_baked_configuration_is_reported_exactly_as_before(world):
    transport = world.connect()
    world.config = "d" * 64  # Redeployed with another configuration (same code).
    world.probes.clear()
    with pytest.raises(mc.ConnectionError) as caught:
        transport.check()
    assert caught.value.code == "WORKER_VERSION_MISMATCH" and caught.value.stage == "deploy_config"
    current = worker_compatibility_sha256()
    assert world.probes == [(current, CONFIG), (current, None), (current, CONFIG)]  # Combined, then the former two.


def test_a_legacy_worker_is_still_accepted_and_pinned(world):
    world.worker = LEGACY_WORKER_SHA256[0]
    transport = world.connect()
    assert transport.legacy_worker and transport.worker_sha256 == LEGACY_WORKER_SHA256[0]
    world.probes.clear()
    transport.check()  # Pinned to the legacy worker: the former single call, no configuration check.
    assert world.probes == [(LEGACY_WORKER_SHA256[0], None)]


@pytest.mark.parametrize("change, code", [("scope", "SCOPE_MISMATCH"), ("worker", "WORKER_VERSION_MISMATCH")])
def test_rejections_keep_their_codes(world, change, code):
    if change == "scope":
        world.scope = "0" * 64
    else:
        world.worker = "f" * 64
    with pytest.raises(mc.ConnectionError) as caught:
        world.connect()
    assert caught.value.code == code


def test_without_a_configuration_the_former_single_call_is_kept(world):
    world.connect(expected_config_sha256=None)
    assert world.probes == [(worker_compatibility_sha256(), None)]


@pytest.mark.parametrize("change, code", [
    ("workspace", "WORKSPACE_MISMATCH"), ("deployment", "DEPLOYMENT_CHANGED"), ("storage", "DEPLOYMENT_CHANGED"),
    ("scope_function", "DEPLOYMENT_CHANGED")])
def test_lookups_run_at_once_fail_in_the_former_order_and_gate_the_scope_call(world, change, code):
    transport = world.connect()
    world.probes.clear()
    world.identity = ("ap-1", 22)  # Also redeployed: a workspace mismatch must still win, as before.
    if change == "workspace":
        world.workspace = "other"
    elif change == "storage":
        world.identity = ("ap-1", 21)
        world.ids["vo-pc-c05-r03-v1-jobs"] = "vo-new"
    elif change == "scope_function":
        world.identity = ("ap-1", 21)
        world.ids["fu-check_connection_scope"] = "fu-new"
    with pytest.raises(mc.ConnectionError) as caught:
        transport.check()
    assert caught.value.code == code and world.probes == []  # Nothing reached the scope function.


def test_the_lookups_overlap(world):
    transport = world.connect()
    world.events.clear()
    began = time.perf_counter()
    transport.check()
    lookups = [at for name, at in world.events if name != "probe"]
    probe = next(at for name, at in world.events if name == "probe")
    # workspace, deployment, three storage handles and the scope function: started together, all before the probe.
    assert len(lookups) == 7 and max(lookups[:6]) - began < RPC and max(lookups[:6]) < probe
    assert transport.last_check_timing["lookups"] < 3 * RPC  # Former: six sequential round trips.


def test_submit_resolves_storage_and_worker_at_once_and_still_checks_the_binding(world):
    transport = world.connect()
    transport.binding["background_function_id"] = "fu-run_background"
    job = {"job_id": "0123456789abcdef", "attempt": 1, "input_sha256": "0" * 64, "modal_background": 1}

    class Upload:
        def __enter__(self):
            return SimpleNamespace(put_file=lambda *a: None)

        def __exit__(self, *exc):
            return False

    volume = world.handle("vo-pc-c05-r03-v1-jobs")
    world.sdk_volume = volume
    original = transport.resources

    def resources(*a, **k):
        function, vol, ledger = original(*a, **k)
        vol.batch_upload = lambda force: Upload()
        return function, vol, ledger

    transport.resources = resources
    handle = world.handle("fu-run_background")
    handle.spawn = lambda key: SimpleNamespace(object_id="fc-1")
    transport._sdk.Function = SimpleNamespace(from_name=lambda app, name, **kw: handle if name == "run_background"
                                              else world.handle(f"fu-{name}"))
    began = time.perf_counter()
    receipt = transport.submit_attempt(job, b"{}", b"")
    assert receipt["modal_call_id"] == "fc-1" and time.perf_counter() - began < 4 * RPC
    assert set(transport.last_submit_timing) == {"resolve", "claim", "upload", "spawn"}
    world.ids["di-pc-c05-r03-v1-attempts"] = "di-new"
    with pytest.raises(RemoteError, match="could not be confirmed"):
        transport.submit_attempt(dict(job, attempt=2), b"{}", b"")


def test_lookup_deployment_sends_both_requests_at_once_with_a_bound_app_id():
    from modal_proto import api_pb2

    calls = []

    class Stub:
        async def AppGetByDeploymentName(self, request, **kw):  # noqa: N802
            calls.append(("name", time.perf_counter()))
            await asyncio.sleep(0.1)
            return SimpleNamespace(app_id=self.app_id, environment_name=request.environment_name,
                                   lifecycle=SimpleNamespace(app_state=api_pb2.APP_STATE_DEPLOYED))

        async def AppDeploymentHistory(self, request, **kw):  # noqa: N802
            calls.append((request.app_id, time.perf_counter()))
            await asyncio.sleep(0.1)
            return SimpleNamespace(production_app_version={"ap-1": 21, "ap-2": 3}[request.app_id])

    client = SimpleNamespace(_stub=Stub())
    client._stub.app_id = "ap-1"
    assert mc.lookup_deployment(client, "app", "main") == ("ap-1", 21)  # Without a bound id: as before.
    assert calls[1][1] - calls[0][1] >= 0.09  # Two round trips, one after the other.
    calls.clear()
    began = time.perf_counter()
    assert mc.lookup_deployment(client, "app", "main", app_id="ap-1") == ("ap-1", 21)
    assert time.perf_counter() - began < 0.18 and abs(calls[0][1] - calls[1][1]) < 0.05  # One round trip.
    client._stub.app_id = "ap-2"  # The name now resolves to another app: its own history, never the bound one.
    assert mc.lookup_deployment(client, "app", "main", app_id="ap-1") == ("ap-2", 3)


def test_modal_synchronized_calls_run_concurrently_from_threads():
    """The check calls the SDK's synchronous API from worker threads; Modal runs them on its own event loop."""
    from concurrent.futures import ThreadPoolExecutor

    from modal._utils.async_utils import synchronize_api

    async def sleeper(seconds):
        await asyncio.sleep(seconds)
        return seconds

    blocking = synchronize_api(sleeper)
    began = time.perf_counter()
    with ThreadPoolExecutor(4) as pool:
        assert list(pool.map(blocking, [0.2] * 4)) == [0.2] * 4
    assert time.perf_counter() - began < 0.5  # Not 0.8 s.


def test_reconcile_only_and_scope_only_modes_never_use_the_combined_call(world):
    world.connect(reconcile_only=True)
    assert world.probes == [(None, None)]  # The former scope-only call.
    world.probes.clear()
    world.connect(expected_worker_sha256=None)
    assert world.probes == [(None, None)]
