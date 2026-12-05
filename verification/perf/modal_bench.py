"""Run the Original-V2 vs Fast-V2 A/B on a Modal T4 with a hard budget, timeout and remote cancel.

    set PC_MODAL_APP / PC_MODAL_ENVIRONMENT to the app whose weights Volume you already use, then:
    python -m verification.perf.modal_bench SNAPSHOT.json WORK_DIR --usd-per-hour 0.80 --budget-usd 0.30 --timeout-minutes 20
"""

import argparse
import hashlib
import importlib
import json
import os
import time
from pathlib import Path


def evaluate(result, spent, rate, truth_path):
    """Pure post-processing: cost, agreement and stop flags. Never fabricates numbers for missing arms."""
    from verification.perf.arms import agreement, finalize
    from verification.perf.metrics import load_truth

    arms = result["arms"]
    truth = load_truth(truth_path) if truth_path else None
    for report in arms.values():
        finalize(report, truth, rate)
    stop = None
    for base in ("v2", "f-b8"):  # Compare every arm with BOTH Original V2 and the current Fast V2.
        if base not in arms:
            continue
        for name, report in arms.items():
            if name == base:
                continue
            gate = agreement(arms[base], report)
            report[f"vs_{base}"] = dict(gate, speedup=arms[base]["seconds"] / report["seconds"])
            if gate["failed_other"] > gate["failed_base"]:
                stop = f"FLAG: {name} produced more failed rows than {base}; do not enable"
    return dict(result, estimated_spend_usd=spent, stop=stop)


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("snapshot", type=Path)
    cli.add_argument("work", type=Path)
    cli.add_argument("--plan", type=Path, required=True, help="JSON: {setup, arms:[...]}")
    cli.add_argument("--usd-per-hour", type=float, required=True)
    cli.add_argument("--budget-usd", type=float, required=True)
    cli.add_argument("--timeout-minutes", type=int, required=True)
    cli.add_argument("--truth", type=Path)
    args = cli.parse_args(argv)
    worst = args.timeout_minutes / 60 * args.usd_per_hour
    if worst > args.budget_usd:  # Startup and idle are inside the timeout window, so this is the true ceiling.
        raise SystemExit(f"Worst case ${worst:.2f} (timeout x rate) exceeds the ${args.budget_usd:.2f} budget")
    for name in ("PC_MODAL_APP", "PC_MODAL_ENVIRONMENT"):
        if not os.environ.get(name):
            raise SystemExit(f"Set {name} to the app/environment that already holds the weights Volume")
    os.environ["PC_BENCH_TIMEOUT_MIN"] = str(args.timeout_minutes)
    payload = args.snapshot.read_bytes()
    args.work.mkdir(parents=True, exist_ok=False)
    mod = importlib.import_module("verification.perf.modal_bench_app")
    began, result, error = time.monotonic(), None, None
    with mod.app.run():
        call = mod.bench.spawn(payload, json.loads(args.plan.read_text()))
        deadline = began + args.timeout_minutes * 60 + 30
        try:
            while result is None and time.monotonic() < deadline:
                try:
                    result = json.loads(call.get(timeout=10))
                except TimeoutError:
                    continue
        except BaseException as exc:  # Remote failure or Ctrl-C.
            error = f"{type(exc).__name__}: {exc}"
        finally:
            if result is None:
                call.cancel(terminate_containers=True)  # Stop paying for a run nobody is waiting for.
    spent = (time.monotonic() - began) / 3600 * args.usd_per_hour
    if result is None:
        report = {"stop": "STOP: " + (error or "timeout; remote call cancelled"), "estimated_spend_usd": spent}
    else:
        assert result["input_sha256"] == hashlib.sha256(payload).hexdigest()
        report = evaluate(result, spent, args.usd_per_hour, args.truth)
    (args.work / "comparison.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    print(json.dumps({k: report.get(k) for k in ("stop", "estimated_spend_usd")}))
    return 0 if result is not None else 1


if __name__ == "__main__":
    raise SystemExit(main())
