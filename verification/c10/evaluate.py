"""Compare full C10 B2 predictions to saved C09 B and C08 V2 outputs locally."""

import argparse
import math
from pathlib import Path

from verification.c08.benchmark import read_document, write_document
from verification.c08.predictions import prediction_rows
from verification.c08.scoring import compare, labels_for, outcome, population
from verification.c09.experiment import evaluate

OFFICIAL_B_REPORT = "67b4313a91c0df40f30b86a5187aced27f1ad5177368c5d00ad476f0aa2bd4d3"
SAVED_B = "b7a7c261232a79980429b6ff1d727a9e987c9b231c6e8523556cb25e1364a49e"
SAVED_V2 = "97fab22ce9a11e5bb62ac3224f62b359f6e71201f773e5790755dc9390867fef"


def gates(b, b2, seconds_per_row):
    weighted = b2["weighted"]
    conditional = weighted["conditional"]
    all_cohort = weighted["all_cohort"]
    previous = b["weighted"]
    return {
        "weighted_conditional_f1_exceeds_B": (
            conditional["f1"] is not None and conditional["f1"] > max(0.70922454, previous["conditional"]["f1"])
        ),
        "weighted_conditional_precision_at_least_95pct": (
            conditional["precision"] is not None and conditional["precision"] >= 0.95
        ),
        "weighted_all_cohort_recall_not_reduced": all_cohort["recall"] >= previous["all_cohort"]["recall"],
        "weighted_all_cohort_accuracy_not_reduced": all_cohort["accuracy"] >= previous["all_cohort"]["accuracy"],
        "raw_coverage_not_reduced": b2["raw"]["coverage"] >= b["raw"]["coverage"],
        "mean_processing_seconds_per_row_in_target": 5 <= seconds_per_row <= 7,
    }


def transitions(rows, labels, v2, b, b2):
    v2, b, b2 = ([outcome(record, label) for record, label in zip(records, labels, strict=True)]
                 for records in (v2, b, b2))
    regression = [i for i, (old, current) in enumerate(zip(v2, b)) if old == "correct" and current == "false_negative"]
    persistent = [i for i, (old, current) in enumerate(zip(v2, b)) if old == current == "false_negative"]
    if (len(regression), len(persistent)) != (29, 51):
        raise ValueError("Saved B and V2 do not reproduce the A11 development groups")
    return {
        "b_regressions": {"total": population(rows, labels, regression),
                          "recovered": population(rows, labels, [i for i in regression if b2[i] == "correct"])},
        "persistent_false_negatives": {"total": population(rows, labels, persistent),
                                       "recovered": population(rows, labels, [i for i in persistent if b2[i] == "correct"])},
        **{f"new_{error}s_vs_b": population(rows, labels, [i for i, state in enumerate(b2)
                                                          if state == error and b[i] != error])
           for error in ("false_positive", "false_negative")},
    }


def final_report(cohort, digest, labels, v2, b, b2, b_bundle, b_bundle_sha, b2_bundle, b2_bundle_sha, official):
    rows = cohort["entries"]
    if (len(rows) != 600 or b.get("candidate") != "B" or b2.get("candidate") != "B2"
            or b2_bundle.get("candidate") != "B2" or b2_bundle.get("candidate_policy") != b2.get("policy")
            or any(artifact.get("chunk_boundaries") != [600] for artifact in (v2, b, b2))):
        raise ValueError("C10 requires full-cohort single-attempt artifacts for saved V2, saved B and bound B2")
    saved = evaluate(cohort, digest, labels, v2, SAVED_V2, b, b_bundle, b_bundle_sha)
    if saved != official:
        raise ValueError("Saved B predictions do not reproduce the official full evaluator report")
    comparison = evaluate(cohort, digest, labels, v2, SAVED_V2, b2, b2_bundle, b2_bundle_sha)
    truth = labels_for(cohort, labels)[0]["po_confirmed"]
    before_v2, before_b, after = (prediction_rows(artifact["rows"], cohort) for artifact in (v2, b, b2))
    against_b = compare(rows, truth, before_b, after)
    for portion in (against_b, against_b["paired_classified"]):
        portion["B"] = portion.pop("v1")
        portion["B2"] = portion.pop("v2")
    against_b["failed_by_cause"]["B"] = against_b["failed_by_cause"].pop("v1")
    against_b["failed_by_cause"]["B2"] = against_b["failed_by_cause"].pop("v2")
    paired = against_b["paired_classified"]
    for original, name in (("v1", "B"), ("v2", "B2")):
        paired["excluded"][name] = paired["excluded"].pop(original)
        paired[f"excluded_{name}_failed"] = paired.pop(f"excluded_{original}_failed")
    seconds = b2["timing"]["processing_seconds"]
    if type(seconds) not in (int, float) or not math.isfinite(seconds) or seconds <= 0:
        raise ValueError("B2 processing time must be positive and finite")
    mean = seconds / len(rows)
    checks = gates(against_b["B"], against_b["B2"], mean)
    return {"scope": "c08_development_600", "official_b_report_sha256": OFFICIAL_B_REPORT,
            "b2_policy": b2["policy"], "b2_bundle_sha256": b2_bundle_sha,
            "B_vs_B2": against_b, "V2_vs_B2": comparison["metrics"],
            "a11_transitions": transitions(rows, truth, before_v2, before_b, after),
            "timing": {**{key: artifact["timing"] for key, artifact in (("V2", v2), ("B", b), ("B2", b2))},
                       "b2_mean_processing_seconds_per_row": mean},
            "eligibility": checks, "holdout_candidate": "B2" if all(checks.values()) else "B"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    files = ("cohort", "labels", "v2", "b", "b-bundle", "b-report", "b2", "b2-bundle", "out")
    for key in files:
        parser.add_argument(f"--{key}", type=Path, required=True)
    parser.add_argument("--b2-sha256", required=True)
    args = parser.parse_args()
    try:
        cohort, digest = read_document(args.cohort)
        b_bundle, b_bundle_sha = read_document(args.b_bundle)
        b2_bundle, b2_bundle_sha = read_document(args.b2_bundle)
        report = final_report(cohort, digest, read_document(args.labels)[0],
                              read_document(args.v2, SAVED_V2)[0], read_document(args.b, SAVED_B)[0],
                              read_document(args.b2, args.b2_sha256)[0], b_bundle, b_bundle_sha,
                              b2_bundle, b2_bundle_sha, read_document(args.b_report, OFFICIAL_B_REPORT)[0])
        write_document(args.out, report)
        print(f"C10 holdout candidate: {report['holdout_candidate']}")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.exit(1, f"C10: {exc}\n")


if __name__ == "__main__":
    main()
