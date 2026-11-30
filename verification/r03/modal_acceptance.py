"""Read local C05 Modal receipts and verify the four-row operational smoke."""

import argparse
import json
import re
from pathlib import Path

from product_classifier.input_selection import select_products
from product_classifier.io import EXPORT_COLUMNS, TRACE_COLUMNS, prepare_export_rows, read_products, source_trace
from product_classifier.production import ProductionBackend
from product_classifier.remote_artifacts import sha256
from product_classifier.ui_backend import AdminRemoteConfig
from verification.c07.smoke import check_exports

EXPORTS = {
    "personalized_csv": "Personalized.csv", "fixed_csv": "Fixed.csv", "failed_csv": "Failed.csv",
    "combined_csv": "Combined.csv", "combined_xlsx": "Combined.xlsx",
}


def reconcile(root, job_id, admin_file, evidence, csv, xlsx, downloads, *, selection_request=None):
    if not re.fullmatch(r"[0-9a-f]{16}", job_id):
        raise ValueError("Invalid C05 job id")
    matches = [path for path in (root / "c05_jobs").glob("*/job.json")
               if json.loads(path.read_bytes())["job_id"] == job_id]
    if len(matches) != 1:
        raise ValueError("Expected one local C05 job directory")
    config = AdminRemoteConfig.load(admin_file).to_production_config()
    if config is None or config.provider != "modal":
        raise ValueError("Expected the approved Modal profile")
    backend = ProductionBackend(matches[0].parent, config)
    job = backend._authorize()
    if not job.get("modal_call_id") or not job.get("modal_artifact_sha256"):
        raise ValueError("No verified Modal receipt")
    data = backend._input(job)
    snapshot = json.loads(data)
    rows = snapshot["rows"]
    selection = None
    if selection_request is None:
        csv_rows, xlsx_rows = read_products(csv).rows, read_products(xlsx).rows
        if len(rows) != 4:
            raise ValueError("Expected the four historical G5-A rows")
    else:
        expected = select_products(xlsx, selection_request)
        selection = expected.selection
        selected_range = {key: selection[key] for key in ("start_row", "end_row")}
        csv_rows = select_products(csv, selected_range).rows
        xlsx_rows = expected.rows
    total = len(rows)
    if total <= 2 or rows != csv_rows or rows != xlsx_rows or snapshot.get("selection") != selection:
        raise ValueError("CSV, XLSX and C05 snapshot must match exactly")
    if sha256((backend.root / "bundle.json").read_bytes()) != job["bundle_sha256"]:
        raise ValueError("Local worker bundle mismatch")
    if downloads is None:
        first, _, prior = backend._validated(backend.root / "result-a1.zip", job)
        if (job["attempt"] != 1 or job["state"] != "PARTIAL"
                or (first["processed"], first["pending"], first["devices"]) != (2, total - 2, [0])
                or [row["row_index"] for row in prior] != [0, 1]):
            raise ValueError(f"Expected PARTIAL 2/{total} on CUDA:0")
        with evidence.open("xb") as stream:
            stream.write(matches[0].read_bytes())
        print(f"Verified PARTIAL 2/{total} and saved the first receipt.")
        return

    first = json.loads(evidence.read_bytes())
    partial, _, prior = backend._validated(backend.root / "result-a1.zip", first)
    final, _, results = backend._validated(backend.root / "result-a2.zip", job)
    names = ("job_id", "input_sha256", "bundle_sha256", "modal_deployment", "modal_function_id", "provider")
    if (first["attempt"] != 1 or first["state"] != "PARTIAL" or job["attempt"] != 2 or job["state"] != "COMPLETED"
            or any(first[name] != job[name] for name in names) or first["modal_call_id"] == job["modal_call_id"]
            or final["parent_checkpoint_sha256"] != partial["checkpoint_sha256"]
            or (partial["processed"], partial["pending"], partial["devices"]) != (2, total - 2, [0])
            or (final["processed"], final["pending"], final["devices"]) != (total, 0, [0])
            or [r["row_index"] for r in results] != list(range(total))
            or [r["row_index"] for r in prior] != [0, 1] or results[:2] != prior):
        raise ValueError("Attempts failed checkpoint or row reconciliation")
    if any(row["status"] != "completed" or row["errors"]
           or row["source_used"] != ("design" if rows[i]["designs"].strip() else "thumbnail")
           for i, row in enumerate(results)):
        raise ValueError("G5-A did not complete through the expected media sources")
    files = {key: downloads / name for key, name in EXPORTS.items()}
    buckets = prepare_export_rows(rows, results)
    for row in buckets["combined"]:
        row.update(source_trace(selection, row["row_index"]))
    columns = EXPORT_COLUMNS + TRACE_COLUMNS if selection is not None else EXPORT_COLUMNS
    print(json.dumps({"status": "verified", "counts": final["counts"],
                      "input_sha256": job["input_sha256"], "bundle_sha256": job["bundle_sha256"],
                      "archive_sha256": [first["modal_artifact_sha256"], job["modal_artifact_sha256"]],
                      "checkpoint_sha256": [partial["checkpoint_sha256"], final["checkpoint_sha256"]],
                      "exports": check_exports(files, buckets, columns=columns)}, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("root", "admin", "evidence", "csv", "xlsx"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    parser.add_argument("--job-id", required=True)
    parser.add_argument("--downloads", type=Path, help="Omit when saving the first verified receipt")
    parser.add_argument("--selection", type=Path, help="JSON request for the worksheet and range used by the UI")
    args = parser.parse_args()
    try:
        request = json.loads(args.selection.read_text(encoding="utf-8-sig")) if args.selection is not None else None
        if args.selection is not None and not isinstance(request, dict):
            raise ValueError("Expected a selection request object")
        reconcile(args.root, args.job_id, args.admin, args.evidence, args.csv, args.xlsx, args.downloads,
                  selection_request=request)
    except (OSError, ValueError, TypeError, KeyError, RuntimeError) as exc:
        parser.exit(1, f"Modal smoke reconciliation failed ({type(exc).__name__}). Check private receipts and exports.\n")


if __name__ == "__main__":
    main()
