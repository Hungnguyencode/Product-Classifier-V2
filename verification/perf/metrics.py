"""Quality and cost metrics against human-verified labels, with a hard calibration/test separation.

Ground truth is read-only input. Model output (including V2) is never accepted as ground truth.
Failed or missing predictions are reported as uncovered, never silently counted as FIX or dropped.
"""

import csv
from pathlib import Path

LABELS = ("PER", "FIX")
SPLITS = ("calibration", "test")


def load_truth(path):
    """CSV with columns row_index,label,split. Labels must be human-verified PER/FIX."""
    truth = {}
    with Path(path).open(newline="", encoding="utf-8") as stream:
        for line in csv.DictReader(stream):
            index, label, split = int(line["row_index"]), line["label"].strip(), line["split"].strip()
            if label not in LABELS or split not in SPLITS:
                raise ValueError("Truth labels must be PER/FIX and splits calibration/test")
            if index in truth:
                raise ValueError("Duplicate truth row")
            truth[index] = (label, split)
    ids = {split: {i for i, (_, s) in truth.items() if s == split} for split in SPLITS}
    if not ids["calibration"] or not ids["test"]:
        raise ValueError("Both a calibration and a test split are required")
    if ids["calibration"] & ids["test"]:
        raise ValueError("Calibration and test splits overlap")
    return truth


def _f1(precision, recall):
    return 0.0 if precision + recall == 0 else 2 * precision * recall / (precision + recall)


def score(results, truth, split="test"):
    """PER precision/recall/F1 and Macro-F1 on one split. Thresholds must never be tuned on ``test``."""
    predicted = {row["row_index"]: row for row in results}
    cohort = {i: label for i, (label, s) in truth.items() if s == split}
    matrix = {(a, p): 0 for a in LABELS for p in LABELS}
    uncovered = {label: 0 for label in LABELS}
    for index, actual in cohort.items():
        row = predicted.get(index)
        if row is None or row["status"] != "completed" or row["classification"] not in LABELS:
            uncovered[actual] += 1
        else:
            matrix[(actual, row["classification"])] += 1
    covered = sum(matrix.values())
    per = {}
    for label in LABELS:
        tp = matrix[(label, label)]
        fp = sum(matrix[(other, label)] for other in LABELS if other != label)
        fn = sum(matrix[(label, other)] for other in LABELS if other != label)
        precision = tp / (tp + fp) if tp + fp else 0.0
        recall = tp / (tp + fn) if tp + fn else 0.0
        per[label] = {"precision": precision, "recall": recall, "f1": _f1(precision, recall),
                      "recall_all_cohort": tp / (tp + fn + uncovered[label]) if tp + fn + uncovered[label] else 0.0}
    return {"split": split, "cohort": len(cohort), "covered": covered, "coverage": covered / len(cohort),
            "uncovered": uncovered, "confusion": {f"{a}->{p}": n for (a, p), n in matrix.items()},
            "per": per, "macro_f1": sum(item["f1"] for item in per.values()) / 2,
            "accuracy": (matrix[("PER", "PER")] + matrix[("FIX", "FIX")]) / covered if covered else 0.0}


def gpu_summary(samples):
    values = sorted(s["utilization_pct"] for s in samples if s.get("utilization_pct") is not None)
    if not values:
        return None
    memory = [s["device_memory_mib"] for s in samples if s.get("device_memory_mib") is not None]
    return {"samples": len(values), "mean_pct": sum(values) / len(values), "p95_pct": values[(len(values) * 95 + 99) // 100 - 1],
            "max_pct": values[-1], "share_ge_50pct": sum(v >= 50 for v in values) / len(values),
            "peak_memory_mib": max(memory) if memory else None, "rss_mib": _rss(samples)}


def _rss(samples):
    """Process RSS during the arm: a leak shows as a rising first -> last across arms, not only a higher max."""
    rss = [s["rss_mib"] for s in samples if s.get("rss_mib") is not None]
    return {"first": rss[0], "last": rss[-1], "max": max(rss)} if rss else None


def cost_report(worker_seconds, rows, usd_per_hour):
    """Cost from an explicit hourly rate supplied by the operator; no price is assumed here."""
    usd = worker_seconds / 3600 * usd_per_hour
    return {"usd_per_hour": usd_per_hour, "worker_seconds": worker_seconds, "usd_total": usd,
            "usd_per_1000_rows": usd / rows * 1000 if rows else None}


def fallback_rate(router_counts):
    """Share of artwork decisions that still needed Qwen. No router means every artwork used Qwen."""
    if not router_counts:
        return 1.0
    routed = router_counts.get("routed_fix", 0)
    asked = sum(n for key, n in router_counts.items() if key != "routed_fix" and not key.startswith("shadow_"))
    return asked / (routed + asked) if routed + asked else 1.0
