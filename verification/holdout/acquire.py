"""Verify the existing H01 draw and prepare a private, cache-first media plan."""

import argparse
import json
import math
from collections import Counter
from pathlib import Path
from urllib.parse import urlsplit

from product_classifier.remote_artifacts import json_bytes, sha256
from verification.c08.benchmark import read_document, write_document
from verification.c08.media_snapshot import eligibility, freeze, inventory, reference_report
from verification.holdout.sampling import ALLOCATION, ARMS, DESIGN, validate_design


def review(work, expected_cohort):
    cohort, digest = read_document(work / "cohort.json", expected_cohort)
    protocol, protocol_sha = read_document(work / "protocol.json")
    saved_inventory, inventory_sha = read_document(work / "inventory.json")
    reserves, reserves_sha = read_document(work / "reserves.json")
    rows = cohort["entries"]
    strata = protocol["strata"]
    counts = Counter(entry["historical"] for entry in rows)
    if (cohort["kind"] != "independent_holdout" or protocol["design"] != DESIGN
            or protocol["identity"]["policies"] != ARMS or counts != ALLOCATION
            or protocol["allocation"] != ALLOCATION or saved_inventory != reference_report(cohort, digest)):
        raise ValueError("Cohort, protocol or inventory differs from H01")
    validate_design(rows, protocol)
    reserve_ids = [index for group in reserves.values() for index in group]
    if (reserves.keys() != strata.keys()
            or any(len(reserves[key]) != value["N"] - value["n"] for key, value in strata.items())
            or any(type(index) is not int or not 0 <= index < protocol["audit"]["source_rows"] for index in reserve_ids)
            or len(set(reserve_ids)) != len(reserve_ids)
            or set(reserve_ids).intersection(row["original_row_index"] for row in rows)):
        raise ValueError("Reserve identifiers or counts do not reconcile")
    urls, refs = inventory(cohort)
    # IDs and references are sufficient; keep URL paths/queries in cohort.json only.
    plan = {}
    for url, key in urls.items():
        parsed = urlsplit(url)
        plan[key] = {"scheme": parsed.scheme, "host": parsed.hostname, "references": refs[key],
                     "cache_stem": key, "acquisition": "approved_cache_first" if parsed.scheme == "https"
                     else "approved_cache_only"}
    return cohort, protocol, {"cohort_sha256": digest, "protocol_sha256": protocol_sha,
                              "inventory_sha256": inventory_sha, "reserves_sha256": reserves_sha,
                              "summary": {"products": len(rows), "population": protocol["population"],
                                          "strata": len(strata), "reserve_rows": len(reserve_ids),
                                          "weight_sum": math.fsum(row["weight"] for row in rows),
                                          "media_ids": len(plan), "references": sum(map(len, refs.values())),
                                          "hosts": len({row["host"] for row in plan.values() if row["host"]}),
                                          "schemes": dict(Counter(row["scheme"] for row in plan.values()))},
                              "media_plan": plan}


def collect(cohort, protocol, digest, scope, media_dir, *, fetch=False):
    confirmation = scope.get("sampling_confirmation")
    if (not isinstance(confirmation, dict)
            or not protocol.get("po_sampling_reference")
            or confirmation.get("reference") != protocol["po_sampling_reference"]
            or not isinstance(confirmation.get("evidence_reference"), str)
            or not confirmation["evidence_reference"].strip()):
        raise ValueError("Obtain written PO confirmation of the existing sampling reference before media access")
    _, refs = inventory(cohort)
    eligibility(scope, digest, refs)
    return freeze(cohort, digest, scope, media_dir, fetch_missing=fetch, fetch_workers=8 if fetch else 1)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--cohort-sha256", required=True)
    actions = parser.add_subparsers(dest="action", required=True)
    planner = actions.add_parser("plan")
    planner.add_argument("--out", type=Path, required=True)
    collection = actions.add_parser("collect")
    collection.add_argument("--scope", type=Path, required=True)
    collection.add_argument("--media-dir", type=Path, required=True)
    collection.add_argument("--fetch-missing", action="store_true")
    args = parser.parse_args()
    try:
        cohort, protocol, plan = review(args.work, args.cohort_sha256)
        if args.action == "plan":
            write_document(args.out, plan)
            print(json.dumps(plan["summary"]))
            return
        output = args.work / "media.json"
        if output.exists():
            raise FileExistsError("media.json is already frozen")
        scope, _ = read_document(args.scope)
        manifest = collect(cohort, protocol, plan["cohort_sha256"], scope, args.media_dir,
                           fetch=args.fetch_missing)
        write_document(output, manifest)
        outcomes = Counter(entry.get("reason", entry["status"]) for entry in manifest["entries"].values())
        print(json.dumps({"media_sha256": sha256(json_bytes(manifest)), "outcomes": outcomes}))
    except (OSError, ValueError, KeyError, RuntimeError) as exc:
        parser.exit(1, f"H02: {exc}\n")


if __name__ == "__main__":
    main()
