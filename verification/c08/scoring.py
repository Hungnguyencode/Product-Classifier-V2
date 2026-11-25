"""Raw and design-weighted quality metrics with explicit technical abstentions."""

import math
import re
from collections import Counter, defaultdict

from product_classifier.remote_artifacts import json_bytes, sha256

from verification.c08.cohort import LABELS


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


def prediction_rows(records, cohort):
    entries = cohort["entries"]
    found = {}
    for record in records:
        index = record["job_row_index"]
        label = record["classification"]
        errors = record["errors"]
        if (type(index) is not int or not 0 <= index < len(entries) or index in found
                or type(record["original_row_index"]) is not int
                or record["original_row_index"] != entries[index]["original_row_index"]
                or record.get("sample_id") != entries[index]["sample_id"]
                or (record["status"], label) not in (("completed", "PER"), ("completed", "FIX"), ("failed", None))
                or not isinstance(errors, list)
                or any(not isinstance(code, str) or not re.fullmatch(r"[A-Z0-9_]{1,64}", code) for code in errors)):
            raise ValueError("Invalid or duplicate inference record")
        found[index] = record
    if len(found) != len(entries):
        raise ValueError("Inference must account for every row, including explicit technical failures")
    return [found[index] for index in range(len(entries))]


def transitions(rows, before, after):
    groups = defaultdict(list)
    for row, old, new in zip(rows, before, after, strict=True):
        groups[(old, new)].append(row["weight"])
    return [{"from": a, "to": b, "rows": len(weights), "weight": math.fsum(weights)}
            for (a, b), weights in sorted(groups.items())]


def outcome(record, human):
    if record["classification"] is None:
        return "failed"
    if record["classification"] == human:
        return "correct"
    return "false_negative" if human == "PER" else "false_positive"


def compare(rows, labels, v1, v2):
    paired = [index for index, (a, b) in enumerate(zip(v1, v2, strict=True))
              if a["classification"] in LABELS and b["classification"] in LABELS]
    subset = [[items[i] for i in paired] for items in (rows, labels, v1, v2)]
    return {
        "v1": metrics(rows, labels, v1), "v2": metrics(rows, labels, v2),
        "paired_classified": {
            "v1": metrics(subset[0], subset[1], subset[2]), "v2": metrics(subset[0], subset[1], subset[3]),
            "excluded_v1_failed": sum(row["classification"] is None for row in v1),
            "excluded_v2_failed": sum(row["classification"] is None for row in v2),
            "excluded_either_failed": len(rows) - len(paired),
        },
        "error_transitions": transitions(rows, [outcome(row, label) for row, label in zip(v1, labels)],
                                         [outcome(row, label) for row, label in zip(v2, labels)]),
    }


def evaluate(cohort, cohort_sha256, first, second, adjudication):
    if (first.get("engine") != "v1" or second.get("engine") != "v2"
            or first.get("cohort_sha256") != cohort_sha256 or second.get("cohort_sha256") != cohort_sha256
            or any(not first.get(key) or first[key] != second.get(key)
                   for key in ("media_sha256", "environment", "model_revisions", "source_sha256", "commit"))):
        raise ValueError("V1 and V2 require the same frozen cohort, media, runtime, GPU and source")
    v1, v2 = (prediction_rows(run["rows"], cohort) for run in (first, second))
    rows = cohort["entries"]
    label_sets, state = labels_for(cohort, adjudication)
    providers = defaultdict(list)
    for index, row in enumerate(rows):
        providers[row["source"]["provider"]].append(index)
    def classifications(items):
        return [row["classification"] or "failed" for row in items]
    studies = {}
    for name, labels in label_sets.items():
        studies[name] = compare(rows, labels, v1, v2)
        studies[name]["providers"] = {
            provider: compare(*[[items[i] for i in indices] for items in (rows, labels, v1, v2)])
            for provider, indices in sorted(providers.items())
        }
    return {
        "cohort_sha256": cohort_sha256, "media_sha256": first["media_sha256"],
        "adjudication": state, "label_sets": studies,
        "historical_v1_to_rerun": transitions(rows, [row["historical_v1"] for row in rows], classifications(v1)),
        "v1_to_v2": transitions(rows, classifications(v1), classifications(v2)),
        "technical_errors": {name: dict(Counter(code for row in records for code in set(row["errors"])))
                             for name, records in (("v1", v1), ("v2", v2))},
        "runs": {item["engine"]: {key: value for key, value in item.items() if key != "rows"}
                 for item in (first, second)},
    }
