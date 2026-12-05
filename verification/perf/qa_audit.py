"""Offline quality audit of local Desktop jobs against the immutable human labels (section 20).

Reads the label workbook (sheet ``Blind_600``) and local job folders (``input.json`` + ``result-a*.zip``), maps every
labelled row to a job row by its exact (title, designs, thumbnail) key (never by position), splits rows into
calibration/test groups that never share a design URL, thumbnail or title (template leakage guard) and scores each
job with ``metrics.score``. Prints aggregates only: no title, URL or other customer text leaves this process.

    python -m verification.perf.qa_audit --labels <Blind_600.xlsx> --jobs-dir <...\\c05_jobs> --job c05_x --job c05_y

Human labels are ground truth and are never modified; model output is never used as a label.
"""

import argparse
import collections
import glob
import hashlib
import json
import math
import os
import sys
import zipfile

from .metrics import LABELS, score

EXCLUDED = frozenset({"S023", "S113", "S567"})  # Pending PO confirmation (section 13.1).
SPLIT_SEED = "pc-v2-qa20-split-1"
HEADERS = {"sample": "Sample ID", "label": "HUMAN LABEL", "title": "Product title", "designs": "Design URL gốc",
           "thumbnail": "Thumbnail URL gốc", "provider": "Provider"}


def norm(value):
    return " ".join(str(value or "").split())


def key(title, designs, thumbnail):
    return norm(title), norm(designs), norm(thumbnail)


def load_labels(path, sheet="Blind_600"):
    import openpyxl

    rows = openpyxl.load_workbook(path, read_only=True)[sheet].iter_rows(values_only=True)
    header = list(next(rows))
    column = {name: header.index(text) for name, text in HEADERS.items()}
    truth = []
    for row in rows:
        sample = row[column["sample"]]
        if sample is None or sample in EXCLUDED:
            continue
        label = norm(row[column["label"]]).upper()
        if label not in LABELS:
            raise ValueError("Human labels must be PER/FIX")
        truth.append({"sample": str(sample), "label": label, "provider": norm(row[column["provider"]]),
                      "key": key(row[column["title"]], row[column["designs"]], row[column["thumbnail"]])})
    if len({item["sample"] for item in truth}) != len(truth):
        raise ValueError("Duplicate sample id")
    return truth


def result_archive(folder):
    """The archive of the job's current attempt, as the app reads it (``result-a{attempt}.zip``).

    Never the lexicographic last file: ``result-a99.zip`` sorts after ``result-a186.zip``.
    """
    job_file = os.path.join(folder, "job.json")
    if os.path.exists(job_file):
        with open(job_file, encoding="utf-8") as stream:
            attempt = json.load(stream).get("attempt")
        if attempt is not None:
            path = os.path.join(folder, f"result-a{int(attempt)}.zip")
            if not os.path.exists(path):
                raise ValueError("Archive of the current attempt is missing")
            return path
    archives = glob.glob(os.path.join(folder, "result-a*.zip"))
    numbered = []
    for path in archives:
        stem = os.path.basename(path)[len("result-a"):-len(".zip")]
        if stem.isdigit():
            numbered.append((int(stem), path))
    if not numbered:
        raise ValueError("Job has no result archive")
    return max(numbered)[1]


def load_job(folder):
    """``{key: [result rows]}`` of one local job (rows of identical input share a key)."""
    with open(os.path.join(folder, "input.json"), encoding="utf-8") as stream:
        inputs = json.load(stream)["rows"]
    with zipfile.ZipFile(result_archive(folder)) as archive:
        results = json.loads(archive.read("rows.json"))
    by_key = collections.defaultdict(list)
    for result in results:
        source = inputs[int(result["row_index"])]
        by_key[key(source["title"], source["designs"], source["thumbnail"])].append(result)
    return by_key


def group_split(truth, seed=SPLIT_SEED):
    """``{sample: "calibration"|"test"}``: rows sharing a design URL, thumbnail or title stay on one side."""
    parent = list(range(len(truth)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    seen = {}
    for index, item in enumerate(truth):
        title, designs, thumbnail = (part.lower() for part in item["key"])
        tokens = [("d", url) for url in designs.split("|") if url] + [("t", thumbnail)] * bool(thumbnail)
        for token in tokens + [("n", title)] * bool(title):
            if token in seen:
                parent[find(index)] = find(seen[token])
            else:
                seen[token] = index
    groups = collections.defaultdict(list)
    for index in range(len(truth)):
        groups[find(index)].append(truth[index]["sample"])
    split = {}
    for members in groups.values():
        digest = hashlib.sha256(f"{seed}|{min(members)}".encode()).digest()[0]
        for sample in members:
            split[sample] = "calibration" if digest % 2 == 0 else "test"
    return split, max((len(m) for m in groups.values()), default=0)


def predictions(truth, job):
    """``{sample: result}`` for labelled rows found in ``job``; ambiguous keys (different outputs) are skipped."""
    found = {}
    for item in truth:
        rows = job.get(item["key"]) or []
        outcomes = {(row["status"], row["classification"]) for row in rows}
        if len(outcomes) == 1:
            found[item["sample"]] = rows[0]
    return found


def mcnemar(truth, first, second):
    """Exact two-sided McNemar on rows both jobs cover: (only first correct, only second correct, p)."""
    b = c = 0
    for item in truth:
        x, y = first.get(item["sample"]), second.get(item["sample"])
        if x is None or y is None:
            continue
        ok_x = x["status"] == "completed" and x["classification"] == item["label"]
        ok_y = y["status"] == "completed" and y["classification"] == item["label"]
        b, c = b + (ok_x and not ok_y), c + (ok_y and not ok_x)
    n = b + c
    p = 1.0 if n == 0 else min(1.0, 2 * sum(math.comb(n, k) for k in range(min(b, c) + 1)) / 2 ** n)
    return {"only_first_correct": b, "only_second_correct": c, "p_value": round(p, 4)}


def report(truth, jobs):
    split, largest = group_split(truth)
    labelled = {item["sample"]: item for item in truth}
    out = {"labels": len(truth), "split": dict(collections.Counter(split.values())), "largest_group": largest,
           "jobs": {}}
    predicted = {}
    for name, job in jobs.items():
        found = predictions(truth, job)
        predicted[name] = found
        index = {sample: i for i, sample in enumerate(sorted(found))}
        results = [{"row_index": index[s], "status": r["status"], "classification": r["classification"]}
                   for s, r in found.items()]
        entry = {"mapped": len(found)}
        for part in ("calibration", "test", "all"):
            cohort = {index[s]: (labelled[s]["label"], "test") for s in found if part == "all" or split[s] == part}
            if cohort:
                metric = score(results, {**cohort, -1: ("FIX", "calibration")}, "test")
                entry[part] = {"cohort": metric["cohort"], "coverage": round(metric["coverage"], 3),
                               "macro_f1": round(metric["macro_f1"], 3),
                               "per_precision": round(metric["per"]["PER"]["precision"], 3),
                               "per_recall": round(metric["per"]["PER"]["recall"], 3),
                               "confusion": metric["confusion"], "uncovered": metric["uncovered"]}
        out["jobs"][name] = entry
    names = list(jobs)
    out["paired"] = {f"{a} vs {b}": mcnemar(truth, predicted[a], predicted[b])
                     for i, a in enumerate(names) for b in names[i + 1:]}
    return out


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--labels", required=True)
    parser.add_argument("--jobs-dir", required=True)
    parser.add_argument("--job", action="append", required=True)
    args = parser.parse_args(argv)
    truth = load_labels(args.labels)
    jobs = {name: load_job(os.path.join(args.jobs_dir, name)) for name in args.job}
    sys.stdout.write(json.dumps(report(truth, jobs), indent=1, sort_keys=True) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
