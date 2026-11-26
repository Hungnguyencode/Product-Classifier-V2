"""Build a self-contained C08 Kaggle input directory locally, with no provider calls."""

import argparse
import json
import shutil
import tempfile
from pathlib import Path

from product_classifier.media import split_urls
from product_classifier.production import WORKER_MODULES
from product_classifier.remote_artifacts import json_bytes, sha256
from product_classifier.runtime_v2 import MODEL_REVISIONS

from verification.c08.local_run import source_identity
from verification.c08.media_snapshot import SnapshotMedia, file_bytes, inventory

WORKER_CODE = ("gpu_worker.py", "local_run.py", "media_snapshot.py", "predictions.py")
BOOTSTRAP = """from verification.c08.gpu_worker import main

if __name__ == "__main__":
    main()
"""


def authorize(approval, cohort_hash, media_hash):
    if (approval.get("version") != 1 or approval.get("provider") != "kaggle"
            or approval.get("provider_permitted") is not True
            or approval.get("cohort_sha256") != cohort_hash or approval.get("media_sha256") != media_hash
            or approval.get("transfer") != ["rows", "media", "checkpoints", "predictions"]
            or any(not isinstance(approval.get(key), str) or not approval[key].strip()
                   for key in ("run_approval_ref", "data_approval_ref"))):
        raise ValueError("Explicit Kaggle provider and data approval bound to this cohort and snapshot is required")


def inference_input(cohort):
    urls, _ = inventory(cohort)
    aliases = {url: f"https://c08.invalid/{key}" for url, key in urls.items()}
    entries = []
    for entry in cohort["entries"]:
        row = entry["source"].copy()
        row["designs"] = "|".join(aliases[url] for url in split_urls(row["designs"]))
        thumbnail = row["thumbnail"].strip()
        row["thumbnail"] = aliases[thumbnail] if thumbnail else ""
        entries.append(dict(source=row, **{key: entry[key] for key in
                                           ("job_row_index", "original_row_index", "sample_id")}))
    return {"entries": entries}


def source_files():
    root = Path(__file__).resolve().parents[2]
    files = {f"product_classifier/{name}.py": (root / f"src/product_classifier/{name}.py").read_bytes()
             for name in (*WORKER_MODULES, "production_worker")}
    files.update({f"verification/c08/{name}": (Path(__file__).parent / name).read_bytes() for name in WORKER_CODE})
    files["run.py"] = BOOTSTRAP.encode()
    return files


def pack(cohort, cohort_hash, snapshot, media_hash, media_dir, approval, output):
    authorize(approval, cohort_hash, media_hash)
    media = SnapshotMedia(cohort, cohort_hash, snapshot, media_dir)
    if not media.coverage["unique_available"]:
        raise ValueError("C08 GPU bundle has no available media. Verify the approved cache and snapshot first")
    metadata = inference_input(cohort)
    commit, _ = source_identity()
    if output.exists():
        raise FileExistsError("Choose a new output directory")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="c08-pack-", dir=output.parent) as temp:
        root = Path(temp) / "bundle"
        root.mkdir()
        (root / "blobs").mkdir()
        entries, overrides, unavailable = {}, {}, {}
        for key, entry in media.entries.items():
            if entry["status"] == "unavailable":
                entries[key] = entry
                unavailable[key] = entry["reason"]
                continue
            blob = f"blobs/{entry['sha256']}.asset"
            target = root / blob
            if not target.exists():
                data = file_bytes(media_dir, entry["file"])
                if len(data) != entry["bytes"] or sha256(data) != entry["sha256"]:
                    raise ValueError("Media changed during packing")
                target.write_bytes(data)
            entries[key] = dict(entry, file=blob)
            overrides[key] = blob
        approval_hash = sha256(json_bytes(approval))
        scope = dict(version=1, cohort_sha256=cohort_hash, eligible=list(overrides), exceptions=unavailable,
                     file_overrides=overrides, approval_ref=approval_hash, scope_note="Approved Kaggle snapshot")
        restricted = dict(version=2, cohort_sha256=cohort_hash, authorization_scope=scope,
                          authorization_sha256=sha256(json_bytes(scope)), entries=entries)
        files = dict(source_files(), **{"input.json": json_bytes(metadata), "media.json": json_bytes(restricted)})
        for name, payload in files.items():
            target = root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(payload)
        manifest = {
            "version": 1, "provider": "kaggle", "approval_sha256": approval_hash, "commit": commit,
            "cohort_sha256": cohort_hash, "media_sha256": media_hash, "row_count": len(metadata["entries"]),
            "model_revisions": MODEL_REVISIONS, "files": {name: sha256(data) for name, data in files.items()},
        }
        payload = json_bytes(manifest)
        (root / "bundle.json").write_bytes(payload)
        root.rename(output)
    return {"bundle_sha256": sha256(payload), "run_sha256": manifest["files"]["run.py"],
            "rows": manifest["row_count"],
            "media_files": len(list((output / "blobs").iterdir())),
            "bundle_bytes": sum(path.stat().st_size for path in output.rglob("*") if path.is_file())}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("cohort", "media", "media-dir", "approval", "out"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    args = parser.parse_args()
    try:
        cohort, media = args.cohort.read_bytes(), args.media.read_bytes()
        print(json.dumps(pack(json.loads(cohort), sha256(cohort), json.loads(media), sha256(media),
                              args.media_dir, json.loads(args.approval.read_bytes()), args.out), indent=2))
    except (OSError, ValueError, KeyError) as exc:
        parser.exit(1, f"C08 pack: {exc}\n")


if __name__ == "__main__":
    main()
