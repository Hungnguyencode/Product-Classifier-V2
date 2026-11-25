"""Read and reconcile the frozen workbooks and V1 CSVs without copying source files."""

import csv
import io
import math
from collections import Counter
from contextlib import closing

from openpyxl import load_workbook

from product_classifier.config import SOURCE_FIELDS
from product_classifier.dataset import parse_dataset
from product_classifier.media import split_urls
from product_classifier.remote_artifacts import sha256

ORIGINAL = "Product_Classifier_Benchmark_600_Design_Sat_Human_Label.xlsx"
REVIEWED = "Product_Classifier_Benchmark_600_Reviewed_2_labels.xlsx"
ROOT = "merged_designs_02-11-26.csv"
WORKBOOK_HASHES = {
    "original": "ad727444b045a4f5173ad2309bfb9f5b758bf0ea52c4efc9e987451cfc84bf93",
    "reviewed": "8d9e259b71396615797f92efd4605a5211a124e8030856462d8b1991d12f7298",
}
FINAL = {
    "final_personalized.csv": ("classified", "personalized", "PER"),
    "final_fixed.csv": ("classified", "fixed", "FIX"),
    "final_failed.csv": ("failed", "", None),
}
LABELS = ("PER", "FIX")


def sheet_rows(sheet, required):
    values = sheet.values
    headers = next(values)
    if any(headers.count(name) != 1 for name in required):
        raise ValueError(f"C08 missing or duplicate fields in {sheet.title}")
    for values_row in values:
        if any(value is not None for value in values_row):
            yield dict(zip(headers, values_row))


def workbook(data):
    records = {}
    with closing(load_workbook(io.BytesIO(data), read_only=True, data_only=True, keep_links=False)) as book:
        score_fields = ("Sample ID", "row_index", "Provider", "AI LABEL", "HUMAN LABEL", "WEIGHT")
        blind_fields = ("Sample ID", "row_index", "Provider", "HUMAN LABEL", "Design URL gốc")
        blind = {}
        for row in sheet_rows(book["Blind_600"], blind_fields):
            key = row["Sample ID"]
            if not isinstance(key, str) or not key or key in blind:
                raise ValueError("Invalid or duplicate blind Sample ID")
            blind[key] = row
        seen_indices = set()
        for row in sheet_rows(book["Scoring"], score_fields):
            key, index = row["Sample ID"], row["row_index"]
            human = blind.get(key)
            weight = row["WEIGHT"]
            if (human is None or key in records or type(index) is not int or index < 0 or index in seen_indices
                    or not row["Provider"] or row["AI LABEL"] not in LABELS or row["HUMAN LABEL"] not in LABELS
                    or type(weight) not in (float, int) or not math.isfinite(weight) or weight <= 0
                    or any(human[field] != row[field] for field in ("row_index", "Provider", "HUMAN LABEL"))
                    or human["Design URL gốc"] is not None and not isinstance(human["Design URL gốc"], str)):
                raise ValueError("Invalid, duplicate or inconsistent Scoring/Blind row")
            seen_indices.add(index)
            records[key] = {"sample_id": key, "original_row_index": index, "provider": row["Provider"],
                            "historical_v1": row["AI LABEL"], "human": row["HUMAN LABEL"],
                            "weight": weight, "designs": human["Design URL gốc"] or ""}
        if records.keys() != blind.keys():
            raise ValueError("Scoring and Blind cohorts differ")
    return records


def historical(folder, root_rows):
    rows, counts, digests = {}, Counter(), {}
    for name, (status, classification, label) in FINAL.items():
        data = (folder / name).read_bytes()
        digests[name] = sha256(data)
        with io.StringIO(data.decode("utf-8-sig"), newline="") as handle:
            reader = csv.DictReader(handle, delimiter=";")
            for row in reader:
                index = int(row["row_index"])
                if (not 0 <= index < len(root_rows) or index in rows
                        or row["status"] != status or row["classification"] != classification
                        or any(row[field] != root_rows[index][field] for field in SOURCE_FIELDS)):
                    raise ValueError("Final V1 outputs do not reconcile with root CSV")
                rows[index] = label
                if label is not None:
                    counts[label, row["provider"]] += 1
    if len(rows) != len(root_rows):
        raise ValueError("Final V1 outputs omit root CSV indices")
    return rows, counts, digests


def prepare(root, original, reviewed, final_dir):
    datasets, hashes = {}, {}
    for key, path in (("original", original), ("reviewed", reviewed)):
        data = path.read_bytes()
        hashes[key] = sha256(data)
        if hashes[key] != WORKBOOK_HASHES[key]:
            raise ValueError(f"C08 {key} workbook SHA-256 differs from the frozen input")
        datasets[key] = workbook(data)
    a, b = datasets["original"], datasets["reviewed"]
    if a.keys() != b.keys() or len(a) != 600:
        raise ValueError("Expected the same 600 Sample IDs in both workbooks")
    dataset = parse_dataset(root.read_bytes(), root)
    predictions, population, final_hashes = historical(final_dir, dataset.all_rows)
    strata = Counter((item["historical_v1"], item["provider"]) for item in a.values())
    if (Counter(item["historical_v1"] for item in a.values()) != {"PER": 200, "FIX": 400}
            or not math.isclose(math.fsum(item["weight"] for item in a.values()), 3882,
                                rel_tol=0, abs_tol=1e-8)):
        raise ValueError("Historical sample strata or total design weight changed")
    entries, changes = [], []
    subsets = 0
    for job_index, (key, item) in enumerate(a.items()):
        candidate = b[key]
        if any(item[field] != candidate[field] for field in item if field != "human"):
            raise ValueError("Reviewed workbook changed frozen cohort metadata")
        original_index = item["original_row_index"]
        if original_index >= len(dataset.all_rows):
            raise ValueError("Workbook index is outside root CSV")
        source = dataset.all_rows[original_index]
        stratum = item["historical_v1"], item["provider"]
        if (source["provider"] != item["provider"] or predictions[original_index] != item["historical_v1"]
                or not math.isclose(item["weight"], population[stratum] / strata[stratum],
                                    rel_tol=0, abs_tol=1e-10)):
            raise ValueError("Workbook provider, V1 stratum or sampling weight disagrees with final V1 outputs")
        book_urls, root_urls = set(split_urls(item["designs"])), set(split_urls(source["designs"]))
        if not book_urls <= root_urls:
            raise ValueError("Workbook contains design URLs outside the root CSV row")
        subsets += book_urls < root_urls
        entry = {field: item[field] for field in ("sample_id", "original_row_index", "historical_v1", "weight")}
        entry.update(job_row_index=job_index, source=source, original_human=item["human"],
                     proposed_human=candidate["human"])
        entries.append(entry)
        if item["human"] != candidate["human"]:
            changes.append({"sample_id": key, "original_row_index": original_index,
                            "original": item["human"], "proposed": candidate["human"]})
    return {"version": 1, "cohort": "historical_benchmark_600", "entries": entries,
            "source_sha256": {"workbooks": hashes, "root_csv": dataset.dataset_hash, "final_v1": final_hashes},
            "strict_design_subsets": subsets, "proposed_changes": changes}
