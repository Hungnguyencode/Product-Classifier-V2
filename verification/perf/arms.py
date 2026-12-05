"""Reproducible four-arm benchmark: original V2, optimized V2, CV-only, Hybrid.

Every arm runs in a fresh process on the same frozen snapshot, media bytes, models, package pins and a COLD cache.
Nothing here downloads weights; use ``python -m verification.c04.benchmark provision-models`` first (needs approval).
Real GPU numbers exist only after an operator runs this on a T4. See PERFORMANCE_OPTIMIZATION.md.
"""

import argparse
import hashlib
import json
import subprocess
import sys
import time
from pathlib import Path
from threading import Event, Thread

from product_classifier.engine_v2 import ClassificationEngine, EngineConfig
from product_classifier.fast_v2 import FastClassificationEngine, FastConfig, RouterConfig
from product_classifier.fast_v2.cache import DedupFetcher
from product_classifier.media import MediaLoader
from product_classifier.config import V1Config
from product_classifier.runtime_v2 import Runtime
from verification.perf.metrics import cost_report, fallback_rate, gpu_summary, load_truth, score

ARMS = ("v2", "fast", "cv-only", "hybrid")


class AbstainWorker:
    """CV-only arm: no language model. Every artwork it cannot decide by rule becomes an uncovered row."""

    oom_error = MemoryError

    def generate(self, *_args, **_kwargs):
        raise RuntimeError("CV-only arm has no Qwen")

    def empty_cache(self):
        pass


def router_config(path):
    if path is None:
        raise ValueError("cv-only and hybrid need --router-calibration (a validated, PO-approved record)")
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return RouterConfig(mode="active", calibration=data["calibration"], **data.get("thresholds", {}))


def run_arm(arm, rows, fetch, runtime_factory, work, *, dataset_sha, batch_size=8, calibration=None,
            sample_gpu=None, fast_options=None, cache_path=None):
    """Run one arm and return its raw measurements. ``runtime_factory`` and ``fetch`` are injected."""
    media = MediaLoader(V1Config())
    dedup = DedupFetcher(fetch) if arm != "v2" else None
    media.fetch_bytes = dedup or fetch
    config = EngineConfig(media_revision=dataset_sha)
    if arm == "v2":
        engine = ClassificationEngine(work / "v2", load_row=media.load_row, runtime_factory=runtime_factory, config=config)
    else:
        router = router_config(calibration) if arm in ("cv-only", "hybrid") else RouterConfig()
        options = {"batch_size": batch_size, "router": router, **(fast_options or {})}
        fast = FastConfig(persistent_cache_path=str(cache_path or work / arm / "features.sqlite3"), **options)
        engine = FastClassificationEngine(work / arm, load_row=media.load_row, config=config, fast=fast,
                                          runtime_factory=runtime_factory)
    stop, samples = Event(), []
    start = time.perf_counter()
    monitor = Thread(target=sample_gpu, args=(stop, samples, start), daemon=True) if sample_gpu else None
    if monitor:
        monitor.start()
    try:
        job = engine.start(rows)
        while (state := engine.status(job))["state"] in ("STARTING", "RUNNING"):
            time.sleep(0.05)
        seconds = time.perf_counter() - start
    finally:
        stop.set()
        if monitor:
            monitor.join()
    if state["state"] != "COMPLETED":
        raise RuntimeError(f"{arm} job ended {state['state']}")
    results = engine.results(job)
    perf = json.loads((engine.root / job / "perf.json").read_text()) if arm != "v2" else {}
    return {"arm": arm, "rows": results, "seconds": seconds, "worker_seconds": state["elapsed_seconds"],
            "setup_seconds": state["setup_seconds"], "rows_per_hour": len(results) * 3600 / seconds,
            "stage_seconds": state["timings"], "perf": perf,
            "url_dedup": dedup.stats() if dedup else None, "gpu": gpu_summary(samples),
            "qwen_fallback_rate": fallback_rate(perf.get("router")) if arm != "cv-only" else 0.0}


def finalize(report, truth, usd_per_hour):
    report["cost"] = cost_report(report["worker_seconds"], len(report["rows"]), usd_per_hour)
    report["quality"] = score(report["rows"], truth, "test") if truth else "BLOCKED: no human-verified truth supplied"
    return report


def _arm_process(args):
    import base64

    import torch
    from verification.c04.benchmark import gpu_samples, initialize_cuda_stats
    from verification.g1b.verify import snapshot_fetch
    from product_classifier.evidence import CLIPAdapter  # noqa: F401  (ensures helper stack imports early)
    from product_classifier.runtime_v2 import MODEL_REVISIONS, RuntimeConfig, load_helpers, load_runtime

    data = args.snapshot.read_bytes()
    sha = hashlib.sha256(data).hexdigest()
    if sha != args.expected_sha:
        raise ValueError("Snapshot changed between arms")
    frozen = json.loads(data)
    fetch = snapshot_fetch({k: (base64.b64decode(raw, validate=True), mime) for k, (raw, mime) in frozen["assets"].items()})
    runtime_config = RuntimeConfig(str(args.model_dir), (0,), allow_single_fallback=False)
    initialize_cuda_stats(torch, (0,))
    if args.arm == "cv-only":
        def factory(config):
            return Runtime((AbstainWorker(),), load_helpers(config, torch), (0,))
    else:
        def factory(config):
            return load_runtime(config)
    report = run_arm(args.arm, frozen["rows"], fetch, lambda _c: factory(runtime_config), args.work, dataset_sha=sha,
                     batch_size=args.batch_size, calibration=args.router_calibration, sample_gpu=gpu_samples)
    report.update(input_sha256=sha, model_revisions=MODEL_REVISIONS, platform={"torch": torch.__version__,
                  "cuda": torch.version.cuda, "gpu": torch.cuda.get_device_name(0)},
                  vram_peak_bytes={"allocated": torch.cuda.max_memory_allocated(0),
                                   "reserved": torch.cuda.max_memory_reserved(0)})
    return finalize(report, load_truth(args.truth) if args.truth else None, args.usd_per_hour)


def agreement(base, other):
    """Fraction of rows with the same status and label, plus the failed-row counts of both arms."""
    first, second = {r["row_index"]: r for r in base["rows"]}, {r["row_index"]: r for r in other["rows"]}
    same = sum(first[i]["status"] == second[i]["status"] and first[i]["classification"] == second[i]["classification"]
               for i in first if i in second)
    failed = lambda rows: sum(r["status"] == "failed" for r in rows)
    return {"agreement": same / len(first), "failed_base": failed(base["rows"]), "failed_other": failed(other["rows"])}


def compare(args):
    worst_case = len(args.arms) * args.arm_timeout_minutes / 60 * args.usd_per_hour
    if worst_case > args.budget_usd:  # Refuse before spending anything.
        raise SystemExit(f"Worst case ${worst_case:.2f} (arms x timeout x rate) exceeds the ${args.budget_usd:.2f} budget")
    args.work.mkdir(parents=True, exist_ok=False)
    sha = hashlib.sha256(args.snapshot.read_bytes()).hexdigest()
    reports, spent, stop = {}, 0.0, None
    for arm in args.arms:
        target = args.work / arm
        target.mkdir()
        command = [sys.executable, "-m", "verification.perf.arms", "_arm", arm, str(args.snapshot.resolve()),
                   str(target.resolve()), str(args.model_dir.resolve()), sha, "--usd-per-hour", str(args.usd_per_hour),
                   "--batch-size", str(args.batch_size)]
        for flag, value in (("--truth", args.truth), ("--router-calibration", args.router_calibration)):
            if value:
                command += [flag, str(value.resolve())]
        began = time.perf_counter()
        try:
            subprocess.run(command, check=False, timeout=args.arm_timeout_minutes * 60)
        except subprocess.TimeoutExpired:
            (target / "arm.json").unlink(missing_ok=True)
            reports[arm] = {"arm": arm, "status": "TIMEOUT"}
        else:
            path = target / "arm.json"
            reports[arm] = json.loads(path.read_text()) if path.exists() else {"arm": arm, "status": "MISSING_ARM_REPORT"}
        spent += (time.perf_counter() - began) / 3600 * args.usd_per_hour
        if "seconds" not in reports[arm]:
            stop = f"STOP: {arm} did not complete ({reports[arm].get('status')})"
            break
        if spent > args.budget_usd:
            stop = f"STOP: estimated spend ${spent:.2f} exceeded the ${args.budget_usd:.2f} budget"
            break
    base = reports.get("v2", {})
    for report in reports.values():
        if "seconds" in report and "seconds" in base:
            report["speedup_vs_v2"] = base["seconds"] / report["seconds"]
            report["cost_reduction_vs_v2"] = 1 - report["cost"]["usd_total"] / base["cost"]["usd_total"]
    if len(reports) == len(args.arms) and "v2" in reports and "fast" in reports and not stop:
        gate = agreement(reports["v2"], reports["fast"])
        reports["fast"]["agreement_vs_v2"] = gate
        if gate["failed_other"] > gate["failed_base"]:
            stop = "FLAG: fast produced more failed rows than v2; do not enable"
    ready = all("seconds" in r and r.get("input_sha256") == sha and r.get("platform") == base.get("platform")
                and r.get("model_revisions") == base.get("model_revisions") for r in reports.values())
    (args.work / "comparison.json").write_text(json.dumps({"input_sha256": sha, "comparison_ready": ready,
                                                           "estimated_spend_usd": spent, "stop": stop,
                                                           "arms": reports}, indent=1), encoding="utf-8")
    return ready


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    sub = cli.add_subparsers(dest="command", required=True)
    for name in ("run", "_arm"):
        command = sub.add_parser(name)
        if name == "_arm":
            command.add_argument("arm", choices=ARMS)
        else:
            command.add_argument("--arms", nargs="+", choices=ARMS, default=list(ARMS))
        command.add_argument("snapshot", type=Path)
        command.add_argument("work", type=Path)
        command.add_argument("model_dir", type=Path)
        if name == "_arm":
            command.add_argument("expected_sha")
        command.add_argument("--truth", type=Path, help="CSV row_index,label,split (human-verified)")
        command.add_argument("--router-calibration", type=Path)
        command.add_argument("--usd-per-hour", type=float, required=True)
        command.add_argument("--batch-size", type=int, default=8)
        if name == "run":
            command.add_argument("--budget-usd", type=float, required=True)
            command.add_argument("--arm-timeout-minutes", type=float, required=True)
    args = cli.parse_args(argv)
    if args.command == "run":
        if not compare(args):
            cli.exit(1, "Benchmark incomplete or stopped. Inspect comparison.json (stop field).\n")
        return 0
    try:
        report = _arm_process(args)
    except Exception as exc:
        import traceback

        report = {"arm": args.arm, "status": "failed", "error_type": type(exc).__name__, "error_message": str(exc),
                  "traceback": traceback.format_exc()}
    (args.work / "arm.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
