"""Raw and design-weighted quality metrics with explicit technical abstentions."""

import math
from collections import Counter, defaultdict

from product_classifier.remote_artifacts import json_bytes, sha256
from product_classifier.runtime_v2 import MODEL_REVISIONS

from verification.c08.cohort import LABELS
from verification.c08.media_snapshot import MEDIA_COHORTS
from verification.c08.predictions import POLICIES, prediction_rows


def ratio(a, b):
    return a / b if b else None


def values(rows, labels, predictions, weighted):
    groups = defaultdict(list)
    for row, human, pred in zip(rows, labels, predictions, strict=True):
        prediction = pred["classification"]
        if prediction is None:
            cell = "failed_" + human
        elif prediction == "PER":
            cell = "TP" if human == "PER" else "FP"
        else:
            cell = "TN" if human == "FIX" else "FN"
        groups[cell].append(row["weight"] if weighted else 1)
    total_for = math.fsum if weighted else sum
    tp, fp, fn, tn, failed_per, failed_fix = (
        total_for(groups[key]) for key in ("TP", "FP", "FN", "TN", "failed_PER", "failed_FIX")
    )
    classified = tp + fp + fn + tn
    total = classified + failed_per + failed_fix
    return {
        "confusion": dict(TP=tp, FP=fp, FN=fn, TN=tn), "failed_by_human": dict(PER=failed_per, FIX=failed_fix),
        "total": total, "classified": classified, "failed": failed_per + failed_fix,
        "coverage": ratio(classified, total),
        "conditional": {"accuracy": ratio(tp + tn, classified), "precision": ratio(tp, tp + fp),
                        "recall": ratio(tp, tp + fn), "f1": ratio(2 * tp, 2 * tp + fn + fp)},
        "all_cohort": {"accuracy": ratio(tp + tn, total), "precision": ratio(tp, tp + fp),
                       "recall": ratio(tp, tp + fn + failed_per),
                       "f1": ratio(2 * tp, 2 * tp + fn + fp + failed_per)},
    }


def metrics(rows, labels, predictions):
    return {key: values(rows, labels, predictions, weighted)
            for key, weighted in (("raw", False), ("weighted", True))}


def labels_for(cohort, adjudication):
    rows = cohort["entries"]
    sets = {"original": [row["original_human"] for row in rows],
            "proposed_sensitivity": [row["proposed_human"] for row in rows]}
    by_id = {row["sample_id"]: row for row in rows}
    proposed_changes = {row["sample_id"] for row in cohort["proposed_changes"]}
    decisions = {}
    if (adjudication.get("version") != 1
            or not isinstance(adjudication.get("label_set_id"), str) or not adjudication["label_set_id"].strip()
            or adjudication.get("workbook_sha256") != cohort["source_sha256"]["workbooks"]
            or not isinstance(adjudication.get("decisions"), list)
            or not isinstance(adjudication.get("po_reference"), str) or not adjudication["po_reference"].strip()):
        raise ValueError("PO label manifest requires a version, label set ID, workbook hashes and actual PO confirmation")
    for entry in adjudication["decisions"]:
        key = entry["sample_id"]
        row = by_id.get(key)
        if (row is None or key in decisions or type(entry.get("original_row_index")) is not int
                or entry["original_row_index"] != row["original_row_index"]
                or entry.get("original") != row["original_human"]
                or entry.get("proposed") != row["proposed_human"] or entry.get("final") not in LABELS):
            raise ValueError("Invalid or duplicate adjudication decision")
        decisions[key] = entry["final"]
    if not proposed_changes <= decisions.keys():
        raise ValueError("All proposed label changes require explicit decisions")
    sets["po_confirmed"] = [decisions.get(row["sample_id"], row["original_human"]) for row in rows]
    return sets, {
        "status": "po_confirmed", "primary_label_set": "po_confirmed",
        "label_set_id": adjudication["label_set_id"], "manifest_version": adjudication["version"],
        "manifest_sha256": sha256(json_bytes(adjudication)), "decisions_recorded": len(decisions),
        "changes_from_original": sum(a != b for a, b in zip(sets["original"], sets["po_confirmed"])),
    }


def historical_report(cohort, adjudication):
    rows = cohort["entries"]
    label_sets, state = labels_for(cohort, adjudication)
    predictions = [{"classification": row["historical_v1"]} for row in rows]
    return {
        "cohort_rows": len(rows), "source_sha256": cohort["source_sha256"],
        "strict_design_subsets": cohort["strict_design_subsets"],
        "historical_prediction_strata": dict(Counter(row["historical_v1"] for row in rows)),
        "proposed_changes": cohort["proposed_changes"], "adjudication": state,
        "historical_v1": {key: metrics(rows, labels, predictions) for key, labels in label_sets.items()},
    }


def transitions(rows, before, after):
    groups = defaultdict(list)
    for row, old, new in zip(rows, before, after, strict=True):
        groups[(old, new)].append(row["weight"])
    return [{"from": a, "to": b, "rows": len(weights), "weight": math.fsum(weights)}
            for (a, b), weights in sorted(groups.items())]


def outcome(record, human):
    if record["classification"] is None:
        return ("media_unavailable" if "NO_DECODABLE_MEDIA" in record["errors"]
                else "inference_or_runtime_error")
    if record["classification"] == human:
        return "correct"
    return "false_negative" if human == "PER" else "false_positive"


def population(rows, labels, indices):
    by_human = {label: [rows[i]["weight"] for i in indices if labels[i] == label] for label in LABELS}
    return {"rows": len(indices), "weight": math.fsum(rows[i]["weight"] for i in indices),
            "human_labels": {label: {"rows": len(weights), "weight": math.fsum(weights)}
                             for label, weights in by_human.items()}}


def compare(rows, labels, v1, v2):
    paired = [index for index, (a, b) in enumerate(zip(v1, v2, strict=True))
              if a["classification"] in LABELS and b["classification"] in LABELS]
    subset = [[items[i] for i in paired] for items in (rows, labels, v1, v2)]
    missing = {name: {i for i, row in enumerate(records) if row["classification"] is None}
               for name, records in (("v1", v1), ("v2", v2))}
    excluded = missing["v1"] | missing["v2"]
    failed_by_cause = {}
    for name, records in (("v1", v1), ("v2", v2)):
        failed_by_cause[name] = {
            cause: population(rows, labels, [i for i in sorted(missing[name]) if outcome(records[i], labels[i]) == cause])
            for cause in ("media_unavailable", "inference_or_runtime_error")
        }
    return {
        "v1": metrics(rows, labels, v1), "v2": metrics(rows, labels, v2),
        "failed_by_cause": failed_by_cause,
        "paired_classified": {
            "v1": metrics(subset[0], subset[1], subset[2]), "v2": metrics(subset[0], subset[1], subset[3]),
            "excluded_v1_failed": len(missing["v1"]),
            "excluded_v2_failed": len(missing["v2"]),
            "excluded_either_failed": len(excluded),
            "excluded": {name: population(rows, labels, sorted(indices)) for name, indices in
                         [*missing.items(), ("either", excluded)]},
        },
        "error_transitions": transitions(rows, [outcome(row, label) for row, label in zip(v1, labels)],
                                         [outcome(row, label) for row, label in zip(v2, labels)]),
    }


def evaluate(cohort, cohort_sha256, first, second, adjudication):
    if (first.get("engine") != "v1" or second.get("engine") != "v2"
            or first.get("cohort_sha256") != cohort_sha256 or second.get("cohort_sha256") != cohort_sha256
            or any(not first.get(key) or first[key] != second.get(key)
                   for key in ("media_sha256", "environment", "model_revisions", "source_sha256", "commit"))
            or any(first.get(key) != second.get(key) for key in ("bundle_sha256", "input_sha256"))):
        raise ValueError("V1 and V2 require the same frozen cohort, media, runtime, GPU and source")
    for arm, run in (("v1", first), ("v2", second)):
        if run["model_revisions"] != MODEL_REVISIONS or run.get("policy") != POLICIES[arm]:
            raise ValueError(f"{arm.upper()} predictions do not match pinned models and policy")
    v1, v2 = (prediction_rows(run["rows"], cohort) for run in (first, second))
    rows = cohort["entries"]
    boundaries = first.get("chunk_boundaries")
    if (not isinstance(boundaries, list) or not boundaries or boundaries != second.get("chunk_boundaries")
            or any(type(end) is not int or end < 1 for end in boundaries)
            or boundaries != sorted(set(boundaries)) or boundaries[-1] != len(rows)):
        raise ValueError("Benchmark arms require identical committed chunk boundaries")
    media_groups = {name: [] for name in MEDIA_COHORTS}
    for index, (a, b) in enumerate(zip(v1, v2, strict=True)):
        if a["media_cohort"] != b["media_cohort"]:
            raise ValueError("Replay arms disagree on decoded media cohort")
        media_groups[a["media_cohort"]].append(index)
    label_sets, state = labels_for(cohort, adjudication)
    providers = defaultdict(list)
    for index, row in enumerate(rows):
        providers[row["source"]["provider"]].append(index)
    def classifications(items):
        return [row["classification"] or "failed" for row in items]
    studies = {}
    historical = [{"classification": row["historical_v1"]} for row in rows]
    historical_studies = {}
    for name, labels in label_sets.items():
        for target, reference in ((studies, v1), (historical_studies, historical)):
            target[name] = compare(rows, labels, reference, v2)
            for field, groups in (("providers", providers), ("media_cohorts", media_groups)):
                target[name][field] = {
                    key: compare(*[[items[i] for i in indices] for items in (rows, labels, reference, v2)])
                    for key, indices in sorted(groups.items())
                }
    return {
        "cohort_sha256": cohort_sha256, "media_sha256": first["media_sha256"],
        "adjudication": state, "label_sets": studies,
        "historical_v1_vs_v2": historical_studies,
        "media_cohort_basis": "current_frozen_snapshot_for_both_comparisons; historical_media_unknown",
        "historical_v1_to_rerun": transitions(rows, [row["historical_v1"] for row in rows], classifications(v1)),
        "v1_to_v2": transitions(rows, classifications(v1), classifications(v2)),
        "technical_errors": {
            name: {status: dict(Counter(code for row in records if row["status"] == status
                                       for code in set(row["errors"]))) for status in ("completed", "failed")}
            for name, records in (("v1", v1), ("v2", v2))
        },
        "runs": {item["engine"]: {key: value for key, value in item.items() if key != "rows"}
                 for item in (first, second)},
    }
