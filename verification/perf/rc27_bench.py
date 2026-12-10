"""RC.26 vs RC.27 policy A/B on one L4, with a hard budget, a runtime limit and resume. NOT run automatically.

Each arm is one single-use remote call on the same frozen snapshot. Its worst-case cost is reserved in
``spend.json`` BEFORE the call, so a crash or Ctrl-C can never make the next run exceed the budget. A finished
arm is saved and skipped on the next run. Needs approval: this starts a paid Modal GPU.

    python -m verification.perf.rc27_bench SNAPSHOT.json WORK_DIR --usd-per-hour 1.20 --timeout-minutes 12 --yes
"""

import argparse
import ast
import hashlib
import json
import os
import subprocess
import time
from pathlib import Path

from verification.perf.metrics import load_truth, score

MAX_BUDGET_USD = 0.50
RC26_REF = "v0.4.0-rc.26"
POLICIES = {"rc26": "775a6ae0eaa48b97b9db948eadc6e30d745e587637b413fbd1716e53690a506e",
            "rc27": "5c304bc3f1b97572aff76aaf31d5ee4799cee6e08570a7470d0ed9e2582af0d8"}
ARM = {"kind": "fast", "batch_size": 12, "classify_threads": 24, "precision": "bf16"}  # Release profile l4-v19.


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


def run_arms(arms, work, call_arm, *, usd_per_hour, timeout_minutes, budget_usd, clock=time.monotonic):
    """Run the arms not saved yet, stopping before any whose worst case would pass the budget."""
    if not (0 < budget_usd <= MAX_BUDGET_USD):
        raise ValueError(f"Budget must be in (0, {MAX_BUDGET_USD}] USD")
    if usd_per_hour <= 0 or timeout_minutes < 1:
        raise ValueError("Rate and timeout must be positive")
    work.mkdir(parents=True, exist_ok=True)
    ledger_path = work / "spend.json"
    ledger = json.loads(ledger_path.read_text(encoding="utf-8")) if ledger_path.exists() else []
    worst = (timeout_minutes * 60 + 30) / 3600 * usd_per_hour  # Client cancels at timeout + 30 s.
    reports = {}
    for arm in arms:
        saved = work / f"arm-{arm['name']}.json"
        if saved.exists():
            reports[arm["name"]] = json.loads(saved.read_text(encoding="utf-8"))
            continue
        spent = sum(entry["usd"] for entry in ledger)
        if spent + worst > budget_usd:
            print(f"STOP: ${spent:.2f} used, next arm worst case ${worst:.2f} exceeds ${budget_usd:.2f}")
            break
        entry = {"arm": arm["name"], "usd": worst, "state": "reserved"}
        ledger.append(entry)
        _write(ledger_path, ledger)
        began = clock()
        result = None
        try:
            result = call_arm(arm, timeout_minutes * 60 + 30)
        finally:
            entry.update(usd=min(worst, (clock() - began) / 3600 * usd_per_hour),
                         state="done" if result is not None else "failed")
            _write(ledger_path, ledger)
        if result is None:
            print(f"STOP: arm {arm['name']} did not finish; it was cancelled")
            break
        _write(saved, result)
        reports[arm["name"]] = result
    return reports, sum(entry["usd"] for entry in ledger)


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    cli.add_argument("snapshot", type=Path)
    cli.add_argument("work", type=Path)
    cli.add_argument("--usd-per-hour", type=float, required=True, help="L4 + CPU + memory rate you are billed")
    cli.add_argument("--budget-usd", type=float, default=MAX_BUDGET_USD)
    cli.add_argument("--timeout-minutes", type=int, default=12)
    cli.add_argument("--yes", action="store_true", help="confirm that spending on a Modal GPU is approved")
    args = cli.parse_args(argv)
    for name in ("PC_MODAL_APP", "PC_MODAL_ENVIRONMENT"):
        if not os.environ.get(name):
            raise SystemExit(f"Set {name} to the app/environment that already holds the weights Volume")
    arms = [dict(ARM, name=name, system_prompt=prompt_at(name)) for name in ("rc26", "rc27")]
    if not args.yes:
        worst = len(arms) * (args.timeout_minutes * 60 + 30) / 3600 * args.usd_per_hour
        raise SystemExit(f"Dry run: {len(arms)} arms, worst case ${worst:.2f} (cap ${args.budget_usd:.2f}). "
                         "Add --yes only after approval.")

    from product_classifier.deploy_profiles import apply_profile, resolve_profile

    apply_profile(os.environ, resolve_profile(os.environ, requested="l4-v19"))
    os.environ.update(PC_BENCH_GPU="L4", PC_BENCH_TIMEOUT_MIN=str(args.timeout_minutes))
    import importlib

    app = importlib.import_module("verification.perf.modal_bench_app")
    payload = args.snapshot.read_bytes()
    digest = hashlib.sha256(payload).hexdigest()

    def call_arm(arm, seconds):
        with app.app.run():  # Leaving the context stops the ephemeral app and its container.
            call = app.bench.spawn(payload, {"setup": "parallel", "precision": "bf16", "arms": [arm]})
            result, deadline = None, time.monotonic() + seconds
            try:
                while result is None and time.monotonic() < deadline:
                    try:
                        result = json.loads(call.get(timeout=10))
                    except TimeoutError:
                        continue
            finally:
                if result is None:
                    call.cancel(terminate_containers=True)
        if result is not None and result["input_sha256"] != digest:
            raise RuntimeError("Remote ran a different snapshot")
        return result

    reports, spent = run_arms(arms, args.work, call_arm, usd_per_hour=args.usd_per_hour,
                              timeout_minutes=args.timeout_minutes, budget_usd=args.budget_usd)
    truth_path = args.snapshot.with_name("truth.csv")  # Written beside the snapshot by rc27_sample (human labels).
    print(json.dumps(summarize(reports, spent, load_truth(truth_path) if truth_path.exists() else None), indent=1))
    return 0 if len(reports) == len(arms) else 1


def summarize(reports, spent, truth=None):
    """Aggregates only: no row text leaves this function."""
    summary = {"estimated_spend_usd": round(spent, 4), "arms": {}}
    rows = {}
    for name, result in reports.items():
        report = result["arms"][name]
        rows[name] = {row["row_index"]: row for row in report["rows"]}
        labels = [row["classification"] for row in report["rows"]]
        summary["arms"][name] = {
            "rows": len(labels), "PER": labels.count("PER"), "FIX": labels.count("FIX"), "FAILED": labels.count(None),
            "needs_review": sum(row["needs_review"] for row in report["rows"]),
            "seconds": report["seconds"], "seconds_per_20_rows": report["seconds"] * 20 / len(labels),
            "setup_seconds": result["timings"].get("setup_total"), "gpu": report["gpu"],
            "media_seconds": report["stage_seconds"].get("media_seconds"), "tokens": report.get("tokens"),
        }
        if truth:  # Human labels only; the split is the leakage-safe one of qa_audit.
            summary["arms"][name]["human"] = {split: score(report["rows"], truth, split)
                                              for split in ("calibration", "test")}
    if len(rows) == 2:
        old, new = rows["rc26"], rows["rc27"]
        summary["changed_labels"] = sum(old[i]["classification"] != new[i]["classification"] for i in old)
    return summary


if __name__ == "__main__":
    raise SystemExit(main())
