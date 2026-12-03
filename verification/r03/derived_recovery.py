"""Prepare and reconcile a separate V2 Recovery result from a completed local C05 job."""

import argparse
import csv
import json
from pathlib import Path

from product_classifier.config import SOURCE_FIELDS
from product_classifier.io import export_results
from product_classifier.production import ProductionBackend
from product_classifier.production_media import approved_target
from product_classifier.production_recovery import needs_media_recovery
from product_classifier.remote_artifacts import counts, json_bytes, sha256


def _original(job_dir):
    backend = ProductionBackend(job_dir, None)
    job = backend.status()
    snapshot = backend._input(job)
    if job["state"] != "COMPLETED" or job.get("provider") != "modal":
        raise ValueError("A verified completed Modal job is required")
    archive = backend._verified_path(job)
    _, _, results = backend._validated(archive, job)
    frozen = json.loads(snapshot)
    identity = {"job_id": job["job_id"], "input_sha256": sha256(snapshot),
                "archive_sha256": sha256(archive.read_bytes()), "row_count": len(results)}
    return job, frozen, results, identity


def _has_authorized_source(row, hosts):
    for url in row["designs"].split("|") + [row["thumbnail"]]:
        try:
            approved_target(url.strip(), hosts)
        except ValueError:
            continue
        return True
    return False


def prepare(job_dir, output, *, legacy_dir=None, limit=None):
    job, snapshot, results, identity = _original(job_dir)
    rows = snapshot["rows"]
    # RC.14 retained aggregate media errors only. These indices are candidates for
    # an authorized probe, not proven transient failures or approved uploads.
    indices = [r["row_index"] for r in results if needs_media_recovery(r)
               and _has_authorized_source(rows[r["row_index"]], job["media_hosts"])]
    if not indices:
        raise ValueError("No candidate technical failures have an approved HTTPS reference")
    if limit is not None:
        if type(limit) is not int or not 1 <= limit <= len(indices) or legacy_dir is None:
            raise ValueError("A bounded pilot requires the verified V1 Final records")
        legacy = {}
        for name in ("final_personalized.csv", "final_fixed.csv", "final_failed.csv"):
            with (legacy_dir / name).open(encoding="utf-8-sig", newline="") as stream:
                prefix = stream.readline()
                stream.seek(0)
                for record in csv.DictReader(stream, delimiter=";" if ";" in prefix else ","):
                    i = int(record["row_index"])
                    if i in legacy:
                        raise ValueError("V1 Final has duplicate source coordinates")
                    legacy[i] = record
        if set(legacy) != set(range(len(rows))) or any(
                legacy[i]["provider"] != rows[i]["provider"] for i in legacy):
            raise ValueError("V1 Final does not match the original source coordinates")
        def priority(i):
            stage = legacy[i]["postprocess_stage"]
            rank = {"final_round_recovered": 0, "failed_recovered": 1}.get(stage, 2)
            return rank, rows[i]["provider"].lower() != "mww", i
        indices = sorted(sorted(indices, key=priority)[:limit])
    output.mkdir(parents=True, exist_ok=False)
    candidate = output / "candidates.csv"
    with candidate.open("x", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, SOURCE_FIELDS, delimiter=";")
        writer.writeheader()
        writer.writerows(rows[i] for i in indices)
    (output / "mapping.json").write_bytes(json_bytes({
        "origin": identity, "source_indices": indices, "candidates_sha256": sha256(candidate.read_bytes()),
    }))
    return {"original": counts(results), "candidates": len(indices),
            "mww_candidates": sum(rows[i]["provider"].lower() == "mww" for i in indices)}


def merge(job_dir, prepared, verified_retry_dir, output, *, start=1):
    job, snapshot, original, identity = _original(job_dir)
    plan = json.loads((prepared / "mapping.json").read_bytes())
    indices = plan["source_indices"]
    if (plan["origin"] != identity or sha256((prepared / "candidates.csv").read_bytes()) != plan["candidates_sha256"]
            or indices != sorted(set(indices)) or any(type(i) is not int or not 0 <= i < len(original)
                                                     for i in indices)):
        raise ValueError("Derived mapping or original artifact changed")
    retry_job, retry_input, recovered, retry_identity = _original(verified_retry_dir)
    if (retry_job.get("modal_connection", {}).get("workspace") != job["modal_connection"]["workspace"]
            or retry_job["modal_deployment"] != job["modal_deployment"]
            or retry_job.get("qwen_devices") != job.get("qwen_devices")
            or not set(retry_job["media_hosts"]).issubset(job["media_hosts"])):
        raise ValueError("Derived Recovery must use the original workspace, device and media scope")
    if type(start) is not int or not 1 <= start <= len(indices) - len(recovered) + 1:
        raise ValueError("Invalid one-based candidate start row")
    selected = indices[start - 1:start - 1 + len(recovered)]
    rows = snapshot["rows"]
    if retry_input["rows"] != [rows[i] for i in selected] or any(
            not needs_media_recovery(original[i]) for i in selected):
        raise ValueError("Retry input does not match original failed products")
    selection = retry_input.get("selection")
    if selection is not None and selection.get("source_data_rows") != list(range(start, start + len(selected))):
        raise ValueError("Retry source coordinates do not match the frozen candidate range")
    derived = original.copy()
    for old_index, new in zip(selected, recovered, strict=True):
        if new["status"] == "completed":
            derived[old_index] = dict(new, row_index=old_index)
    output.mkdir(parents=True, exist_ok=False)
    exports = export_results(rows, derived, output, selection=snapshot.get("selection"))
    report = {"original": identity, "retry": retry_identity, "before": counts(original),
              "after": counts(derived), "retried": len(selected),
              "recovered": sum(a != b for a, b in zip(original, derived, strict=True))}
    report["exports"] = {p.name: sha256(p.read_bytes()) for p in exports.files.values()}
    (output / "derived.json").write_bytes(json_bytes(report))
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("original", type=Path)
    commands = parser.add_subparsers(dest="action", required=True)
    prep = commands.add_parser("prepare")
    prep.add_argument("output", type=Path)
    prep.add_argument("--legacy-dir", type=Path)
    prep.add_argument("--limit", type=int)
    combine = commands.add_parser("merge")
    for name in ("prepared", "retry", "output"):
        combine.add_argument(name, type=Path)
    combine.add_argument("--start", type=int, default=1)
    args = parser.parse_args()
    result = (prepare(args.original, args.output, legacy_dir=args.legacy_dir, limit=args.limit) if args.action == "prepare"
              else merge(args.original, args.prepared, args.retry, args.output, start=args.start))
    print(json.dumps(result))


if __name__ == "__main__":
    main()
