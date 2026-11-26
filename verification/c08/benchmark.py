"""Windows-friendly CLI for the local-only C08 quality benchmark."""

import argparse
import json
from pathlib import Path

from product_classifier.remote_artifacts import json_bytes, sha256
from product_classifier.runtime_v2 import MODEL_REVISIONS

from verification.c08.cohort import ORIGINAL, REVIEWED, ROOT, prepare
from verification.c08.media_snapshot import SnapshotMedia, freeze, reference_report
from verification.c08.scoring import evaluate, historical_report


def read_document(path, expected_sha256=None):
    data = path.read_bytes()
    digest = sha256(data)
    if expected_sha256 is not None and digest != expected_sha256.lower():
        raise ValueError(f"SHA-256 mismatch for {path.name}")
    return json.loads(data), digest


def write_document(path, data):
    with path.open("xb") as handle:
        handle.write(json_bytes(data))


def verify_gpu_import(v1, v2, bundle_path):
    if bundle_path is None:
        if any("bundle_sha256" in run for run in (v1, v2)):
            raise ValueError("GPU predictions require --gpu-bundle pointing to the original local bundle.json")
        return
    manifest, digest = read_document(bundle_path)
    identity = {key: manifest[key] for key in ("cohort_sha256", "media_sha256", "commit", "model_revisions")}
    identity.update(bundle_sha256=digest, source_sha256=digest, input_sha256=manifest["files"]["input.json"])
    if (manifest.get("version") != 1 or manifest.get("provider") != "kaggle"
            or manifest["model_revisions"] != MODEL_REVISIONS
            or any(any(run.get(key) != value for key, value in identity.items()) for run in (v1, v2))):
        raise ValueError("GPU predictions do not match the original local bundle")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    local = sub.add_parser("prepare")
    local.add_argument("--source-dir", type=Path, required=True)
    local.add_argument("--reviewed", type=Path, required=True, help=f"Path to {REVIEWED}")
    local.add_argument("--out-dir", type=Path, required=True)
    local.add_argument("--po-labels", type=Path, required=True)
    for command in ("baseline", "media-inventory", "freeze-media", "run", "evaluate"):
        action = sub.add_parser(command)
        action.add_argument("--cohort", type=Path, required=True)
        action.add_argument("--out", type=Path, required=True)
        if command in ("freeze-media", "run"):
            action.add_argument("--media-dir", type=Path, required=True)
        if command == "freeze-media":
            action.add_argument("--scope", type=Path, required=True)
            action.add_argument("--fetch-missing", action="store_true")
        if command in ("baseline", "evaluate"):
            action.add_argument("--po-labels", type=Path, required=True)
        if command == "run":
            action.add_argument("--engine", choices=("v1", "v2"), required=True)
            action.add_argument("--media", type=Path, required=True)
            action.add_argument("--models", type=Path, required=True)
        if command == "evaluate":
            action.add_argument("--v1", type=Path, required=True)
            action.add_argument("--v2", type=Path, required=True)
            action.add_argument("--gpu-bundle", type=Path, help="Original local bundle.json for Kaggle outputs")
            action.add_argument("--v1-sha256", help="Prediction SHA-256 from the V1 worker output")
            action.add_argument("--v2-sha256", help="Prediction SHA-256 from the V2 worker output")
    args = parser.parse_args()
    try:
        if args.action == "prepare":
            cohort = prepare(args.source_dir / ROOT, args.source_dir / ORIGINAL, args.reviewed, args.source_dir)
            report = historical_report(cohort, read_document(args.po_labels)[0])
            args.out_dir.mkdir(parents=True, exist_ok=False)
            write_document(args.out_dir / "cohort.json", cohort)
            write_document(args.out_dir / "baseline.json", report)
            print(f"C08: prepared {len(cohort['entries'])} rows and PO-confirmed baseline in {args.out_dir}")
            return
        if args.out.exists() or not args.out.parent.is_dir():
            raise ValueError("Choose a new output file in an existing local directory")
        cohort, digest = read_document(args.cohort)
        if args.action == "baseline":
            report = historical_report(cohort, read_document(args.po_labels)[0])
        elif args.action == "media-inventory":
            report = reference_report(cohort, digest)
        elif args.action == "freeze-media":
            report = freeze(cohort, digest, read_document(args.scope)[0], args.media_dir,
                            fetch_missing=args.fetch_missing)
        elif args.action == "run":
            from verification.c08.local_run import run_arm

            document, media_sha = read_document(args.media)
            media = SnapshotMedia(cohort, digest, document, args.media_dir)
            report = run_arm(args.engine, cohort, digest, media, media_sha, args.models, args.out.parent)
        else:
            if args.gpu_bundle and not (args.v1_sha256 and args.v2_sha256):
                raise ValueError("GPU import requires both prediction file hashes from the worker outputs")
            v1 = read_document(args.v1, args.v1_sha256)[0]
            v2 = read_document(args.v2, args.v2_sha256)[0]
            verify_gpu_import(v1, v2, args.gpu_bundle)
            report = evaluate(cohort, digest, v1, v2, read_document(args.po_labels)[0])
        write_document(args.out, report)
        print(f"C08: wrote {args.out}")
    except (OSError, KeyError, ValueError, RuntimeError) as exc:
        parser.exit(1, f"C08: {exc}\n")


if __name__ == "__main__":
    main()
