"""Select a private C09 development challenge and compare candidates locally."""

import argparse
import csv
import io
import json
from collections import Counter
from pathlib import Path

from product_classifier.quality_v21 import CANDIDATES
from product_classifier.remote_artifacts import json_bytes, sha256
from product_classifier.runtime_v2 import MODEL_REVISIONS

from verification.c08.benchmark import read_document, write_document
from verification.c08.gpu_bundle import inference_input
from verification.c08.predictions import POLICIES, prediction_rows
from verification.c08.scoring import compare, labels_for, outcome

LIMITS = {"FN-1": 5, "FN-2": 9, "FN-3": 8, "FN-4": 5, "FN-5": 6, "FN-6": 5}
OUTCOMES = {"FN": {"false_negative"}, "FP": {"false_positive"},
            "FAIL": {"media_unavailable", "inference_or_runtime_error"}}
ARMS = {"v1": "baseline_v2", "v2": "candidate_v21"}


def baseline_rows(cohort, cohort_hash, baseline, media_hash):
    if (baseline.get("cohort_sha256") != cohort_hash or baseline.get("media_sha256") != media_hash
            or baseline.get("engine") != "v2" or baseline.get("policy") != POLICIES["v2"]
            or baseline.get("model_revisions") != MODEL_REVISIONS or baseline.get("candidate")):
        raise ValueError("The saved C08 V2 baseline and frozen media must match")
    return prediction_rows(baseline["rows"], cohort)


def select(cohort, digest, labels, baseline, baseline_sha, analysis, controls, media_hash):
    rows = cohort["entries"]
    predictions = baseline_rows(cohort, digest, baseline, media_hash)
    human = labels_for(cohort, labels)[0]["po_confirmed"]
    approved = {row["sample_id"]: i for i, row in enumerate(rows)}
    groups, selected, seen = {}, {}, set()
    for record in analysis:
        i = approved[record["sample_id"]]
        group, _ = record["error_category"].split("_", 1)
        if (i in seen or i != int(record["job_row_index"])
                or rows[i]["original_row_index"] != int(record["original_row_index"])
                or human[i] != record["human_label_po"]
                or abs(float(record["weight"]) - rows[i]["weight"]) > 1e-5
                or outcome(predictions[i], human[i]) not in OUTCOMES[group.split("-")[0]]):
            raise ValueError("A09 analysis does not reconcile with the frozen baseline")
        seen.add(i)
        if group == "FN-1" and record["error_subcategory"] != "multi_pet_canvas":
            continue
        if group in LIMITS or group.startswith("FP-") or group == "FAIL-4":
            groups.setdefault(group, []).append(i)
    if seen != {i for i, prediction in enumerate(predictions) if outcome(prediction, human[i]) != "correct"}:
        raise ValueError("A09 analysis must cover all C08 baseline error rows")
    for group, items in groups.items():
        ordered = sorted(items, key=lambda i: (-rows[i]["weight"], rows[i]["sample_id"]))
        selected.update({index: group for index in ordered[:LIMITS.get(group, len(items))]})
    for sample in controls["tn_sample_ids"]:
        i = approved[sample]
        if human[i] != "FIX" or predictions[i]["classification"] != "FIX" or i in selected:
            raise ValueError("A09 TN control must be a distinct confirmed true negative")
        selected[i] = "a09_tn_control"
    # Add a stable spread of general TN and TP controls, ranked by a versioned hash.
    for label, limit in (("FIX", max(0, 40 - len(controls["tn_sample_ids"]))), ("PER", 8)):
        candidates = [i for i in range(len(rows)) if i not in selected and human[i] == label
                      and predictions[i]["classification"] == label]
        ranked = sorted(candidates, key=lambda i: sha256(("c09-challenge-1:" + rows[i]["sample_id"]).encode()))
        selected.update({i: f"{label.lower()}_control" for i in ranked[:limit]})
    return {"version": 1, "purpose": "c09_development_only", "cohort_sha256": digest, "media_sha256": media_hash,
            "baseline_sha256": baseline_sha, "job_row_indices": sorted(selected),
            "groups": {str(index): group for index, group in selected.items()}}


def compare_v2(rows, human, baseline, candidate):
    result = compare(rows, human, baseline, candidate)
    paired = result["paired_classified"]
    for old, name in ARMS.items():
        result[name] = result.pop(old)
        result["failed_by_cause"][name] = result["failed_by_cause"].pop(old)
        paired[name] = paired.pop(old)
        paired[f"excluded_{name}_failed"] = paired.pop(f"excluded_{old}_failed")
        paired["excluded"][name] = paired["excluded"].pop(old)
    return result


def evaluate(cohort, digest, labels, baseline, baseline_sha, candidate, bundle, bundle_sha, selection=None):
    key = candidate.get("candidate")
    media_hash = bundle["media_sha256"]
    saved = baseline_rows(cohort, digest, baseline, media_hash)
    if key not in CANDIDATES or candidate.get("policy") != CANDIDATES[key].identity:
        raise ValueError("Expected an identified V2.1 candidate")
    identity = {field: bundle[field] for field in ("cohort_sha256", "media_sha256", "commit", "model_revisions")}
    identity.update(bundle_sha256=bundle_sha, source_sha256=bundle_sha, engine="v2",
                    input_sha256=bundle["files"]["input.json"], selection_sha256=bundle.get("selection_sha256"))
    if (bundle["model_revisions"] != MODEL_REVISIONS
            or any(candidate.get(field) != expected for field, expected in identity.items())):
        raise ValueError("Candidate artifact does not match its original bundle")
    if candidate.get("environment") != baseline.get("environment"):
        raise ValueError("Candidate and saved C08 baseline require the same recorded GPU runtime")
    indices = list(range(len(saved)))
    if selection is not None:
        if (selection.get("purpose") != "c09_development_only" or selection["baseline_sha256"] != baseline_sha
                or selection["cohort_sha256"] != digest or selection["media_sha256"] != media_hash
                or sha256(json_bytes(selection)) != identity["selection_sha256"]):
            raise ValueError("Selection does not match the candidate bundle and saved baseline")
        indices = selection["job_row_indices"]
    elif identity["selection_sha256"] is not None:
        raise ValueError("Challenge results require the original local selection")
    rows = [dict(cohort["entries"][i], job_row_index=pos) for pos, i in enumerate(indices)]
    projected = {"entries": rows}
    if sha256(json_bytes(inference_input(projected))) != identity["input_sha256"]:
        raise ValueError("Candidate input mapping differs from the frozen C08 rows")
    predictions = prediction_rows(candidate["rows"], projected)
    before = [saved[i] for i in indices]
    if any(a["media_cohort"] != b["media_cohort"] for a, b in zip(before, predictions, strict=True)):
        raise ValueError("Candidate and saved baseline disagree on media availability")
    human = labels_for(cohort, labels)[0]["po_confirmed"]
    relevant = [human[i] for i in indices]
    result = compare_v2(rows, relevant, before, predictions)
    if selection:
        groups = selection["groups"]
        result["challenge_groups"] = {
            group: compare_v2(*[[values[pos] for pos, i in enumerate(indices) if groups[str(i)] == group]
                                for values in (rows, relevant, before, predictions)])
            for group in sorted(set(groups.values()))
        }
    return {"scope": "development_challenge" if selection else "c08_development_600",
            "reference": "saved_c08_v2", "candidate": key, "candidate_policy": CANDIDATES[key].identity,
            "candidate_timing": candidate["timing"], "baseline_sha256": baseline_sha,
            "metrics": result,
            "candidate_diagnostics": dict(Counter(code for row in predictions for code in set(row["errors"])))}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    for name in ("select", "evaluate"):
        sub = actions.add_parser(name)
        for arg in ("cohort", "labels", "baseline", "out"):
            sub.add_argument(f"--{arg}", type=Path, required=True)
        sub.add_argument("--baseline-sha256", required=True)
        if name == "select":
            for arg in ("analysis", "controls", "media"):
                sub.add_argument(f"--{arg}", type=Path, required=True)
        else:
            sub.add_argument("--candidate", type=Path, required=True)
            sub.add_argument("--candidate-sha256", required=True)
            sub.add_argument("--bundle", type=Path, required=True)
            sub.add_argument("--selection", type=Path)
    args = parser.parse_args()
    try:
        cohort, digest = read_document(args.cohort)
        labels = read_document(args.labels)[0]
        baseline, baseline_sha = read_document(args.baseline, args.baseline_sha256)
        if args.action == "select":
            data = args.analysis.read_bytes()
            with io.StringIO(data.decode("utf-8-sig"), newline="") as handle:
                report = select(cohort, digest, labels, baseline, baseline_sha, csv.DictReader(handle),
                                read_document(args.controls)[0], read_document(args.media)[1])
            report["a09_analysis_sha256"] = sha256(data)
            report["controls_sha256"] = read_document(args.controls)[1]
        else:
            bundle, bundle_sha = read_document(args.bundle)
            report = evaluate(cohort, digest, labels, baseline, baseline_sha,
                              read_document(args.candidate, args.candidate_sha256)[0], bundle, bundle_sha,
                              read_document(args.selection)[0] if args.selection else None)
        write_document(args.out, report)
        print(sha256(json_bytes(report)))
    except (OSError, ValueError, KeyError) as exc:
        parser.exit(1, f"C09: {exc}\n")


if __name__ == "__main__":
    main()
