"""Paired H01 evaluation with stratified finite-population bootstrap."""

import argparse
import math
import random
from collections import defaultdict
from pathlib import Path

from verification.c08.benchmark import read_document, write_document
from verification.c08.media_snapshot import MEDIA_COHORTS
from verification.c08.predictions import prediction_rows
from verification.c08.scoring import outcome, ratio, values
from verification.holdout.amendment import LEAKAGE
from verification.holdout.blind import LABELS
from verification.holdout.prepare import verify_lock
from verification.holdout.sampling import ARMS, validate_design


def arm_stats(rows, labels, predictions, weighted):
    known = [i for i, label in enumerate(labels) if label != LABELS[2]]
    report = values(*([items[i] for i in known] for items in (rows, labels, predictions)), weighted)
    size = [row["weight"] if weighted else 1 for row in rows]
    total = math.fsum(size)
    classified = math.fsum(w for w, record in zip(size, predictions) if record["classification"] is not None)
    unknown = [i for i, label in enumerate(labels) if label == LABELS[2]]
    missing = math.fsum(size[i] for i in unknown)
    failures = {cause: math.fsum(w for w, record, label in zip(size, predictions, labels)
                                if record["classification"] is None and outcome(record, label) == cause)
                for cause in ("media_unavailable", "inference_or_runtime_error")}
    report.update(known_label_total=report["total"], submitted=total, unlabelable=missing,
                  submitted_coverage=ratio(classified, total), failed_by_cause=failures)
    tp, fn, tn = (report["confusion"][cell] for cell in ("TP", "FN", "TN"))
    unknown_per = math.fsum(size[i] for i in unknown if predictions[i]["classification"] == "PER")
    unknown_classified = math.fsum(size[i] for i in unknown if predictions[i]["classification"] is not None)
    report["unknown_label_bounds"] = {}
    for domain, denominator, eligible, missed in (
        ("conditional", classified, unknown_classified, fn),
        ("all_cohort", total, missing, fn + report["failed_by_human"]["PER"]),
    ):
        other_unknown = eligible - unknown_per
        lower_recall = ratio(tp, tp + missed + other_unknown)
        upper_recall = ratio(tp + unknown_per, tp + missed + unknown_per)
        if lower_recall is None and unknown_per:
            lower_recall = 1.0
        if upper_recall is None and other_unknown:
            upper_recall = 0.0
        report["unknown_label_bounds"][domain] = {
            "accuracy": [ratio(tp + tn, denominator), ratio(tp + tn + unknown_classified, denominator)],
            "recall": [lower_recall, upper_recall],
        }
    return report


def section(rows, labels, predictions):
    paired = [i for i, label in enumerate(labels) if label != LABELS[2]
              and all(arm[i]["classification"] is not None for arm in predictions)]
    report = {}
    for lane, arm in zip(ARMS, predictions):
        report[lane] = {scale: arm_stats(rows, labels, arm, weighted)
                        for scale, weighted in (("raw", False), ("weighted", True))}
        report[lane]["paired_classified"] = {
            scale: values(*([items[i] for i in paired] for items in (rows, labels, arm)), weighted)
            for scale, weighted in (("raw", False), ("weighted", True))}
    report["paired_rows"] = len(paired)
    report["paired_excluded_rows"] = len(rows) - len(paired)
    matched = set(paired)
    report["paired_excluded_weight"] = math.fsum(row["weight"] for i, row in enumerate(rows) if i not in matched)
    return report


def estimates(report):
    measures = {}
    for lane in ARMS:
        arm = report[lane]
        weighted = arm["weighted"]
        measures[lane] = {"coverage": weighted["submitted_coverage"]}
        for domain, source in (("conditional", weighted["conditional"]), ("all_cohort", weighted["all_cohort"]),
                               ("paired_classified", arm["paired_classified"]["weighted"]["conditional"])):
            measures[lane].update({f"{domain}.{key}": value for key, value in source.items()})
    measures["B_minus_V2"] = {key: b - a if a is not None and b is not None else None
                             for key, a in measures["v2"].items() for b in [measures["v2-B"][key]]}
    return measures


def amended_sections(rows, labels, predictions, leakage):
    products = leakage["products"]
    groups = {"screened_descriptive": [], "no_detected_overlap": [], "confirmed_overlap": [],
              "insufficient_media": [], "within_holdout_duplicate": []}
    for i, row in enumerate(rows):
        evidence = products[row["sample_id"]]
        groups[evidence["status"]].append(i)
        if evidence["within_holdout_duplicate"]:
            groups["within_holdout_duplicate"].append(i)
        elif evidence["status"] == "no_detected_overlap":
            groups["screened_descriptive"].append(i)
    result = {}
    for name, indices in groups.items():
        subset = [rows[i] for i in indices]
        metrics = section(subset, [labels[i] for i in indices], [[arm[i] for i in indices] for arm in predictions])
        result[name] = {"rows": len(indices), "original_weight_mass": math.fsum(row["weight"] for row in subset),
                        "interpretation": "descriptive_only_original_weights_not_renormalized", "metrics": metrics}
    return result


def replicate_weights(rows, groups, strata, rng):
    weights = [row["weight"] for row in rows]
    for name, indices in groups.items():
        N, n = (strata[name][key] for key in ("N", "n"))
        if n == N:
            continue
        multiplicity = {i: 0 for i in indices}
        for i in rng.choices(indices, k=n - 1):
            multiplicity[i] += 1
        scale = math.sqrt(1 - n / N)
        for i in indices:
            weights[i] *= 1 + scale * (n * multiplicity[i] / (n - 1) - 1)
    return weights


def intervals(rows, labels, predictions, protocol):
    groups = validate_design(rows, protocol)
    specification = protocol["bootstrap"]
    if specification != {"seed": 20261127, "replicates": 2000}:
        raise ValueError("Bootstrap settings must match the predeclared protocol")
    rng = random.Random(specification["seed"])
    draws = defaultdict(list)
    for _ in range(specification["replicates"]):
        weights = replicate_weights(rows, groups, protocol["strata"], rng)
        report = section([dict(row, weight=weight) for row, weight in zip(rows, weights)], labels, predictions)
        for arm, fields in estimates(report).items():
            for key, value in fields.items():
                if value is not None:
                    draws[arm, key].append(value)
    result = {arm: {} for arm in (*ARMS, "B_minus_V2")}
    for arm, fields in estimates(section(rows, labels, predictions)).items():
        for key, point in fields.items():
            distribution = sorted(draws[arm, key])
            n = len(distribution)
            result[arm][key] = {"estimate": point, "valid_replicates": n,
                                "ci95": [distribution[math.floor((n - 1) * p)] for p in (.025, .975)]
                                if n >= 1900 else None}
    return result


def evaluate(docs, lock_sha, bundle, bundle_sha, artifacts):
    cohort, cohort_sha = docs["cohort.json"]
    protocol, _ = docs["protocol.json"]
    labels_doc, _ = docs["labels.json"]
    rows = cohort["entries"]
    labels = [labels_doc["rows"][row["sample_id"]]["final"] for row in rows]
    if any(label not in LABELS for label in labels):
        raise ValueError("Invalid locked reference label")
    if (bundle.get("holdout_lock_sha256") != lock_sha or bundle["cohort_sha256"] != cohort_sha
            or bundle["media_sha256"] != docs["media.json"][1] or bundle["row_count"] != len(rows)
            or bundle["model_revisions"] != protocol["identity"]["models"]):
        raise ValueError("Prediction bundle does not match the locked holdout")
    reference = artifacts["v2"]
    if not reference.get("environment"):
        raise ValueError("Runtime evidence is missing")
    predictions, timing = [], {}
    for lane, policy in ARMS.items():
        data = artifacts[lane]
        expected = {"engine": "v2", "candidate": "B" if lane == "v2-B" else None, "policy": policy,
                    "holdout_lock_sha256": lock_sha, "bundle_sha256": bundle_sha, "cohort_sha256": cohort_sha,
                    "source_sha256": bundle_sha, "input_sha256": bundle["files"]["input.json"],
                    "media_sha256": bundle["media_sha256"], "model_revisions": bundle["model_revisions"],
                    "commit": bundle["commit"], "environment": reference["environment"], "chunk_boundaries": [len(rows)]}
        if any(data.get(key) != value for key, value in expected.items()):
            raise ValueError(f"Incompatible {lane} prediction identity, snapshot, chunk or runtime")
        records = prediction_rows(data["rows"], cohort)
        for row, label in zip(records, labels, strict=True):
            no_media = row["media_cohort"] == "no_decodable_media"
            if no_media != (label == LABELS[2]) or no_media != ("NO_DECODABLE_MEDIA" in row["errors"]):
                raise ValueError(f"{lane} media assessment differs from the blinded snapshot")
        predictions.append(records)
        seconds = data["timing"]["processing_seconds"]
        if type(seconds) not in (int, float) or not math.isfinite(seconds) or seconds <= 0:
            raise ValueError("Invalid processing time")
        timing[lane] = {"processing_seconds": seconds, "seconds_per_row": seconds / len(rows),
                        "rows_per_hour": len(rows) * 3600 / seconds, "recorded": data["timing"]}
    if [p["media_cohort"] for p in predictions[0]] != [p["media_cohort"] for p in predictions[1]]:
        raise ValueError("Arms disagree on decoded media")
    report = section(rows, labels, predictions)
    domains = {"provider": defaultdict(list), "media_cohort": {name: [] for name in MEDIA_COHORTS}}
    for i, row in enumerate(rows):
        domains["provider"][row["source"]["provider"]].append(i)
        domains["media_cohort"][predictions[0][i]["media_cohort"]].append(i)
    breakdowns = {domain: {key: section([rows[i] for i in ids], [labels[i] for i in ids],
                                        [[arm[i] for i in ids] for arm in predictions])
                           for key, ids in groups.items()} for domain, groups in domains.items()}
    b, v2 = (report[lane]["weighted"]["conditional"] for lane in ("v2-B", "v2"))
    target = protocol["operational_targets"]
    rate = report["v2-B"]["raw"]["failed_by_cause"]["inference_or_runtime_error"] / len(rows)
    speed = target["seconds"][0] <= timing["v2-B"]["seconds_per_row"] <= target["seconds"][1]
    operational = {"precision": b["precision"] is not None and b["precision"] >= target["precision"],
                   "f1_not_below_v2": all(x["f1"] is not None for x in (b, v2)) and b["f1"] >= v2["f1"],
                   "accuracy_not_below_v2": all(x["accuracy"] is not None for x in (b, v2))
                   and b["accuracy"] >= v2["accuracy"],
                   "inference_failure_rate": rate <= target["failure_rate"], "processing_speed": speed}
    research = {key: b[key] is not None and b[key] >= value for key, value in protocol["research_targets"].items()}
    research["processing_speed"] = speed
    amended = LEAKAGE in docs
    result = {"scope": "full_operational_sample" if amended else "independent_holdout",
            "lock_sha256": lock_sha, "overall": report, **breakdowns,
            "timing": timing, "unlabelable": labels.count(LABELS[2]),
            "intervals": intervals(rows, labels, predictions, protocol),
            "coverage_change": {scale: report["v2-B"][scale]["submitted_coverage"]
                                - report["v2"][scale]["submitted_coverage"] for scale in ("raw", "weighted")},
            "inference_failure_rate": rate, "operational_point_estimates": operational,
            "operational_screen_pass": all(operational.values()), "research_point_estimates": research,
            "denominators": "conditional: known and classified; all_cohort: all known; submitted_coverage: all submitted",
            "uncertainty": "stratified rescaled bootstrap, SRSWOR FPC, paired draws; point-estimate screens only"}
    if "provenance" in labels_doc:
        result["label_provenance"] = labels_doc["provenance"]
        result["reference_limit"] = ("Quality measures and numerical screens are relative to AI-assisted reference "
                                     "labels. Missing-label bounds do not account for errors in known reference labels.")
    else:
        result["agreement"] = labels_doc["agreement"]
    if amended:
        result["leakage_domains"] = amended_sections(rows, labels, predictions, docs[LEAKAGE][0])
        result["generalization_limit"] = ("Screened results are descriptive; availability and exact-match detection "
                                          "do not establish population domain membership or independence.")
        result["uncertainty"] += ("; applies to the full operational sample with observed contamination and media "
                                  "availability, not to the leakage-screened domains.")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("work", "bundle", "v2", "b", "out"):
        parser.add_argument(f"--{key}", type=Path, required=True)
    parser.add_argument("--v2-sha256", required=True)
    parser.add_argument("--b-sha256", required=True)
    args = parser.parse_args()
    try:
        docs, lock_sha = verify_lock(args.work)
        bundle, bundle_sha = read_document(args.bundle)
        artifacts = {"v2": read_document(args.v2, args.v2_sha256)[0], "v2-B": read_document(args.b, args.b_sha256)[0]}
        write_document(args.out, evaluate(docs, lock_sha, bundle, bundle_sha, artifacts))
    except (OSError, ValueError, KeyError) as exc:
        parser.exit(1, f"H01: {exc}\n")


if __name__ == "__main__":
    main()
