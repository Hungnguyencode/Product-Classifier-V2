"""Minimal Hybrid calibration workflow. Reads shadow observations + human labels; never fabricates accuracy.

1. Run the engine with ``PC_FAST_ROUTER=shadow`` (output stays identical to Qwen-only); it writes
   ``router_shadow.jsonl`` beside the job. Each line holds the features the router saw, what it WOULD have done
   (``router`` = ``routed_fix`` or an abstain reason) and Qwen's label.
2. Provide human-verified labels (CSV ``row_index,label,split``; the split is fixed BEFORE looking at results).
3. ``python -m verification.perf.calibrate --shadow router_shadow.jsonl --truth truth.csv --out calibration.json``

The router's thresholds are not tuned here. The script only measures the current rule on the calibration split,
then on the held-out test split, and writes a calibration record. ``validated`` stays false unless every gate
holds AND a named approver is passed explicitly (PO owns policy). Model agreement is never ground truth.
"""

import argparse
import json
import math
import sys
from pathlib import Path

from .metrics import LABELS, load_truth, score

MIN_PRECISION = 0.99
MIN_ROUTED = 100


def wilson_lower(successes, total, z=1.96):
    if not total:
        return 0.0
    p = successes / total
    denominator = 1 + z * z / total
    centre = p + z * z / (2 * total)
    margin = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total))
    return (centre - margin) / denominator


def read_shadow(path):
    rows = {}
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if line.strip():
            item = json.loads(line)
            rows[item["row_index"]] = item
    return rows


def evaluate_split(shadow, truth, split):
    cohort = {i: label for i, (label, s) in truth.items() if s == split}
    routed = [i for i in cohort if i in shadow and shadow[i]["router"] == "routed_fix"]
    correct = sum(1 for i in routed if cohort[i] == "FIX")
    missed_per = sum(1 for i in routed if cohort[i] == "PER")
    results_qwen, results_hybrid = [], []
    for i in cohort:
        item = shadow.get(i)
        label = item["qwen"] if item else None
        status = "completed" if label in LABELS else "failed"
        results_qwen.append({"row_index": i, "status": status, "classification": label})
        hybrid = "FIX" if item and item["router"] == "routed_fix" else label
        results_hybrid.append({"row_index": i, "status": status if hybrid else "failed", "classification": hybrid})
    return {"split": split, "cohort": len(cohort), "observed": sum(1 for i in cohort if i in shadow),
            "routed": len(routed), "routed_fix_precision": correct / len(routed) if routed else None,
            "routed_fix_precision_wilson_lower95": wilson_lower(correct, len(routed)),
            "routed_but_human_PER": missed_per,
            "fallback_rate": 1 - len(routed) / max(1, sum(1 for i in cohort if i in shadow)),
            "qwen_only": score(results_qwen, truth, split), "hybrid": score(results_hybrid, truth, split)}


def build_record(shadow, truth, *, approved_by="", calibration_set="calibration", test_set="test"):
    calibration = evaluate_split(shadow, truth, "calibration")
    test = evaluate_split(shadow, truth, "test")
    gates = {
        "calibration_precision": (calibration["routed_fix_precision"] or 0) >= MIN_PRECISION,
        "test_precision_lower_bound": test["routed_fix_precision_wilson_lower95"] >= MIN_PRECISION,
        "test_routed_count": test["routed"] >= MIN_ROUTED,
        "no_macro_f1_loss": test["hybrid"]["macro_f1"] >= test["qwen_only"]["macro_f1"] - 1e-9,
        "no_coverage_loss": test["hybrid"]["coverage"] >= test["qwen_only"]["coverage"] - 1e-9,
        "approver_named": bool(approved_by),
    }
    # The numbers that RouterConfig checks come from the HELD-OUT split only.
    record = {"validated": all(gates.values()), "calibration_set": calibration_set, "test_set": test_set,
              "fix_precision": test["routed_fix_precision"] or 0.0, "routed_count": test["routed"],
              "approved_by": approved_by}
    return {"calibration": record, "gates": gates, "calibration_split": calibration, "test_split": test}


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    cli.add_argument("--shadow", type=Path, required=True)
    cli.add_argument("--truth", type=Path, required=True)
    cli.add_argument("--out", type=Path, required=True)
    cli.add_argument("--approved-by", default="", help="Named PO approver; leave empty to keep validated=false")
    args = cli.parse_args(argv)
    report = build_record(read_shadow(args.shadow), load_truth(args.truth), approved_by=args.approved_by)
    args.out.write_text(json.dumps(report, indent=2, sort_keys=True), encoding="utf-8")
    print(json.dumps({"validated": report["calibration"]["validated"], "gates": report["gates"]}))
    return 0 if report["calibration"]["validated"] else 2


if __name__ == "__main__":
    sys.exit(main())
