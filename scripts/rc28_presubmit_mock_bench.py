"""RC.28 research, $0: time the Desktop's pre-spawn path (Connect check + submit) against a latency-injecting fake
Modal SDK. No network, no Modal call, no customer data.

    python scripts/rc28_presubmit_mock_bench.py [SOURCE_DIR] [--rpc 0.5] [--probe 4.6] [--scale 0.1]

SOURCE_DIR is the ``src`` folder of the code to time (default: this checkout), so a ``git worktree`` or an exported
older commit can be compared with the same fake. Every Modal control-plane round trip (TokenInfoGet,
AppGetByDeploymentName, AppDeploymentHistory, each hydrate, Dict.put, the upload commit and block upload, spawn)
sleeps ``--rpc`` seconds and every call to the single-use scope container sleeps ``--probe`` seconds, both multiplied
by ``--scale`` while running and divided back in the report. Defaults are calibrated on the RC.28 phase-2 staging runs:
spawn RPC 0.51-0.54 s from the Desktop; a submit with two scope probes took 17.0-21.1 s and with one probe 13.1 s.
Prints one JSON line per measured operation, with the number of round trips and probe calls.
"""
import argparse
import asyncio
import json
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

parser = argparse.ArgumentParser()
parser.add_argument("source", nargs="?", default=str(Path(__file__).resolve().parents[1] / "src"))
parser.add_argument("--rpc", type=float, default=0.5)
parser.add_argument("--probe", type=float, default=4.6)
parser.add_argument("--scale", type=float, default=0.1)
parser.add_argument("--repeat", type=int, default=3)
args = parser.parse_args()
sys.path.insert(0, args.source)

from modal_proto import api_pb2  # noqa: E402

from product_classifier import modal_connection as mc  # noqa: E402
from product_classifier import modal_onboarding as mo  # noqa: E402
from product_classifier.production import worker_compatibility_candidates, worker_compatibility_sha256  # noqa: E402

RPC, PROBE = args.rpc * args.scale, args.probe * args.scale
CONFIG = "c" * 64
COUNT = {"rpc": 0, "probe": 0}
LOCK = threading.Lock()


def rpc(seconds=None):
    with LOCK:
        COUNT["rpc"] += 1
    time.sleep(RPC if seconds is None else seconds)


async def arpc():
    with LOCK:
        COUNT["rpc"] += 1
    await asyncio.sleep(RPC)


class Stub:
    async def TokenInfoGet(self, request, **kw):  # noqa: N802
        await arpc()
        return SimpleNamespace(workspace_name="ws")

    async def AppGetByDeploymentName(self, request, **kw):  # noqa: N802
        await arpc()
        return SimpleNamespace(app_id="ap-1", environment_name=request.environment_name,
                               lifecycle=SimpleNamespace(app_state=api_pb2.APP_STATE_DEPLOYED))

    async def AppDeploymentHistory(self, request, **kw):  # noqa: N802
        await arpc()
        return SimpleNamespace(production_app_version=21)


class Handle:
    def __init__(self, object_id, scope=None):
        self.object_id, self.scope = object_id, scope

    def hydrate(self):
        rpc()

    def remote(self, scope, worker=None, bundle=None, config=None):  # check_connection_scope semantics.
        with LOCK:
            COUNT["probe"] += 1
        time.sleep(PROBE)
        if scope != self.scope:
            return False
        if worker is None:
            return bundle is None and config is None
        return worker == worker_compatibility_sha256() and config in (None, CONFIG)

    def put(self, key, value, *, skip_if_exists=False):
        rpc()
        return True

    def batch_upload(self, *, force):
        class Batch:
            def __enter__(self):
                return SimpleNamespace(put_file=lambda *a: None)

            def __exit__(self, *exc):
                rpc()  # Put-files request (missing blocks).
                rpc()  # Block upload and commit.
                return False

        return Batch()

    def spawn(self, key):
        rpc()
        return SimpleNamespace(object_id="fc-1")


def sdk(scope):
    def function(app, name, **kw):
        return Handle(f"fu-{name}", scope)

    return SimpleNamespace(
        Client=SimpleNamespace(from_credentials=lambda *a: SimpleNamespace(_stub=Stub(), close=lambda: None)),
        Function=SimpleNamespace(from_name=function),
        Volume=SimpleNamespace(from_name=lambda name, **kw: Handle(f"vo-{name}")),
        Dict=SimpleNamespace(from_name=lambda name, **kw: Handle(f"di-{name}")))


def measured(name, action):
    COUNT.update(rpc=0, probe=0)
    began = time.perf_counter()
    result = action()
    seconds = (time.perf_counter() - began) / args.scale
    print(json.dumps({"operation": name, "seconds": round(seconds, 2), "round_trips": COUNT["rpc"],
                      "probes": COUNT["probe"]}), flush=True)
    return result, seconds


scope = mo.build_profile_scope(modal_app="pc-c05-r03-v1", modal_environment="main", written_approval="audit-" + "a" * 32,
                               data_approval="audit-" + "a" * 32, media_hosts=["images.example.invalid"],
                               provider_permitted=True)
profile = mc.Profile(id="p", workspace="ws", expires_at=datetime.now(timezone.utc) + timedelta(days=1), config=scope)
fake = sdk(mc.scope_sha(scope))
totals = []
for _ in range(args.repeat):
    mc.WORKER_HINTS.clear()
    transport, _ = measured("connect", lambda: mc.connect(
        profile, ("ak", "secret"), sdk=fake, workspace_lookup=mc.lookup_workspace,
        deployment_lookup=mc.lookup_deployment, expected_worker_sha256=worker_compatibility_candidates(),
        expected_config_sha256=CONFIG))
    transport.binding["background_function_id"] = "fu-run_background"
    _, check = measured("submit_check", transport.check)
    job = {"job_id": "0123456789abcdef", "attempt": 1, "input_sha256": "0" * 64, "modal_background": 1}
    _, submit = measured("submit_attempt", lambda: transport.submit_attempt(job, b"{}", b""))
    totals.append(check + submit)
print(json.dumps({"operation": "submit_to_spawn", "seconds": sorted(totals), "rpc": args.rpc, "probe": args.probe,
                  "source": Path(args.source).resolve().parent.name}))
