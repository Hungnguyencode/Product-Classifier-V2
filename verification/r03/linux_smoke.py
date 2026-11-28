"""Prepare and reconcile a new local four-row C05 Linux smoke job."""

import argparse
import json
import tempfile
from pathlib import Path

from product_classifier.io import export_results, prepare_export_rows, read_products
from product_classifier.linux_worker import TARGET, validate_attempt
from product_classifier.media import split_urls
from product_classifier.production import ProductionBackend, ProductionConfig
from product_classifier.production_artifacts import engine_config, read_artifact
from product_classifier.production_worker import prepare_runtime
from product_classifier.remote_artifacts import json_bytes, sha256
from product_classifier.runtime_v2 import MODEL_REVISIONS, load_runtime
from verification.c07.smoke import check_exports


def read_json(path):
    return json.loads(path.read_bytes())


def prepare(root, admin_file, csv_file, xlsx_file):
    admin = ProductionConfig.load(admin_file)
    if not admin.is_authorized() or admin.qwen_devices != (0,):
        raise ValueError("Use actual approvals for this Linux host and CUDA:0")
    rows = read_products(csv_file).rows
    if rows != read_products(xlsx_file).rows or len(rows) != 4:
        raise ValueError("G5-A CSV and XLSX must match on exactly four rows")
    per, fix, multiple, fallback = rows
    first, second = split_urls(per["designs"]), split_urls(fix["designs"])
    if (len(first) != 1 or len(second) != 1 or first == second
            or split_urls(multiple["designs"]) != first + second or fallback["designs"]
            or fallback["thumbnail"] != second[0]
            or any(row["thumbnail"] for row in (per, fix, multiple))):
        raise ValueError("Expected two designs, two-artwork row and thumbnail-only fallback")
    root.mkdir()
    job = ProductionBackend(root, admin).prepare_rows(rows)
    job.update(execution_target=TARGET, attempt=1, max_rows=2, max_seconds=admin.max_seconds)
    (root / "attempt-1.json").write_bytes(json_bytes(job))
    print("Prepared a fresh standalone job with four matching source rows.")


def partial(root, admin_file):
    data = (root / "input.json").read_bytes()
    job = read_json(root / "attempt-1.json")
    validate_attempt(job, data, ProductionConfig.load(admin_file))
    rows = json.loads(data)["rows"]
    archive = root / "result-a1.zip"
    summary, seed, prior = read_artifact(archive, job, rows)
    if (job["attempt"] != 1 or summary.get("devices") != [0]
            or (summary["outcome"], summary["processed"], summary["pending"]) != ("PARTIAL", 2, 2)
            or [row["row_index"] for row in prior] != [0, 1]):
        raise ValueError("Attempt 1 must commit exactly the first two rows on CUDA:0")
    parent = {key: summary[key] for key in ("checkpoint_sha256", "engine_job_id", "runtime")}
    parent.update(attempt=1, archive_sha256=sha256(archive.read_bytes()))
    return job, rows, parent, seed, prior


def resume(root, admin_file):
    job, _, parent, seed, _ = partial(root, admin_file)
    job.update(attempt=2, max_rows=None, resume_from=parent, resume_runtime=parent["runtime"])
    attempt_file, seed_file = root / "attempt-2.json", root / "resume-a2.sqlite3"
    if attempt_file.exists() or seed_file.exists():
        raise ValueError("Resume inputs already exist")
    seed_file.write_bytes(seed)
    with attempt_file.open("xb") as stream:
        stream.write(json_bytes(job))
    print("Verified PARTIAL 2/4 and prepared the resume attempt.")


def verify(root, admin_file):
    first, source, parent, _, prior = partial(root, admin_file)
    job = read_json(root / "attempt-2.json")
    data = (root / "input.json").read_bytes()
    validate_attempt(job, data, ProductionConfig.load(admin_file))
    expected = dict(first, attempt=2, max_rows=None, resume_from=parent, resume_runtime=parent["runtime"])
    if job != expected:
        raise ValueError("Attempt 2 is not bound to the verified first attempt")
    archive = root / "result-a2.zip"
    summary, _, rows = read_artifact(archive, job, source)
    if (summary["outcome"] != "COMPLETED" or summary.get("devices") != [0]
            or summary["runtime"] != parent["runtime"] or summary["processed"] != 4 or summary["pending"] != 0
            or [row["row_index"] for row in rows] != list(range(4)) or rows[:2] != prior):
        raise ValueError("Attempt 2 did not preserve the first two records and complete the four input rows")
    if any(row["status"] != "completed" or row["errors"]
           or row["source_used"] != ("thumbnail" if i == 3 else "design") for i, row in enumerate(rows)):
        raise ValueError("G5-A media or inference did not complete through the expected source")
    exports = export_results(source, rows, root / "exports")
    checked = check_exports(exports.files, prepare_export_rows(source, rows))
    print(json.dumps({"counts": summary["counts"], "both_labels_observed": all(summary["counts"][k] for k in ("PER", "FIX")),
                      "input_sha256": job["input_sha256"], "bundle_sha256": job["bundle_sha256"],
                      "archive_sha256": [parent["archive_sha256"], sha256(archive.read_bytes())],
                      "checkpoint_sha256": [parent["checkpoint_sha256"], summary["checkpoint_sha256"]],
                      "runtime": summary["runtime"], "exports": checked}, indent=2))


def preflight(helper_cache):
    import torch

    if not torch.cuda.is_available() or torch.cuda.device_count() != 1:
        raise RuntimeError("Expose exactly one CUDA GPU to the process")
    gpu = torch.cuda.get_device_properties(0)
    with tempfile.TemporaryDirectory(prefix="c05-preflight-") as folder:
        work = Path(folder)
        job = {"qwen_devices": [0], "input_sha256": "preflight"}
        pins = prepare_runtime(work, job, helper_cache=helper_cache)
        runtime = load_runtime(engine_config(job, work / "models").runtime)
        if (runtime.devices != (0,) or runtime.fallback or len(runtime.helpers) != 3
                or any(helper is None for helper in runtime.helpers)):
            raise RuntimeError("Expected Qwen NF4 on CUDA:0 and three CPU helpers")
    print(json.dumps({"runtime": pins, "models": MODEL_REVISIONS,
                      "device": gpu.name, "vram_bytes": gpu.total_memory}, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    for action in ("prepare", "resume", "verify"):
        task = actions.add_parser(action)
        task.add_argument("--root", type=Path, required=True)
        task.add_argument("--admin", type=Path, required=True)
        if action == "prepare":
            task.add_argument("--csv", type=Path, required=True)
            task.add_argument("--xlsx", type=Path, required=True)
    actions.add_parser("preflight").add_argument("--helper-cache", type=Path, required=True)
    args = parser.parse_args()
    if args.action == "preflight":
        preflight(args.helper_cache)
    elif args.action == "prepare":
        prepare(args.root, args.admin, args.csv, args.xlsx)
    else:
        action = resume if args.action == "resume" else verify
        action(args.root, args.admin)


if __name__ == "__main__":
    main()
