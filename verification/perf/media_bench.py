"""Media-scheduling and first-pass benchmark bodies. Pure functions: runtime/hosts/rows are injected so the
logic is unit-testable offline. Used by modal_bench_media.py inside one ephemeral T4 container.

Same RecoveryMedia policies in every arm (retry delays, eligibility, host scope). Only scheduling differs.
"""

import contextlib
import io
import json
import re
import sqlite3
import time
from collections import Counter
from pathlib import Path
from threading import Event, Thread

from product_classifier.engine_v2 import EngineConfig
from product_classifier.fast_v2 import FastClassificationEngine, FastConfig
from product_classifier.fast_v2.media import accelerate
from product_classifier.production_recovery import RecoveryMedia, needs_media_recovery

ACTIVE = ("STARTING", "RUNNING")


def run_engine(root, rows, load_row, fast, runtime, sha, seconds, sampler=None):
    root.mkdir(parents=True, exist_ok=True)
    engine = FastClassificationEngine(root, load_row=load_row, config=EngineConfig(media_revision=sha),
                                      runtime_factory=lambda _c: runtime, fast=fast)
    stop, samples, began = Event(), [], time.perf_counter()
    monitor = Thread(target=sampler, args=(stop, samples, began), daemon=True) if sampler else None
    if monitor:
        monitor.start()
    try:
        job = engine.start(rows, max_seconds=seconds)
        while (state := engine.status(job))["state"] in ACTIVE:
            time.sleep(0.05)
    finally:
        stop.set()
        if monitor:
            monitor.join()
    wall = time.perf_counter() - began
    perf = {}
    with contextlib.suppress(OSError, ValueError):
        perf = json.loads((engine.root / job / "perf.json").read_text())
    sums = {}
    with sqlite3.connect(engine.root / job / "job.sqlite3") as db:
        sums = dict(zip(("media", "features", "inference"), db.execute(
            "SELECT COALESCE(SUM(media_seconds),0),COALESCE(SUM(features_seconds),0),COALESCE(SUM(inference_seconds),0)"
            " FROM results").fetchone()))
    return {"state": state["state"], "processed": state["processed"], "wall_seconds": wall, "thread_seconds": sums,
            "perf": perf, "results": engine.results(job), "gpu_samples": samples}


def _codes(text):
    found = Counter()
    for match in re.finditer(r"RECOVERY_MEDIA (\{.*?\})(?=RECOVERY_MEDIA|\n|$)", text):
        with contextlib.suppress(ValueError):
            for code in json.loads(match.group(1))["codes"]:
                found[code] += 1
    return dict(found)


def media_arm(name, rows, hosts, runtime, sha, work, *, media_workers, adaptive, first_pass, batch_size=12,
              host_limit=6, normal_seconds=150, retry_seconds=360, sampler=None, gate_mode="adaptive", dedup_bytes=128 * 1024 * 1024):
    """Initial pass, then the Recovery pass over the same eligibility rule the worker uses."""
    fast = FastConfig(batch_size=batch_size, media_workers=media_workers, host_limit=host_limit,
                      first_pass_tokens=first_pass)
    out, log = {"name": name, "config": {"media_workers": media_workers, "gate": gate_mode if adaptive else None,
                                          "host_limit": host_limit if adaptive else None,
                                          "first_pass_tokens": first_pass, "batch_size": batch_size}}, io.StringIO()
    with contextlib.redirect_stdout(log):
        media = RecoveryMedia(hosts)
        accel = accelerate(media, host_limit=host_limit, mode=gate_mode, dedup_bytes=dedup_bytes) if adaptive else None
        phase1 = run_engine(work / name / "normal", rows, media.load_row, fast, runtime, sha, normal_seconds, sampler)
        eligible = sorted(r["row_index"] for r in phase1["results"]
                          if needs_media_recovery(r) and r["row_index"] in media.eligible)
        out["phase1"] = {k: v for k, v in phase1.items() if k not in ("results", "gpu_samples")}
        out["phase1"]["media_stats"] = accel.stats() if accel else None
        final = {r["row_index"]: r for r in phase1["results"]}
        out["eligible"] = len(eligible)
        if eligible and phase1["state"] == "COMPLETED":
            retry_media = RecoveryMedia(hosts, retry_sources=[media.eligible[i] for i in eligible],
                                        large_sources=[media.oversized.get(i, ()) for i in eligible],
                                        source_indices=eligible)
            accel2 = (accelerate(retry_media, host_limit=host_limit, mode=gate_mode, dedup_bytes=dedup_bytes)
                      if adaptive else None)
            sub = [rows[i] for i in eligible]
            phase2 = run_engine(work / name / "retry", sub, retry_media.load_row, fast, runtime, sha,
                                retry_seconds, sampler)
            out["phase2"] = {k: v for k, v in phase2.items() if k not in ("results", "gpu_samples")}
            out["phase2"]["media_stats"] = accel2.stats() if accel2 else None
            recovered = 0
            for r in phase2["results"]:
                original = eligible[r["row_index"]]
                if r["status"] == "completed":
                    recovered += 1
                    final[original] = dict(r, row_index=original)
            out["recovered"] = recovered
            out["phase2"]["gpu_samples"] = phase2["gpu_samples"]
        out["phase1"]["gpu_samples"] = phase1["gpu_samples"]
    out["media_codes"] = _codes(log.getvalue())
    out["final"] = [{"row_index": i, "status": final[i]["status"], "classification": final[i]["classification"],
                     "errors": final[i]["errors"]} for i in sorted(final)]
    out["counts"] = dict(Counter((r["status"], r["classification"]) for r in out["final"]).most_common())
    out["counts"] = {f"{k[0]}/{k[1]}": v for k, v in Counter((r["status"], r["classification"]) for r in out["final"]).items()}
    out["failure_reasons"] = dict(Counter(e for r in out["final"] if r["status"] != "completed" for e in r["errors"]))
    out["total_wall_seconds"] = sum(out[p]["wall_seconds"] for p in ("phase1", "phase2") if p in out)
    return out


def token_arm(name, rows, loaded, runtime, sha, work, *, first_pass, batch_size=12, sampler=None):
    """Identical, pre-fetched media for every arm: only the generation strategy differs."""
    from product_classifier.fast_v2.batching import TOKEN_STATS, reset_token_stats

    reset_token_stats()
    fast = FastConfig(batch_size=batch_size, first_pass_tokens=first_pass, media_workers=4)
    run = run_engine(work / name, rows, lambda i, _r: loaded[i], fast, runtime, sha, 300, sampler)
    results = run.pop("results")
    run.pop("gpu_samples", None)
    return dict(run, name=name, first_pass_tokens=first_pass, tokens=dict(TOKEN_STATS),
                final=[{"row_index": r["row_index"], "status": r["status"], "classification": r["classification"],
                        "errors": r["errors"]} for r in results])
