"""Windowed replay of the v15 production Recovery pass (PERFORMANCE_OPTIMIZATION.md section 15). Offline, no GPU.

Real code paths: RecoveryMedia (initial pass -> eligibility/causes, retry pass with its retry loop), the fast
engine with carry, 120 s background windows, the fixed host gate (cap 4), 4 concurrent oversized downloads
with one decode at a time, and the Recovery ledger/policy. Synthetic: URLs (example hosts), the transport and
the model (FakeQwen). Inputs are aggregates of the v15 816-row job only (MEASURED from its retry checkpoint and
logs): rows per first-failure cause, host concentration, per-attempt seconds and the Recovery yield per cause.
The replay result is an ESTIMATE of wall time under those assumptions, not a production measurement.

    PYTHONPATH=src python verification/perf/recovery_replay.py [--scale 60] [--policy full adaptive]
"""

import argparse
import json
import random
import sys
import threading
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src"), str(ROOT)]

from product_classifier.engine_v2 import EngineConfig  # noqa: E402
from product_classifier.fast_v2 import FastClassificationEngine, FastConfig  # noqa: E402
from product_classifier.fast_v2.media import accelerate  # noqa: E402
from product_classifier.fast_v2.recovery import RecoveryLedger, recovery_order  # noqa: E402
from product_classifier.production_media import MediaAccessError, MediaResponseError  # noqa: E402
from product_classifier.production_recovery import DecodeLimit, RecoveryMedia  # noqa: E402
from tests.perf.fakes import FakeQwen, runtime  # noqa: E402

# v15 816-row job, Recovery pass (395 eligible rows). Row counts, hosts and yields MEASURED. Per-attempt seconds
# CALIBRATED from measured throughput, not from per-row media time (which includes slot/gate waiting):
# 192 streams finished by t=382 s with 4 concurrent downloads -> ~7 s download + ~0.8 s serialized decode;
# 320 timeout attempts (80 rows x 4, consistent with the 536 non-stream gate attempts) on one host with cap 4
# spanned 868 s -> ~10.9 s per attempt (the 10 s connect timeout); 5xx rows took 31.8 s = 30 s back-off + 4 x 0.45 s.
PROFILE = {
    "size": {"rows": 192, "ok": 165, "hosts": [85, 24, 19, 18, 11, 7, 6, 5, 4, 4, 3, 2, 1, 1, 1, 1],
             "seconds": 7.0, "decode": 0.8},
    "server": {"rows": 31, "ok": 0, "hosts": [31], "seconds": 0.45},
    "timeout": {"rows": 80, "ok": 0, "hosts": [80], "seconds": 10.9},
    "rewrite_denied": {"rows": 85, "ok": 0, "hosts": [85], "seconds": 0.1},
    "rewrite_ok": {"rows": 7, "ok": 7, "hosts": [7], "seconds": 1.1},
}
INFERENCE_SECONDS = 8.5  # v15 median per recovered row (batched).
WINDOW_SECONDS = 120


def build_rows():
    rows, kinds, k = [], [], 0
    for kind in ("size", "server", "timeout", "rewrite_denied", "rewrite_ok"):  # v15 Recovery order by cause.
        spec = PROFILE[kind]
        hosts = [f"{kind.replace('_', '-')}-{n}.example" for n in range(len(spec["hosts"]))]
        for host, share in zip(hosts, spec["hosts"]):
            for _ in range(share):
                scheme = "http" if kind.startswith("rewrite") else "https"
                rows.append({"provider": "", "title": f"fixture {k}", "product_type": "print", "size": "",
                             "thumbnail": "", "designs": f"{scheme}://{host}/{kind}/{k}.png"})
                kinds.append(kind)
                k += 1
    return rows, kinds


def png():
    import io

    from PIL import Image

    out = io.BytesIO()
    Image.new("RGB", (16, 16), (90, 30, 30)).save(out, "PNG")
    return out.getvalue()


def replay(policy, scale, seed=7):
    rows, kinds = build_rows()
    hosts = {urlpart(r["designs"]) for r in rows}
    rng = random.Random(seed)
    ok_rows = {kind: set(rng.sample([i for i, k in enumerate(kinds) if k == kind], PROFILE[kind]["ok"]))
               for kind in PROFILE}
    image = png()

    first = RecoveryMedia(tuple(hosts), sleep=lambda s: None)

    def initial_fetch(url):
        kind = url.split("/")[3]
        if kind == "size":
            raise MediaResponseError("too_large", "fixture")
        if kind == "server":
            raise MediaResponseError("server_unavailable", "fixture")
        if kind == "timeout":
            raise TimeoutError()
        raise MediaAccessError("fixture scheme")

    first.transport.fetch = initial_fetch
    import contextlib
    import io

    with contextlib.redirect_stdout(io.StringIO()):
        for index, item in enumerate(rows):
            first.load_row(index, dict(item))
    eligible = sorted(first.eligible)
    causes = {str(i): first.causes[i] for i in eligible}
    order = recovery_order(eligible, lambda i: (i not in first.oversized, i), causes, policy)

    sleep = lambda seconds: time.sleep(seconds / scale)  # noqa: E731
    media = RecoveryMedia(tuple(hosts), retry_sources=[first.eligible[i] for i in order],
                          large_sources=[first.oversized.get(i, ()) for i in order], source_indices=order,
                          sleep=sleep, seconds=1800 / scale, clock=time.monotonic)
    attempts, loads, lock = Counter(), Counter(), threading.Lock()

    def fetch(url):
        kind, index = url.split("/")[3], int(url.rsplit("/", 1)[1].split(".")[0])
        with lock:
            attempts[kind] += 1
        sleep(PROFILE[kind]["seconds"])
        if kind == "server":
            raise MediaResponseError("server_unavailable", "fixture")
        if kind == "timeout":
            raise TimeoutError()
        if index in ok_rows[kind]:
            return image, "image/png"
        raise MediaResponseError("access_denied", "fixture")

    media.transport.fetch = fetch
    accel = accelerate(media, host_limit=4, mode="fixed", dedup_bytes=0, large_downloads=4)
    decode = threading.Lock()

    def stream(url):
        index = int(url.rsplit("/", 1)[1].split(".")[0])
        with lock:
            attempts["size"] += 1
        with media.large_download_slot(url):
            sleep(PROFILE["size"]["seconds"] * (0.7 + 0.6 * ((index * 37) % 100) / 100))
        with decode:
            sleep(PROFILE["size"]["decode"])
            if index not in ok_rows["size"]:
                raise DecodeLimit("IMAGE_DECODE_PIXEL_LIMIT")
            from PIL import Image

            return [(Image.new("RGB", (16, 16)), 1)], False, 1

    media._stream_decode_once = stream
    media.ledger = RecoveryLedger(policy, causes)

    def load(index, item):
        with lock:
            loads[index] += 1
        return media.load_row(index, item)

    work = ROOT / ".replay" / policy
    if work.exists():
        import shutil

        shutil.rmtree(work)
    work.mkdir(parents=True)
    engine = FastClassificationEngine(work, load_row=load, config=EngineConfig(media_revision="sha"),
                                      runtime_factory=lambda _: runtime(FakeQwen(batched=True,
                                                                                 delay=INFERENCE_SECONDS / scale)),
                                      fast=FastConfig(batch_size=12, media_workers=12, classify_threads=24))
    retry_rows = [rows[i] for i in order]
    began, job, windows = time.perf_counter(), None, 0
    import io
    import contextlib

    with contextlib.redirect_stdout(io.StringIO()):
        while True:
            window = max(1, round(WINDOW_SECONDS / scale))
            job = engine.resume(job, max_seconds=window) if job else engine.start(retry_rows, max_seconds=window)
            windows += 1
            while engine.status(job)["state"] in ("STARTING", "RUNNING"):
                time.sleep(0.01)
            if engine.status(job)["state"] == "COMPLETED":
                break
    wall = (time.perf_counter() - began) * scale
    results = engine.results(job)
    indices = [r["row_index"] for r in results]
    recovered = sum(r["classification"] is not None for r in results)
    import shutil

    shutil.rmtree(work, ignore_errors=True)
    return {"policy": policy, "estimated_wall_seconds": round(wall), "windows": windows, "rows": len(results),
            "lost_or_duplicate_rows": len(order) - len(set(indices)) + (len(indices) - len(set(indices))),
            "max_loads_per_row": max(loads.values()), "recovered": recovered,
            "attempts_by_cause": dict(sorted(attempts.items())), "gate": {k: v for k, v in accel.stats()["host_gate"].items() if k != "limits"},
            "ledger": {k: v for k, v in media.ledger.summary().items() if k != "manual_retry"},
            "manual_retry_rows": len(media.ledger.summary()["manual_retry"])}


def urlpart(url):
    return url.split("/")[2]


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--scale", type=float, default=60.0, help="time compression factor")
    parser.add_argument("--policy", nargs="+", default=["full", "adaptive"])
    args = parser.parse_args()
    print(json.dumps([replay(name, args.scale) for name in args.policy], indent=1))
