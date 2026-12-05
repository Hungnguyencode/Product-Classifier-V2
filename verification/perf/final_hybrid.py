"""Hybrid / CV-only evaluation from router shadow samples against human labels (offline, read-only).

Shadow samples (one per artwork) hold only numeric helper features, the router's would-be decision and Qwen's label.
The hybrid outcome is simulated with the engine's exact row rule (artworks in order, first PER wins, FIX otherwise).
The CV-only arm is a benchmark: a depth-limited threshold rule fitted on the calibration split only, scored on the
held-out test split. Nothing here activates a policy; calibrate.py gates (precision >= 0.99 at the Wilson lower bound,
>= 100 routed test rows, no Macro-F1 / coverage loss, a named PO approver) still decide.

    python -m verification.perf.final_hybrid LABELS.json PAYLOAD.json RESULT.json --arm NAME [--out OUT.json]
"""

import argparse
import collections
import json
from pathlib import Path

from verification.perf.calibrate import MIN_PRECISION, MIN_ROUTED, wilson_lower
from verification.perf.final_report import metrics

FEATURES = ("ocr_chars", "faces", "margin", "gap")


def truth_by_position(labels, refs):
    return {position: (labels[index]["label"], labels[index]["split"])
            for position, (name, index) in enumerate(refs) if name == "l600" and labels[index]["scored"]}


def rows_from_shadow(shadow):
    rows = collections.defaultdict(list)
    for sample in shadow:
        rows[sample["row_index"]].append(sample)
    return rows


def hybrid_label(samples):
    labels = ["FIX" if s["router"] == "routed_fix" else s["qwen"] for s in samples]
    if "PER" in labels:
        return "PER"
    return "FIX" if "FIX" in labels else None


def router_report(truth, results, shadow_rows, split):
    cohort = {i: h for i, (h, s) in truth.items() if s == split}
    routed_art = [s for i in cohort for s in shadow_rows.get(i, []) if s["router"] == "routed_fix"]
    correct = sum(1 for s in routed_art if cohort[s["row_index"]] == "FIX")
    artworks = sum(len(shadow_rows.get(i, [])) for i in cohort)
    reasons = collections.Counter(s["router"] for i in cohort for s in shadow_rows.get(i, []))
    qwen = [(h, results.get(i)) for i, h in cohort.items()]
    hybrid = [(h, hybrid_label(shadow_rows[i]) if i in shadow_rows else results.get(i)) for i, h in cohort.items()]
    return {"rows": len(cohort), "artworks": artworks, "routed_artworks": len(routed_art),
            "routed_fix_precision": round(correct / len(routed_art), 4) if routed_art else None,
            "routed_fix_precision_wilson_lower95": round(wilson_lower(correct, len(routed_art)), 4),
            "routed_but_human_PER": len(routed_art) - correct,
            "qwen_call_fallback_rate": round(1 - len(routed_art) / artworks, 4) if artworks else None,
            "reasons": dict(reasons), "qwen_only": metrics(qwen), "hybrid": metrics(hybrid)}


def _rule_predict(rule, sample):
    feature, threshold, below, above = rule
    value = sample.get(feature)
    if value is None:
        return None
    return below if value <= threshold else above


def fit_cv_only(truth, shadow_rows):
    """Best single-feature threshold (+ CLIP top class) on the calibration split; first artwork per row."""
    train = [(shadow_rows[i][0], h) for i, (h, s) in truth.items() if s == "calibration" and i in shadow_rows]
    best = None
    for feature in FEATURES:
        values = sorted({s[feature] for s, _ in train if s.get(feature) is not None})
        for threshold in values:
            for below, above in (("PER", "FIX"), ("FIX", "PER")):
                rule = (feature, threshold, below, above)
                score = metrics([(h, _rule_predict(rule, s)) for s, h in train])["macro_f1"]
                if best is None or score > best[0]:
                    best = (score, rule)
    return best[1] if best else None


def cv_only_report(truth, shadow_rows, rule, split):
    pairs = [(h, _rule_predict(rule, shadow_rows[i][0]) if i in shadow_rows else None)
             for i, (h, s) in truth.items() if s == split]
    return metrics(pairs)


def evaluate(labels, payload, arm):
    truth = truth_by_position(labels, payload["refs"])
    results = {r["row_index"]: (r["classification"] if r["status"] == "completed" else None) for r in arm["results"]}
    shadow_rows = rows_from_shadow(arm.get("shadow", []))
    report = {split: router_report(truth, results, shadow_rows, split) for split in ("calibration", "test")}
    test = report["test"]
    report["gates"] = {
        "test_precision_lower_bound": test["routed_fix_precision_wilson_lower95"] >= MIN_PRECISION,
        "test_routed_count": test["routed_artworks"] >= MIN_ROUTED,
        "no_macro_f1_loss": test["hybrid"]["macro_f1"] >= test["qwen_only"]["macro_f1"],
        "no_coverage_loss": test["hybrid"]["coverage"] >= test["qwen_only"]["coverage"],
        "approver_named": False,
    }
    rule = fit_cv_only(truth, shadow_rows)
    report["cv_only"] = {"rule": rule, "calibration": cv_only_report(truth, shadow_rows, rule, "calibration"),
                         "test": cv_only_report(truth, shadow_rows, rule, "test")} if rule else None
    return report


def main(argv=None):
    cli = argparse.ArgumentParser()
    cli.add_argument("labels", type=Path)
    cli.add_argument("payload", type=Path)
    cli.add_argument("result", type=Path)
    cli.add_argument("--arm", required=True)
    cli.add_argument("--out", type=Path)
    args = cli.parse_args(argv)
    labels = json.loads(args.labels.read_text(encoding="utf-8"))
    payload = json.loads(args.payload.read_text(encoding="utf-8"))
    raw = json.loads(args.result.read_text(encoding="utf-8"))
    arms = (raw.get("result") or raw)["arms"]
    report = evaluate(labels, payload, arms[args.arm])
    if args.out:
        args.out.write_text(json.dumps(report, indent=1), encoding="utf-8")
    print(json.dumps({k: report[k] for k in ("gates",)}, indent=1))
    for split in ("calibration", "test"):
        r = report[split]
        print(split, {k: r[k] for k in ("rows", "artworks", "routed_artworks", "routed_fix_precision",
                                        "routed_fix_precision_wilson_lower95", "routed_but_human_PER",
                                        "qwen_call_fallback_rate")},
              "qwen mF1", r["qwen_only"]["macro_f1"], "hybrid mF1", r["hybrid"]["macro_f1"])
    if report["cv_only"]:
        print("cv_only rule", report["cv_only"]["rule"], "test", report["cv_only"]["test"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
