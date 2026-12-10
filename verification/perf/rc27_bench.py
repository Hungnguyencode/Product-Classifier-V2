"""RC.26 vs RC.27 policy A/B on one L4 container with a hard cost ceiling. Starts a paid Modal GPU: needs approval.

One single-use container runs ``rc26 -> rc27 -> rc26b`` on the same frozen snapshot, weights, batch and precision,
after a full-batch warm-up with both prompts. The two RC.26 arms bracket RC.27 so order effects and noise show.
RC.26 runs with its own prompt and therefore without the forced JSON start of the packaged policy. Media is sent in
small chunks, one asset in memory at a time; raw outputs stay in WORK_DIR, outside the repository.

Cost ceiling: the container can live at most ``startup + timeout`` seconds (enforced by Modal and again by this
client, which cancels and terminates), at a price bounded by the CPU/memory hard limits of the function. That
worst case plus a fixed overhead is written to ``spend.json`` BEFORE the call and must fit in the budget, and the
charges of earlier runs (``--prior-usd``) plus the worst case must fit the total cap.

    python -m verification.perf.rc27_bench SNAPSHOT.json WORK_DIR --prior-usd BILLED [--yes]
"""

import argparse
import ast
import hashlib
import json
import os
import subprocess
import time
from collections import Counter
from pathlib import Path

from verification.perf.bench_io import send_media, stream_snapshot
from verification.perf.metrics import score

MAX_BUDGET_USD, TOTAL_CAP_USD = 0.25, 0.72  # This run; all RC.27 runs (the $0.82 cap keeps $0.10 for a deploy test).
# `modal billing rates`, 2026-12-10, USD per hour. Re-check before another run.
GPU_L4, CPU_CORE, GIB = 0.74, 0.0473, 0.008
CPU_LIMIT, MEMORY_LIMIT_GIB = 4, 24  # Must equal modal_bench_app.CPU_CORES / MEMORY_MIB.
MAX_USD_PER_HOUR = GPU_L4 + CPU_LIMIT * CPU_CORE + MEMORY_LIMIT_GIB * GIB
OVERHEAD_USD = 0.015  # Image dependencies are already built; egress billed $0.0001 per run.
STARTUP_SECONDS, TIMEOUT_MINUTES, WARMUP_ROWS = 90, 11, 24
RC26_REF = "v0.4.0-rc.26"
POLICIES = {"rc26": "775a6ae0eaa48b97b9db948eadc6e30d745e587637b413fbd1716e53690a506e",
            "rc27": "5c304bc3f1b97572aff76aaf31d5ee4799cee6e08570a7470d0ed9e2582af0d8"}
ARM = {"kind": "fast", "batch_size": 12, "classify_threads": 24, "precision": "bf16"}  # As in release profile l4-v19.
# arms.py does not read PC_FAST_MEDIA_WORKERS, so every arm decodes with the engine default of 4 (not 12): fair
# for the A/B, but not production throughput. 12 large RGBA decodes at once could also exhaust the memory limit.
ORDER = (("rc26", "rc26"), ("rc27", "rc27"), ("rc26b", "rc26"))  # (arm name, policy)


def prompt_at(name):
    """The exact SYSTEM_PROMPT of a policy, verified by hash."""
    path = "src/product_classifier/policy_v2.py"
    source = (subprocess.check_output(["git", "show", f"{RC26_REF}:{path}"]).decode("utf-8") if name == "rc26"
              else Path(path).read_text(encoding="utf-8"))
    prompt = next(ast.literal_eval(node.value) for node in ast.parse(source).body
                  if isinstance(node, ast.Assign) and node.targets[0].id == "SYSTEM_PROMPT")
    if hashlib.sha256(prompt.encode()).hexdigest() != POLICIES[name]:
        raise SystemExit(f"Prompt of {name} does not match its pinned hash")
    return prompt


def _write(path, data):
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, indent=1), encoding="utf-8")
    os.replace(temporary, path)


def worst_case_usd(startup_seconds, timeout_minutes, usd_per_hour=MAX_USD_PER_HOUR):
    return (startup_seconds + timeout_minutes * 60) / 3600 * usd_per_hour + OVERHEAD_USD


def guarded_run(work, call, *, budget_usd, startup_seconds=STARTUP_SECONDS, timeout_minutes=TIMEOUT_MINUTES,
                clock=time.monotonic):
    """``call(seconds, save)`` runs the remote job, giving up after ``seconds``; ``save(item)`` keeps a finished arm.

    Refuses to start unless the worst case fits in what is left of the budget."""
    if not 0 < budget_usd <= MAX_BUDGET_USD:
        raise ValueError(f"Budget must be in (0, {MAX_BUDGET_USD}] USD")
    if startup_seconds < 1 or timeout_minutes < 1:
        raise ValueError("Startup and timeout must be positive")
    work.mkdir(parents=True, exist_ok=True)
    ledger_path = work / "spend.json"
    ledger = json.loads(ledger_path.read_text(encoding="utf-8")) if ledger_path.exists() else []
    spent = sum(entry["usd"] for entry in ledger)
    worst = worst_case_usd(startup_seconds, timeout_minutes)
    if spent + worst > budget_usd:
        raise SystemExit(f"STOP: ${spent:.2f} already charged; worst case ${worst:.2f} exceeds ${budget_usd:.2f}")
    entry = {"usd": worst, "state": "reserved", "started_unix": time.time()}
    ledger.append(entry)
    _write(ledger_path, ledger)
    began, result = clock(), None
    try:
        result = call(startup_seconds + timeout_minutes * 60,
                      lambda item: _write(work / f"arm-{item['name']}.json", item))
    finally:
        used = (clock() - began) / 3600 * MAX_USD_PER_HOUR + OVERHEAD_USD  # Upper bound: upload and build included.
        entry.update(usd=min(worst, used), seconds=clock() - began, state="done" if result is not None else "failed")
        _write(ledger_path, ledger)
    if result is not None:
        _write(work / "result.json", result)
    return result


def load_arms(work):
    return {name: json.loads((work / f"arm-{name}.json").read_text(encoding="utf-8"))
            for name, _ in ORDER if (work / f"arm-{name}.json").exists()}


def _quality(rows, truth):
    ids = {index: (label, "test") for index, label in truth.items()}
    scored = score(rows, ids, "test")
    by = {row["row_index"]: row for row in rows}
    flagged = Counter()
    for index, label in truth.items():
        row = by[index]
        if row["status"] == "completed":
            flagged[(bool(row["needs_review"]), row["classification"] == label)] += 1
    wrong = flagged[(True, False)] + flagged[(False, False)]
    return {"labelled": len(truth), "coverage": scored["coverage"], "confusion_actual->predicted": scored["confusion"],
            "uncovered": scored["uncovered"], "PER": scored["per"]["PER"], "FIX": scored["per"]["FIX"],
            "macro_f1": scored["macro_f1"], "accuracy": scored["accuracy"],
            "review": {"flagged": flagged[(True, False)] + flagged[(True, True)], "errors": wrong,
                       "errors_flagged": flagged[(True, False)], "correct_flagged": flagged[(True, True)]}}


def _compare(old, new, truth):
    """Paired view of two arms. A regression is a row the old arm had right and the new one has not."""
    old_by, new_by = ({row["row_index"]: row for row in rows} for rows in (old, new))
    changed = Counter(f"{old_by[i]['classification']}->{new_by[i]['classification']}" for i in old_by
                      if old_by[i]["classification"] != new_by[i]["classification"])
    pairs = Counter((old_by[i]["classification"] == label, new_by[i]["classification"] == label, label)
                    for i, label in truth.items())
    return {"changed_labels": sum(changed.values()), "transitions": dict(changed),
            "regressions": {label: pairs[(True, False, label)] for label in ("PER", "FIX")},
            "fixed": {label: pairs[(False, True, label)] for label in ("PER", "FIX")}}


def _outputs(records):
    """Aggregates of the raw outputs (no text)."""
    from product_classifier.policy_v2 import parse_assessment

    tokens = sorted(r["output_tokens"] for r in records)
    return {"records": len(records), "invalid": sum(parse_assessment(r["raw"]) is None for r in records),
            "starting_with_forced_json": sum(r["raw"].startswith('{"classification":"') for r in records),
            "stop_reasons": dict(Counter(r["stop"] for r in records)),
            "output_tokens_median": tokens[len(tokens) // 2], "output_tokens_max": tokens[-1]}


def summarize(items, truth=None, strata=None):
    """Aggregates only: no row text leaves this function. ``truth``: sample position -> human PER/FIX label."""
    summary, rows = {"arms": {}}, {}
    for name, item in items.items():
        report = item["report"]
        rows[name] = report["rows"]
        labels = [row["classification"] for row in report["rows"]]
        tokens, batching = report.get("tokens") or {}, (report.get("perf") or {}).get("batching") or [{}]
        timeline = [batch for worker in batching for batch in worker.get("timeline", [])]
        samples = max(tokens.get("samples", 0), 1)
        arm = {
            "rows": len(labels), "PER": labels.count("PER"), "FIX": labels.count("FIX"), "FAILED": labels.count(None),
            "needs_review": sum(row["needs_review"] for row in report["rows"]),
            "prompt_sha256": report.get("prompt_sha256"), "seconds": report["seconds"],
            "rows_per_hour": report.get("rows_per_hour"), "seconds_per_20_rows": report["seconds"] * 20 / len(labels),
            "gpu": report.get("gpu"), "stage_seconds": report.get("stage_seconds"),
            "qwen_calls": tokens.get("samples"), "input_tokens": tokens.get("prompt_tokens"),
            "input_tokens_per_call": tokens.get("prompt_tokens", 0) / samples,
            "output_tokens": tokens.get("generated_tokens"),
            "output_tokens_per_call": tokens.get("generated_tokens", 0) / samples,
            "padded_input_tokens": tokens.get("padded_prompt_tokens"), "batches": len(timeline),
            "gpu_busy_seconds": (report.get("perf") or {}).get("qwen_gpu_busy_seconds"),
            "batch_latency_median": sorted(b["seconds"] for b in timeline)[len(timeline) // 2] if timeline else None,
            "rows_with_invalid_output": sum("QWEN_INVALID_OUTPUT" in row.get("errors", []) for row in report["rows"]),
            "response_prefix": report.get("response_prefix"), "peak_rss_mib": report.get("peak_rss_mib"),
            "vram_peak_bytes": report.get("vram_peak_bytes"),
        }
        if report.get("records"):
            arm["outputs"] = _outputs(report["records"])
        if truth:
            arm["human"] = _quality(report["rows"], truth)
            if strata:
                arm["human_by_stratum"] = {
                    stratum: f"{sum(report['rows'][i]['classification'] == truth[i] for i in ids)}/{len(ids)}"
                    for stratum in sorted(set(strata.values()))
                    if (ids := [i for i in truth if strata[i] == stratum])}
        summary["arms"][name] = arm
    if "rc26" in rows and "rc27" in rows:
        summary["rc26_to_rc27"] = _compare(rows["rc26"], rows["rc27"], truth or {})
    if "rc26" in rows and "rc26b" in rows:
        summary["rc26_repeat"] = _compare(rows["rc26"], rows["rc26b"], truth or {})
    return summary


def read_truth(folder):
    """Human labels and strata written beside the snapshot by rc27_sample (empty when absent)."""
    import csv

    truth_path, strata_path = folder / "truth.csv", folder / "strata.json"
    truth = {}
    if truth_path.exists():
        with truth_path.open(newline="", encoding="utf-8") as stream:
            truth = {int(line["row_index"]): line["label"] for line in csv.DictReader(stream)}
    strata = ({int(k): v for k, v in json.loads(strata_path.read_text(encoding="utf-8")).items()}
              if strata_path.exists() else None)
    return truth, strata


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    cli.add_argument("snapshot", type=Path)
    cli.add_argument("work", type=Path)
    cli.add_argument("--budget-usd", type=float, default=MAX_BUDGET_USD)
    cli.add_argument("--prior-usd", type=float, required=True, help="billed so far for the earlier RC.27 runs")
    cli.add_argument("--yes", action="store_true", help="confirm that spending on a Modal GPU is approved")
    args = cli.parse_args(argv)
    if args.work.resolve().is_relative_to(Path(__file__).resolve().parents[2]):
        raise SystemExit("Raw outputs contain customer data: WORK_DIR must be outside the repository")
    worst = worst_case_usd(STARTUP_SECONDS, TIMEOUT_MINUTES)
    if args.prior_usd < 0 or args.prior_usd + worst > TOTAL_CAP_USD:
        raise SystemExit(f"STOP: earlier ${args.prior_usd:.3f} + worst case ${worst:.3f} exceeds ${TOTAL_CAP_USD}")
    for name in ("PC_MODAL_APP", "PC_MODAL_ENVIRONMENT"):
        if not os.environ.get(name):
            raise SystemExit(f"Set {name} to the app/environment that already holds the weights Volume")
    prompts = {policy: prompt_at(policy) for policy in POLICIES}
    arms = [dict(ARM, name=name, system_prompt=prompts[policy]) for name, policy in ORDER]
    if not args.yes:
        raise SystemExit(f"Dry run: {len(arms)} arms in one container, worst case ${worst:.3f} (cap "
                         f"${args.budget_usd:.2f}); total at most ${args.prior_usd + worst:.3f} of ${TOTAL_CAP_USD}. "
                         "Add --yes only after approval.")

    from product_classifier.deploy_profiles import apply_profile, resolve_profile

    apply_profile(os.environ, resolve_profile(os.environ, requested="l4-v19"))
    os.environ.update(PC_BENCH_GPU="L4", PC_BENCH_TIMEOUT_MIN=str(TIMEOUT_MINUTES),
                      PC_BENCH_STARTUP_S=str(STARTUP_SECONDS))
    import importlib

    import modal

    app = importlib.import_module("verification.perf.modal_bench_app")
    if (app.CPU_CORES[1], app.MEMORY_MIB[1]) != (CPU_LIMIT, MEMORY_LIMIT_GIB * 1024):
        raise SystemExit("Resource limits differ from the ones the cost ceiling assumes")
    with args.snapshot.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()

    def call(seconds, save):
        # Leaving app.run() stops the ephemeral app; nothing is deployed.
        with modal.enable_output(), modal.Queue.ephemeral() as queue, modal.Queue.ephemeral() as media, app.app.run():
            snapshot = stream_snapshot(args.snapshot)
            rows = next(snapshot)
            manifest = send_media(media, snapshot)  # No container exists yet: nothing is billed while uploading.
            print(f"queued {len(manifest)} media", flush=True)
            plan = {"setup": "parallel", "precision": "bf16", "warmup_rows": WARMUP_ROWS, "arms": arms, "rows": rows,
                    "manifest": manifest, "snapshot_sha256": digest}
            handle = app.bench.spawn(media, plan, queue)
            print("SPAWNED", handle.object_id, flush=True)
            result, deadline = None, time.monotonic() + seconds

            def drain():
                for text in queue.get_many(10, block=False) or []:
                    item = json.loads(text)
                    if item["input_sha256"] != digest:
                        raise RuntimeError("Remote ran a different snapshot")
                    save(item)
                    print("ARM DONE", item["name"], round(item["report"]["seconds"], 1), "s", flush=True)

            try:
                while result is None and time.monotonic() < deadline:
                    try:
                        result = json.loads(handle.get(timeout=10))
                    except TimeoutError:
                        pass
                    drain()
            finally:
                if result is None:
                    drain()
                    handle.cancel(terminate_containers=True)  # Stop paying for a run nobody is waiting for.
                    print("CANCELLED", flush=True)
        return result

    result = guarded_run(args.work, call, budget_usd=args.budget_usd)
    truth, strata = read_truth(args.snapshot.parent)
    summary = summarize(load_arms(args.work), truth, strata)
    _write(args.work / "summary.json", summary)
    print(json.dumps(summary, indent=1))
    return 0 if result is not None else 1


if __name__ == "__main__":
    raise SystemExit(main())
