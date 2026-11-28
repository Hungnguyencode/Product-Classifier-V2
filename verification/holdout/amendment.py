"""Pre-label lock and blind packages for the prospective H02 amendment."""

import argparse
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from verification.c08.benchmark import read_document, write_document
from verification.holdout.blind import blind_books, leakage_report, previews, verify_blind_books
from verification.holdout.sampling import HASH

FILE = "h02-amendment.json"
LEAKAGE = "h02-leakage.json"
FREEZE = "h02-prelabel-freeze.json"
METHOD = "h02-preserve-draw-descriptive-screen-v1"
STATUSES = {"confirmed_overlap", "no_detected_overlap", "insufficient_media"}


def amendment_inputs(work):
    docs = {key: read_document(work / key) for key in (FILE, "protocol.json", "cohort.json", "media.json")}
    amendment, _ = docs[FILE]
    if (amendment.get("version") != 1 or amendment.get("method") != METHOD
            or amendment.get("replacement") is not False
            or amendment.get("cohort_sha256") != docs["cohort.json"][1]
            or amendment.get("protocol_sha256") != docs["protocol.json"][1]
            or docs["media.json"][0]["cohort_sha256"] != docs["cohort.json"][1]):
        raise ValueError("H02 amendment must bind the unchanged H01 draw and protocol")
    return docs


def freeze_contents(docs):
    return {"version": 1, "method": METHOD, "sha256": {key: digest for key, (_, digest) in docs.items()}}


def verify_amendment(work):
    docs = amendment_inputs(work)
    docs[LEAKAGE] = read_document(work / LEAKAGE)
    report = docs[LEAKAGE][0]
    expected = {row["sample_id"] for row in docs["cohort.json"][0]["entries"]}
    if (report.get("media_sha256") != docs["media.json"][1] or report.get("products", {}).keys() != expected
            or any(row.get("status") not in STATUSES or type(row.get("within_holdout_duplicate")) is not bool
                   for row in report["products"].values())):
        raise ValueError("H02 leakage classifications do not cover the frozen sample")
    docs[FREEZE] = read_document(work / FREEZE)
    freeze = docs[FREEZE][0]
    if freeze != freeze_contents({key: value for key, value in docs.items() if key != FREEZE}):
        raise ValueError("H02 amendment, media or leakage evidence changed after freeze")
    return {key: docs[key] for key in (FILE, LEAKAGE, FREEZE)}


def package_blind(work, cohort, ready):
    summaries = verify_blind_books(cohort, ready, work)
    files = sorted({item["file"] for refs in ready.values() for item in refs})
    for name in summaries:
        archive_path = work / name.replace(".xlsx", "-package.zip")
        with ZipFile(archive_path, "x", compression=ZIP_DEFLATED) as archive:
            archive.write(work / name, name)
            for path in files:
                archive.write(work / "images" / path, f"images/{path}")
        with ZipFile(archive_path) as archive:
            if archive.testzip() is not None or set(archive.namelist()) != {name, *(f"images/{path}" for path in files)}:
                raise ValueError("Blind archive integrity or file list mismatch")
        summaries[name]["package_bytes"] = archive_path.stat().st_size
    return summaries


def development_hashes(protocol, development, media, index_path):
    index, index_sha = read_document(index_path, protocol["source_sha256"]["fingerprint_index"])
    rows = [index.get(str(row["original_row_index"]), {}) for row in development["entries"]]
    byte = {digest for row in rows for digest in row.get("byte_hashes", [])}
    pixels = {digest for row in rows for digest in row.get("pixel_hashes", [])}
    expected = {item["sha256"] for item in media.entries.values() if item["status"] == "available"}
    if byte != expected or not pixels or any(not HASH.fullmatch(digest) for digest in pixels):
        raise ValueError("Frozen H01 fingerprint index does not cover the C08 media snapshot")
    return (byte, pixels), index_sha


def prepare_blind(work, development, dev_media_path, dev_dir, media_dir, *, fingerprint_index=None):
    from verification.holdout.prepare import snapshot

    docs = amendment_inputs(work)
    if any((work / path).exists() for path in ("labels.json", "adjudication.xlsx", "lock.json", LEAKAGE, FREEZE,
                                               "preview.json", "images", "label-A.xlsx", "label-B.xlsx",
                                               "label-A-package.zip", "label-B-package.zip", "h02-workbooks.json")):
        raise ValueError("Use an unlabelled H02 directory without existing preview or freeze outputs")
    protocol = docs["protocol.json"][0]
    dev_cohort, dev_sha, dev_media_sha, dev = snapshot(development, dev_media_path, dev_dir)
    if (protocol["source_sha256"]["development"] != dev_sha
            or protocol["source_sha256"]["development_media"] != dev_media_sha):
        raise ValueError("Use the H01 frozen C08 cohort and media")
    cohort, digest, media_sha, media = snapshot(work / "cohort.json", work / "media.json", media_dir)
    hashes, index_sha = development_hashes(protocol, dev_cohort, dev, fingerprint_index) if fingerprint_index else (None, None)
    report = dict(leakage_report(cohort, dev, media, development_hashes=hashes), media_sha256=media_sha,
                  development_media_sha256=dev_media_sha, development_index_sha256=index_sha)
    write_document(work / LEAKAGE, report)
    docs[LEAKAGE] = read_document(work / LEAKAGE)
    write_document(work / FREEZE, freeze_contents(docs))
    frozen = verify_amendment(work)
    ready = previews(cohort, media, work / "images")
    write_document(work / "preview.json", {"cohort_sha256": digest, "media_sha256": media_sha,
                   "dev_media_sha256": dev_media_sha, "h02_freeze_sha256": frozen[FREEZE][1], "rows": ready})
    blind_books(cohort, ready, work, protocol["seed"], embed_previews=True)
    summaries = package_blind(work, cohort, ready)
    write_document(work / "h02-workbooks.json", summaries)
    return {"groups": report["counts"], "duplicate_groups": len(report["within_holdout_groups"]),
            "freeze_sha256": frozen[FREEZE][1], "workbooks": summaries}


def main():
    import json

    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("work", "development", "dev-media", "dev-media-dir", "media-dir"):
        parser.add_argument(f"--{key}", required=True, type=Path)
    parser.add_argument("--fingerprint-index", type=Path)
    args = parser.parse_args()
    print(json.dumps(prepare_blind(args.work, args.development, args.dev_media, args.dev_media_dir, args.media_dir,
                                  fingerprint_index=args.fingerprint_index)))


if __name__ == "__main__":
    main()
