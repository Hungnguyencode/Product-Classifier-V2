"""Bind a local-only byte snapshot to every unique media reference in the cohort."""

import re
from collections import Counter
from pathlib import PurePosixPath
from threading import Lock

from product_classifier.config import V1Config
from product_classifier.media import MediaLoader, split_urls
from product_classifier.remote_artifacts import sha256

MAX_BYTES = V1Config().max_download_bytes
UNAVAILABLE = {"not_authorized", "not_found", "access_denied", "download_failed", "not_collected", "too_large"}


def inventory(cohort):
    urls, references = {}, {}
    for entry in cohort["entries"]:
        source = entry["source"]
        parts = [("designs", split_urls(source["designs"]))]
        thumbnail = source["thumbnail"].strip()
        parts.append(("thumbnail", [thumbnail] if thumbnail else []))
        for field, items in parts:
            for offset, url in enumerate(items):
                if url not in urls:
                    urls[url] = f"m{len(urls) + 1:05d}"
                    references[urls[url]] = []
                references[urls[url]].append(
                    {"job_row_index": entry["job_row_index"], "field": field, "offset": offset},
                )
    return urls, references


def template(cohort, cohort_sha256):
    _, references = inventory(cohort)
    return {"version": 1, "cohort_sha256": cohort_sha256,
            "approval_ref": "", "entries": {key: {"status": "pending"} for key in references},
            "references": references}


def file_bytes(root, relative):
    if not isinstance(relative, str) or not relative or "\\" in relative or ":" in relative:
        raise ValueError("Media paths must be relative to the local media directory")
    path = PurePosixPath(relative)
    if path.is_absolute() or ".." in path.parts or not path.parts:
        raise ValueError("Media paths must stay inside the local media directory")
    root = root.resolve()
    target = (root / path).resolve()
    if not target.is_relative_to(root) or not target.is_file():
        raise ValueError("Declaring available media requires a file inside the media directory")
    with target.open("rb") as handle:
        data = handle.read(MAX_BYTES + 1)
    if not data or len(data) > MAX_BYTES:
        raise ValueError("Available media must be nonempty and within the engine download limit")
    return data


def checked_entries(cohort, cohort_hash, document):
    urls, refs = inventory(cohort)
    if (document.get("version") != 1 or document.get("cohort_sha256") != cohort_hash
            or not isinstance(document.get("approval_ref"), str) or not document["approval_ref"].strip()
            or not isinstance(document.get("entries"), dict) or document["entries"].keys() != refs.keys()):
        raise ValueError("Snapshot requires authorization and an explicit entry for every media reference")
    return urls, refs, document["entries"]


def normalized(data, root, *, frozen):
    if not isinstance(data, dict):
        raise ValueError("Expected a local media entry object")
    if data.get("status") == "unavailable":
        if set(data) != {"status", "reason"} or data["reason"] not in UNAVAILABLE:
            raise ValueError("Use an explicit approved category for unavailable media")
        return data
    if (data.get("status") != "available"
            or set(data) != ({"status", "file", "content_type", "sha256", "bytes"} if frozen
                             else {"status", "file", "content_type"})
            or not isinstance(data["content_type"], str)
            or not re.fullmatch(r"image/[a-z0-9.+-]+|application/(pdf|octet-stream)", data["content_type"])):
        raise ValueError("Every media entry must be available with a local file or explicitly unavailable")
    payload = file_bytes(root, data["file"])
    calculated = dict(data, sha256=sha256(payload), bytes=len(payload))
    if frozen and calculated != data:
        raise ValueError("Local media bytes no longer match the frozen SHA-256 snapshot")
    return calculated


def freeze(cohort, cohort_hash, draft, root):
    _, _, entries = checked_entries(cohort, cohort_hash, draft)
    return {"version": 1, "cohort_sha256": cohort_hash, "approval_ref": draft["approval_ref"],
            "entries": {key: normalized(entry, root, frozen=False) for key, entry in entries.items()}}


class SnapshotMedia:
    def __init__(self, cohort, cohort_hash, document, root):
        self.urls, references, self.entries = checked_entries(cohort, cohort_hash, document)
        self.root = root
        self.failures = []
        self.lock = Lock()
        reasons = Counter()
        for entry in self.entries.values():
            normalized(entry, root, frozen=True)
            if entry["status"] == "unavailable":
                reasons[entry["reason"]] += 1
        self.coverage = {
            "unique_references": len(self.entries),
            "unique_available": len(self.entries) - sum(reasons.values()),
            "unique_unavailable_by_reason": dict(reasons),
            "rows_with_unavailable_reference": len({
                ref["job_row_index"] for key, refs in references.items()
                if self.entries[key]["status"] == "unavailable" for ref in refs
            }),
        }
        self.media = MediaLoader(V1Config())
        self.media.fetch_bytes = self.fetch

    def fetch(self, url):
        entry = self.entries[self.urls[url]]
        if entry["status"] == "unavailable":
            raise FileNotFoundError("Snapshot media explicitly unavailable")
        try:
            data = file_bytes(self.root, entry["file"])
            if len(data) != entry["bytes"] or sha256(data) != entry["sha256"]:
                raise ValueError("Media changed after snapshot verification")
        except (OSError, ValueError):
            with self.lock:
                self.failures.append(self.urls[url])
            raise
        return data, entry["content_type"]

    def load_row(self, index, row):
        return self.media.load_row(index, row)

    def assert_unchanged_during_run(self):
        if self.failures:
            raise ValueError("At least one frozen media file changed or became unreadable during inference")
