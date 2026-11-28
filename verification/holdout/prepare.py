"""Local H01 sampling, blind labeling, lock and authorized GPU packaging."""

import argparse
from pathlib import Path

from product_classifier.dataset import parse_dataset
from product_classifier.media import split_urls
from product_classifier.remote_artifacts import sha256
from product_classifier.runtime_v2 import MODEL_REVISIONS

from verification.c08.benchmark import read_document, write_document
from verification.c08.cohort import ROOT, historical
from verification.c08.gpu_bundle import pack
from verification.c08.media_snapshot import SnapshotMedia, freeze, reference_report
from verification.holdout.blind import (
    LABELS, agree, blind_books, fingerprints, inspect_media, previews, read_labels, records_for, save_book,
)
from verification.holdout.sampling import ARMS, DESIGN, SELECTED_REPORT_SHA, sample, validate_design


def snapshot(cohort_path, media_path, directory):
    cohort, digest = read_document(cohort_path)
    document, media_sha = read_document(media_path)
    return cohort, digest, media_sha, SnapshotMedia(cohort, digest, document, directory)


def media_index(cohort, media, product_index, prior=None):
    hashes = fingerprints(media)
    index = {key: dict(value) for key, value in (prior or {}).items()}
    for key, identifiers in product_index.items():
        row = index.setdefault(key, {})
        row["product_ids"] = sorted(set(row.get("product_ids", [])) | set(identifiers))
    for row in cohort["entries"]:
        source = row["source"]
        available = [hashes[url] for url in split_urls(source["designs"]) + [source["thumbnail"].strip()] if url in hashes]
        key = str(row["original_row_index"])
        current = index.setdefault(key, {})
        current["byte_hashes"] = sorted(set(current.get("byte_hashes", [])) | {byte for byte, _ in available})
        current["pixel_hashes"] = sorted(set(current.get("pixel_hashes", [])) |
                                         {pixel for _, pixels in available for pixel in pixels})
    return index


def audit_selection(document):
    if document.get("holdout_candidate") != "B":
        raise ValueError("Official C10 selection must designate Candidate B")


def media_map(work):
    review, _ = read_document(work / "preview.json")
    if review["cohort_sha256"] != sha256((work / "cohort.json").read_bytes()) or review[
        "media_sha256"
    ] != sha256((work / "media.json").read_bytes()):
        raise ValueError("Previews do not match frozen cohort/media")
    for refs in review["rows"].values():
        for ref in refs:
            if sha256((work / "images" / ref["file"]).read_bytes()) != ref["sha256"]:
                raise ValueError("A blinded image changed")
    return review


def reconcile(first, second, decisions):
    disagreements = {key for key in first if first[key]["label"] != second[key]["label"]}
    if decisions.keys() != disagreements:
        raise ValueError("Adjudication must resolve exactly the disagreements")
    return {key: {"A": first[key]["label"], "B": second[key]["label"],
                  "final": decisions[key]["label"] if key in disagreements else first[key]["label"],
                  "rationale": decisions[key]["notes"] if key in disagreements else None}
            for key in first}


def reference_labels(work, po_review_reference=None):
    preview = media_map(work)
    cohort, _ = read_document(work / "cohort.json")
    ids = {row["sample_id"] for row in cohort["entries"]}
    if preview["rows"].keys() != ids:
        raise ValueError("Preview IDs do not match the cohort")
    hashes = {name: sha256((work / name).read_bytes()) for name in ("label-A.xlsx", "label-B.xlsx")}
    first, second = (read_labels(work / name, preview["rows"]) for name in hashes)
    if any(first[key]["label"] != second[key]["label"] for key in ids):
        raise ValueError("AI-assisted reference copies disagree by Holdout_ID")
    if any(sha256((work / name).read_bytes()) != digest for name, digest in hashes.items()):
        raise ValueError("Label workbook changed during validation")
    review = po_review_reference.strip() if po_review_reference else None
    if po_review_reference is not None and not review:
        raise ValueError("Supply the actual PO review reference or omit it")
    return {"preview_sha256": sha256((work / "preview.json").read_bytes()), "workbook_sha256": hashes,
            "provenance": {"mode": "ai_assisted_reference", "independent_annotators": 0,
                           "po_review_reference": review,
                           "status": "single_human_reviewed" if review else "ai_generated_unreviewed"},
            "rows": {key: {"final": first[key]["label"]} for key in sorted(ids)}}


LOCK_FILES = ("protocol.json", "cohort.json", "media.json", "preview.json", "labels.json")
DEVELOPMENT_SHA = "b9b8a9e1fcce6c387b45db3b8b3f60310be1139aa8f37ff280262508d3a625a3"
DEV_MEDIA_SHA = "d73aa46c9cdfb0bc4c775c6624e1e04e4e5d1c536b4ddd72b4b32693337df638"


def lock_documents(work):
    docs = {file: read_document(work / file) for file in LOCK_FILES}
    protocol, cohort, media, preview, labels = (docs[file][0] for file in LOCK_FILES)
    if (protocol["design"] != DESIGN or protocol["identity"]["policies"] != ARMS
            or cohort["kind"] != "independent_holdout"
            or docs["cohort.json"][1] != media["cohort_sha256"]
            or labels["preview_sha256"] != docs["preview.json"][1]
            or preview["media_sha256"] != docs["media.json"][1]
            or preview["cohort_sha256"] != docs["cohort.json"][1]
            or preview["rows"].keys() != labels["rows"].keys()
            or labels["rows"].keys() != {row["sample_id"] for row in cohort["entries"]}):
        raise ValueError("Holdout protocol, sample, media and labels must reconcile before lock")
    if protocol["identity"] != {"policies": ARMS, "models": MODEL_REVISIONS}:
        raise ValueError("Model pins changed since protocol creation")
    validate_design(cohort["entries"], protocol)
    if "provenance" in labels:
        if labels != reference_labels(work, labels["provenance"]["po_review_reference"]):
            raise ValueError("Reference labels or provenance differ from validated workbooks")
    elif not labels["adjudicator"].strip():
        raise ValueError("Independent adjudication requires an identified adjudicator")
    for key, decision in labels["rows"].items():
        invalid = decision["final"] not in LABELS or (decision["final"] == LABELS[2]) != (not preview["rows"][key])
        if "provenance" not in labels:
            invalid = (invalid or any(decision[field] not in LABELS for field in ("A", "B"))
                       or (decision["A"] == decision["B"] and decision["A"] != decision["final"])
                       or (decision["A"] != decision["B"] and not (decision["rationale"] or "").strip()))
        if invalid:
            raise ValueError("Invalid adjudication for the verified preview")
    from verification.holdout.amendment import FILE, FREEZE, verify_amendment

    if "h02_freeze_sha256" in preview or (work / FILE).exists():
        amendment = verify_amendment(work)
        if preview.get("h02_freeze_sha256") != amendment[FREEZE][1]:
            raise ValueError("Blinded previews do not match the H02 freeze")
        docs.update(amendment)
    return docs


def lock_contents(docs):
    return {"version": 1, "kind": "independent_holdout", "sha256": {k: pair[1] for k, pair in docs.items()},
            "identity": docs["protocol.json"][0]["identity"]}


def verify_lock(work):
    docs = lock_documents(work)
    lock, lock_sha = read_document(work / "lock.json")
    if lock != lock_contents(docs):
        raise ValueError("Holdout files changed after the pre-inference lock")
    return docs, lock_sha


def sampling(args):
    if not args.po_reference.strip():
        raise ValueError("A documented PO sampling authorization is required")
    selection, selected_sha = read_document(args.selection, SELECTED_REPORT_SHA)
    audit_selection(selection)
    root = args.source_dir / ROOT
    dataset = parse_dataset(root.read_bytes(), root)
    results, _, historical_sha = historical(args.source_dir, dataset.all_rows)
    dev, dev_sha = read_document(args.development, DEVELOPMENT_SHA)
    index, index_sha = read_document(args.index)
    if (len(dataset.all_rows) != 4409 or len(dev["entries"]) != 600
            or dev["source_sha256"]["root_csv"] != dataset.dataset_hash
            or dev["source_sha256"]["final_v1"] != historical_sha):
        raise ValueError("Expected the A12 population and complete C08 development cohort")
    rows = [{"original_row_index": i, "source": source, "historical": results[i] or "FAILED"}
            for i, source in enumerate(dataset.all_rows)]
    cohort, protocol, reserves = sample(rows, dev["entries"], index, seed=args.seed, source_sha256={
        "root": dataset.dataset_hash, "historical": historical_sha, "development": dev_sha,
        "fingerprint_index": index_sha, "selection": selected_sha, "development_media": DEV_MEDIA_SHA})
    protocol["po_sampling_reference"] = args.po_reference
    protocol["indexed_rows"] = {
        key: sum(bool(entry.get(key)) for entry in index.values())
        for key in ("product_ids", "byte_hashes", "pixel_hashes")
    }
    args.work.mkdir(parents=True, exist_ok=False)
    for name, data in (("protocol", protocol), ("cohort", cohort), ("reserves", reserves)):
        write_document(args.work / f"{name}.json", data)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True)
    sub = parser.add_subparsers(dest="action", required=True)
    index = sub.add_parser("index")
    for key in ("cohort", "media", "media-dir", "out"):
        index.add_argument(f"--{key}", type=Path, required=True)
    index.add_argument("--product-index", type=Path)
    index.add_argument("--prior-index", type=Path)
    draw = sub.add_parser("sample")
    for key in ("source-dir", "development", "index", "selection"):
        draw.add_argument(f"--{key}", type=Path, required=True)
    draw.add_argument("--po-reference", required=True)
    draw.add_argument("--seed", type=int, default=20261127)
    sub.add_parser("inventory")
    frozen = sub.add_parser("freeze-media")
    frozen.add_argument("--scope", type=Path, required=True)
    frozen.add_argument("--media-dir", type=Path, required=True)
    blind = sub.add_parser("blind")
    for key in ("development", "dev-media", "dev-media-dir", "media-dir"):
        blind.add_argument(f"--{key}", type=Path, required=True)
    blind.add_argument("--embed-previews", action="store_true", help="Add a display sheet without changing label import")
    sub.add_parser("disagreements")
    adjudicate = sub.add_parser("adjudicate")
    adjudicate.add_argument("--adjudicator", required=True)
    sub.add_parser("lock")
    reference = sub.add_parser("reference-labels")
    reference.add_argument("--po-review-reference")
    bundle = sub.add_parser("pack")
    mode = bundle.add_mutually_exclusive_group(required=True)
    mode.add_argument("--approval", type=Path)
    mode.add_argument("--local-stage", action="store_true")
    for key in ("media-dir", "out"):
        bundle.add_argument(f"--{key}", type=Path, required=True)
    args = parser.parse_args()
    work = args.work
    try:
        if args.action == "index":
            cohort, _, _, media = snapshot(args.cohort, args.media, args.media_dir)
            products = read_document(args.product_index)[0] if args.product_index else {}
            prior = read_document(args.prior_index)[0] if args.prior_index else None
            write_document(args.out, media_index(cohort, media, products, prior))
        elif args.action == "sample":
            sampling(args)
        elif args.action == "reference-labels":
            from verification.holdout.amendment import verify_amendment

            if (work / "lock.json").exists():
                raise ValueError("Reference labels have already been locked")
            verify_amendment(work)
            write_document(work / "labels.json", reference_labels(work, args.po_review_reference))
        elif args.action == "pack":
            docs, lock_sha = verify_lock(work)
            cohort, digest = docs["cohort.json"]
            media, media_sha = docs["media.json"]
            approval = read_document(args.approval)[0] if args.approval else None
            report = pack(cohort, digest, media, media_sha, args.media_dir, approval,
                          args.out, holdout_lock_sha256=lock_sha, local_stage=args.local_stage)
            print(report["bundle_sha256"])
        elif args.action == "lock":
            if (work / "lock.json").exists():
                print(verify_lock(work)[1])
                return
            media_map(work)
            docs = lock_documents(work)
            write_document(work / "lock.json", lock_contents(docs))
            print(sha256((work / "lock.json").read_bytes()))
        else:
            cohort, digest = read_document(work / "cohort.json")
            if args.action == "inventory":
                write_document(work / "inventory.json", reference_report(cohort, digest))
            elif args.action == "freeze-media":
                write_document(work / "media.json", freeze(cohort, digest, read_document(args.scope)[0], args.media_dir))
            elif args.action == "blind":
                from verification.holdout.amendment import FILE

                if (work / FILE).exists():
                    raise ValueError("Use verification.holdout.amendment to freeze H02 leakage before labeling")
                protocol, _ = read_document(work / "protocol.json")
                _, dev_sha, dev_media_sha, dev = snapshot(args.development, args.dev_media, args.dev_media_dir)
                if (protocol["source_sha256"]["development"] != dev_sha
                        or protocol["source_sha256"].get("development_media", dev_media_sha) != dev_media_sha):
                    raise ValueError("Use the same development cohort and media specified by the sampling frame")
                _, _, media_sha, media = snapshot(work / "cohort.json", work / "media.json", args.media_dir)
                evidence = inspect_media(cohort, dev, media)
                rows = previews(cohort, media, work / "images")
                write_document(work / "preview.json", dict(evidence, cohort_sha256=digest,
                               media_sha256=media_sha, dev_media_sha256=dev_media_sha, rows=rows))
                blind_books(cohort, rows, work, protocol["seed"], embed_previews=args.embed_previews)
            else:
                rows = media_map(work)["rows"]
                first, second = (read_labels(work / f"label-{arm}.xlsx", rows) for arm in ("A", "B"))
                agreement = agree(first, second)
                disputes = {key: value for key, value in rows.items() if first[key]["label"] != second[key]["label"]}
                if args.action == "disagreements":
                    records = [dict(record, label_A=first[record["id"]]["label"], label_B=second[record["id"]]["label"])
                               for record in records_for(cohort, rows) if record["id"] in disputes]
                    save_book(work / "adjudication.xlsx", records, adjudication=True, media_directory="images")
                    write_document(work / "agreement.json", agreement)
                else:
                    if (work / "lock.json").exists():
                        raise ValueError("Labels have already been locked")
                    if not args.adjudicator.strip():
                        raise ValueError("Identify the independent adjudicator")
                    decisions = read_labels(work / "adjudication.xlsx", disputes, require_notes=True)
                    write_document(work / "labels.json", {"preview_sha256": sha256((work / "preview.json").read_bytes()),
                                   "agreement": agreement, "rows": reconcile(first, second, decisions),
                                   "adjudicator": args.adjudicator,
                                   "workbook_sha256": {name: sha256((work / name).read_bytes()) for name in
                                                       ("label-A.xlsx", "label-B.xlsx", "adjudication.xlsx")}})
    except (OSError, ValueError, KeyError) as exc:
        parser.exit(1, f"H01: {exc}\n")


if __name__ == "__main__":
    main()
