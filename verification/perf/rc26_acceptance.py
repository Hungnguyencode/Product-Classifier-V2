"""RC.26 final acceptance on existing local Desktop jobs (read only, offline, aggregates only).

Checks, for the final production run (a full job plus an additional Recovery job made from its Failed.csv):

* integrity of every job: completed state, one result per input row (no missing or duplicated ``row_index``),
  counts equal to ``job.json``/``summary.json``, export manifest and archive SHA-256, business classes only;
* reconciliation of the Recovery job to the full job by original product identity: the Recovery input must be,
  row for row and in order, exactly the full job's failed rows (all six input fields), so every Recovery result
  is merged onto exactly one original row and only onto a failed one;
* per-row transitions (PER/FIX/FAILED) between the historical and the final result, on the same input
  (``input_sha256`` must match);
* quality against the immutable human labels (``qa_audit``), for the historical and the final result, with and
  without the additional Recovery;
* the five export files of each final job, row by row against the verified archive.

Prints JSON aggregates only: no title, URL or other customer text leaves this process. Nothing is written.

    python -m verification.perf.rc26_acceptance --jobs-dir <...\\c05_jobs> --full c05_x --recovery c05_y \\
        --hist-full c05_a --hist-recovery c05_b [--benchmark c05_c] [--labels <Blind_600.xlsx>]
"""

import argparse
import collections
import csv
import hashlib
import json
import os
import sys
import zipfile

from . import qa_audit

FIELDS = ("provider", "title", "product_type", "size", "thumbnail", "designs")
STATES = ("PER", "FIX", "FAILED")


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def outcome(row):
    return row["classification"] if row["status"] == "completed" else "FAILED"


def load(folder):
    """Job metadata, input rows and verified result rows (ordered by ``row_index``) of one local job."""
    with open(os.path.join(folder, "job.json"), encoding="utf-8") as stream:
        job = json.load(stream)
    with open(os.path.join(folder, "input.json"), encoding="utf-8") as stream:
        inputs = json.load(stream)["rows"]
    archive = qa_audit.result_archive(folder)
    with zipfile.ZipFile(archive) as bundle:
        rows = json.loads(bundle.read("rows.json"))
        summary = json.loads(bundle.read("summary.json"))
    return {"folder": folder, "job": job, "inputs": inputs, "rows": rows, "summary": summary, "archive": archive}


def integrity(data):
    """Defects of one job (empty list when sound) and its counts."""
    job, rows, inputs, summary = data["job"], data["rows"], data["inputs"], data["summary"]
    defects = []
    indices = [row["row_index"] for row in rows]
    if job.get("state") != "COMPLETED":
        defects.append("state")
    if len(inputs) != job.get("row_count") or len(rows) != len(inputs):
        defects.append("row_count")
    if sorted(indices) != list(range(len(inputs))):
        defects.append("row_index_set")  # Missing or duplicated rows.
    counts = collections.Counter(outcome(row) for row in rows)
    expected = {"PER": job["result"]["counts"]["PER"], "FIX": job["result"]["counts"]["FIX"],
                "FAILED": job["result"]["counts"]["failed"]}
    if {k: counts.get(k, 0) for k in STATES} != expected:
        defects.append("counts_vs_job")
    if summary.get("counts") != job["result"]["counts"] or summary.get("job_id") != job.get("job_id"):
        defects.append("summary_vs_job")
    if summary.get("input_sha256") != job.get("input_sha256") or summary.get("processed") != len(inputs):
        defects.append("summary_input")
    for row in rows:
        if row["status"] == "completed" and row["classification"] not in ("PER", "FIX"):
            defects.append("non_business_label")
            break
        if row["status"] == "failed" and (row["classification"] is not None or not row["errors"]):
            defects.append("failed_row_shape")
            break
        if row["status"] not in ("completed", "failed"):
            defects.append("status")
            break
    manifest_path = os.path.join(data["folder"], "exports", ".export_manifest.json")
    archive_sha = sha256_file(data["archive"])
    if os.path.exists(manifest_path):
        with open(manifest_path, encoding="utf-8") as stream:
            manifest = json.load(stream)
        if manifest.get("archive_sha256") != archive_sha or manifest.get("job_id") != job.get("job_id"):
            defects.append("export_manifest")
    if job.get("modal_artifact_sha256") and job["modal_artifact_sha256"] != archive_sha:
        defects.append("artifact_sha256")
    result = job["result"]
    return defects, {"rows": len(rows), **{k: counts.get(k, 0) for k in STATES},
                     "worker_seconds": round(result.get("elapsed_seconds") or 0, 1),
                     "setup_seconds": round(result.get("setup_seconds") or 0, 1),
                     "deployment_version": (job.get("modal_connection") or {}).get("deployment_version"),
                     "bundle_sha256": job.get("bundle_sha256"), "attempt": job.get("attempt")}


def by_index(rows):
    return {row["row_index"]: row for row in rows}


def reconcile(full, recovery):
    """Map Recovery rows onto the full job's failed rows. Returns (mapping {recovery index: full index}, defects)."""
    failed = [row["row_index"] for row in sorted(full["rows"], key=lambda r: r["row_index"]) if row["status"] == "failed"]
    defects = []
    if len(failed) != len(recovery["inputs"]):
        defects.append("recovery_row_count")
    mapping = {}
    for position, (source, original) in enumerate(zip(recovery["inputs"], failed)):
        if any(str(source.get(f, "")) != str(full["inputs"][original].get(f, "")) for f in FIELDS):
            defects.append("identity_mismatch")
            break
        mapping[position] = original
    if len(set(mapping.values())) != len(mapping):
        defects.append("duplicate_mapping")
    return mapping, defects


def merge(full, recovery, mapping):
    """Final per-row outcome: the full job, with each Recovery result replacing its (failed) original row."""
    merged = {index: dict(row) for index, row in by_index(full["rows"]).items()}
    rec = by_index(recovery["rows"])
    changed = 0
    for position, original in mapping.items():
        if merged[original]["status"] != "failed":
            raise ValueError("Recovery would overwrite a classified row")
        if rec[position]["status"] == "completed":
            merged[original] = {**rec[position], "row_index": original}
            changed += 1
    return merged, changed


def transitions(before, after):
    table = collections.Counter((outcome(before[i]), outcome(after[i])) for i in before)
    return {f"{a}->{b}": table.get((a, b), 0) for a in STATES for b in STATES}


def as_job(inputs, merged):
    """``qa_audit``-style ``{key: [rows]}`` of a merged result."""
    job = collections.defaultdict(list)
    for index, row in merged.items():
        source = inputs[index]
        job[qa_audit.key(source["title"], source["designs"], source["thumbnail"])].append(row)
    return job


def check_exports(data):
    """Row-by-row check of the five exports of one job against its verified archive."""
    folder = os.path.join(data["folder"], "exports")
    rows = by_index(data["rows"])
    defects = []
    seen = {}
    buckets = {"Personalized.csv": "PER", "Fixed.csv": "FIX", "Failed.csv": "FAILED", "Combined.csv": None}
    for name, state in buckets.items():
        with open(os.path.join(folder, name), encoding="utf-8-sig", newline="") as stream:
            table = list(csv.DictReader(stream, delimiter=";"))
        seen[name] = len(table)
        expected = sorted(i for i, row in rows.items() if state is None or outcome(row) == state)
        if [int(line["row_index"]) for line in table] != expected:
            defects.append(f"{name}:rows")
            continue
        for line in table:
            row = rows[int(line["row_index"])]
            source = data["inputs"][int(line["row_index"])]
            if (line["status"] != row["status"] or (line["classification"] or None) != row["classification"]
                    or any(line[f] != sanitize(source.get(f, "")) for f in FIELDS)):
                defects.append(f"{name}:content")
                break
            if any(value.lstrip(" \t\r\n")[:1] in "=+-@" and value[:1] != "'" and value.lstrip(" \t\r\n")
                   for value in line.values() if value):
                defects.append(f"{name}:formula_injection")
                break
    import openpyxl

    sheet = openpyxl.load_workbook(os.path.join(folder, "Combined.xlsx"), read_only=True).active
    lines = sheet.iter_rows(values_only=True)
    header = list(next(lines))
    position = {name: header.index(name) for name in ("row_index", "status", "classification")}
    xlsx = [(int(line[position["row_index"]]), line[position["status"]], line[position["classification"]] or None)
            for line in lines]
    seen["Combined.xlsx"] = len(xlsx)
    if xlsx != [(i, rows[i]["status"], rows[i]["classification"]) for i in sorted(rows)]:
        defects.append("Combined.xlsx:content")
    return defects, seen


def sanitize(value):
    from product_classifier.io import sanitize_cell

    return sanitize_cell(value)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--jobs-dir", required=True)
    parser.add_argument("--full", required=True)
    parser.add_argument("--recovery", required=True)
    parser.add_argument("--hist-full", required=True)
    parser.add_argument("--hist-recovery", required=True)
    parser.add_argument("--benchmark")
    parser.add_argument("--labels")
    args = parser.parse_args(argv)
    path = lambda name: os.path.join(args.jobs_dir, name)  # noqa: E731
    jobs = {"final_full": load(path(args.full)), "final_recovery": load(path(args.recovery)),
            "hist_full": load(path(args.hist_full)), "hist_recovery": load(path(args.hist_recovery))}
    if args.benchmark:
        jobs["v19_benchmark_816"] = load(path(args.benchmark))
    out = {"jobs": {}, "defects": {}}
    for name, data in jobs.items():
        defects, info = integrity(data)
        out["jobs"][name] = info
        out["defects"][name] = defects
    if jobs["final_full"]["job"]["input_sha256"] != jobs["hist_full"]["job"]["input_sha256"]:
        out["defects"]["same_input"] = ["input_sha256"]
    final_map, final_defects = reconcile(jobs["final_full"], jobs["final_recovery"])
    hist_map, hist_defects = reconcile(jobs["hist_full"], jobs["hist_recovery"])
    out["defects"]["final_reconcile"], out["defects"]["hist_reconcile"] = final_defects, hist_defects
    final, final_changed = merge(jobs["final_full"], jobs["final_recovery"], final_map)
    hist, hist_changed = merge(jobs["hist_full"], jobs["hist_recovery"], hist_map)
    full_final, full_hist = by_index(jobs["final_full"]["rows"]), by_index(jobs["hist_full"]["rows"])
    total = len(final)
    for name, merged, changed in (("final_combined", final, final_changed), ("hist_combined", hist, hist_changed)):
        counts = collections.Counter(outcome(row) for row in merged.values())
        out["jobs"][name] = {"rows": len(merged), **{k: counts.get(k, 0) for k in STATES},
                             "recovered_merged": changed,
                             "coverage": round((counts["PER"] + counts["FIX"]) / total, 4)}
    out["recovered_rows"] = {"final": sorted(collections.Counter(outcome(final[i]) for i in final_map.values()
                                                                if final[i]["status"] == "completed").items())}
    out["transitions"] = {"hist_full->final_full": transitions(full_hist, full_final),
                          "hist_combined->final_combined": transitions(hist, final)}
    if args.labels:
        truth = qa_audit.load_labels(args.labels)
        inputs = jobs["final_full"]["inputs"]
        report = qa_audit.report(truth, {"hist_full": as_job(inputs, full_hist), "hist_combined": as_job(inputs, hist),
                                         "final_full": as_job(inputs, full_final),
                                         "final_combined": as_job(inputs, final)})
        out["quality"] = report
    out["exports"] = {}
    for name in ("final_full", "final_recovery"):
        defects, seen = check_exports(jobs[name])
        out["exports"][name] = {"defects": defects, "rows": seen}
    out["accepted"] = not any(out["defects"].values()) and not any(e["defects"] for e in out["exports"].values())
    sys.stdout.write(json.dumps(out, indent=1, sort_keys=True) + "\n")
    return 0 if out["accepted"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
