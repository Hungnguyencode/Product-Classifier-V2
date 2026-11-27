"""Bind a local-only byte snapshot to every unique media reference in the cohort."""

import io
import os
import re
import stat
import tempfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from http.client import HTTPException
from pathlib import PurePosixPath
from threading import Lock

from product_classifier.config import V1Config
from product_classifier.engine_v2 import _lease
from product_classifier.media import MediaLoader, split_urls
from product_classifier.production_media import ApprovedMedia, MediaAccessError, MediaResponseError, approved_target
from product_classifier.remote_artifacts import json_bytes, sha256

MAX_BYTES = V1Config().max_download_bytes
UNAVAILABLE = {"not_authorized", "not_found", "access_denied", "download_failed", "not_collected", "too_large",
               "corrupt", "empty", "ambiguous_local_file", "timeout", "http_error", "rate_limited", "invalid_redirect"}
MEDIA_COHORTS = ("full_designs_available", "degraded_media_or_thumbnail", "no_decodable_media")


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


def reference_report(cohort, cohort_sha256):
    _, references = inventory(cohort)
    return {"version": 1, "cohort_sha256": cohort_sha256, "references": references}


def relative_path(relative):
    if not isinstance(relative, str) or not relative or "\\" in relative or ":" in relative:
        raise ValueError("Media paths must be relative to the local media directory")
    path = PurePosixPath(relative)
    if path.is_absolute() or ".." in path.parts or not path.parts:
        raise ValueError("Media paths must stay inside the local media directory")
    return path


class InvalidMedia(ValueError):
    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


def file_bytes(root, relative):
    root = root.resolve()
    path = root / relative_path(relative)
    target = path.resolve()
    if target != path or not target.is_relative_to(root) or not stat.S_ISREG(target.stat().st_mode):
        raise InvalidMedia("access_denied")
    with target.open("rb") as handle:
        data = handle.read(MAX_BYTES + 1)
    if not data:
        raise InvalidMedia("empty")
    if len(data) > MAX_BYTES:
        raise InvalidMedia("too_large")
    return data


def eligibility(scope, cohort_hash, references):
    if (not isinstance(scope, dict) or scope.get("version") != 1 or scope.get("cohort_sha256") != cohort_hash
            or any(not isinstance(scope.get(key), str) or not scope[key].strip()
                   for key in ("approval_ref", "scope_note"))):
        raise ValueError("Batch media scope requires the cohort SHA-256, approval reference and documented scope")
    selection = scope.get("eligible")
    if selection == "all_cohort_refs":
        eligible = set(references)
    elif (isinstance(selection, list) and all(isinstance(key, str) and key in references for key in selection)
          and len(selection) == len(set(selection))):
        eligible = set(selection)
    else:
        raise ValueError("Specify all_cohort_refs or an explicit list of eligible media IDs")
    exceptions = scope.get("exceptions", {})
    overrides = scope.get("file_overrides", {})
    if (not isinstance(exceptions, dict) or not exceptions.keys() <= references.keys()
            or any(not isinstance(reason, str) or reason not in UNAVAILABLE for reason in exceptions.values())
            or not isinstance(overrides, dict) or not overrides.keys() <= eligible - exceptions.keys()):
        raise ValueError("Invalid scope exceptions or file overrides outside eligible media")
    for key, relative in overrides.items():
        path = relative_path(relative)
        if path.stem in references and path.stem != key:
            raise ValueError("File override refers to another cohort media ID")
    return eligible, exceptions, overrides


def normalized(data, root):
    if not isinstance(data, dict):
        raise ValueError("Expected a local media entry object")
    if data.get("status") == "unavailable":
        if set(data) != {"status", "reason"} or data["reason"] not in UNAVAILABLE:
            raise ValueError("Use an explicit approved category for unavailable media")
        return data
    if (data.get("status") != "available"
            or set(data) != {"status", "file", "content_type", "sha256", "bytes"}
            or not isinstance(data["content_type"], str)
            or not re.fullmatch(r"image/[a-z0-9.+-]+|application/(pdf|octet-stream)", data["content_type"])):
        raise ValueError("Every media entry must be available with a local file or explicitly unavailable")
    payload = file_bytes(root, data["file"])
    calculated = dict(data, sha256=sha256(payload), bytes=len(payload))
    if calculated != data:
        raise ValueError("Local media bytes no longer match the frozen SHA-256 snapshot")
    return calculated


def content_type(payload, loader):
    from PIL import Image, ImageFile

    if payload.startswith(b"%PDF-"):
        loader.bytes_to_images(payload, "application/pdf")
        return "application/pdf"
    previous = ImageFile.LOAD_TRUNCATED_IMAGES
    ImageFile.LOAD_TRUNCATED_IMAGES = False
    try:
        with Image.open(io.BytesIO(payload)) as image:
            mime = Image.MIME.get(image.format, "application/octet-stream")
            image.verify()
        with Image.open(io.BytesIO(payload)) as image:
            loader.image_to_rgb(image)
    finally:
        ImageFile.LOAD_TRUNCATED_IMAGES = previous
    return mime


def validate_payload(payload, relative, loader):
    from PIL import Image

    try:
        mime = content_type(payload, loader)
    except ImportError:
        raise RuntimeError("Install the pinned PDF/media dependencies before validating local assets") from None
    except (ValueError, RuntimeError, OSError, SyntaxError, Image.DecompressionBombError):
        return {"status": "unavailable", "reason": "corrupt"}
    return {"status": "available", "file": relative, "content_type": mime,
            "sha256": sha256(payload), "bytes": len(payload)}


def inspect_media(root, relative, loader):
    try:
        payload = file_bytes(root, relative)
    except InvalidMedia as exc:
        return {"status": "unavailable", "reason": exc.reason}
    except FileNotFoundError:
        return {"status": "unavailable", "reason": "not_found"}
    except OSError:
        return {"status": "unavailable", "reason": "access_denied"}
    return validate_payload(payload, relative, loader)


def fetch_scope(scope):
    hosts = scope.get("fetch_hosts")
    approval = scope.get("fetch_approval_ref")
    if (not isinstance(approval, str) or not approval.strip() or not isinstance(hosts, list) or not hosts
            or any(not isinstance(host, str) or not re.fullmatch(
                r"[a-z0-9](?:[a-z0-9-]*[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]*[a-z0-9])?)+", host
            ) for host in hosts)):
        raise ValueError("Fetching requires explicit source approval and exact HTTPS hostnames")
    return hosts


def get_missing(root, key, url, hosts, transport, loader, decode_lock=None):
    try:
        approved_target(url, hosts)
    except ValueError:
        return {"status": "unavailable", "reason": "not_authorized"}
    try:
        payload, _ = transport.fetch(url)
    except MediaAccessError:
        reason = "not_authorized"
    except MediaResponseError as exc:
        reason = exc.reason
    except TimeoutError:
        reason = "timeout"
    except (OSError, ValueError, HTTPException):
        reason = "download_failed"
    else:
        with decode_lock if decode_lock is not None else nullcontext():
            return publish_download(root, key, payload, loader)
    return {"status": "unavailable", "reason": reason}


def publish_download(root, key, payload, loader):
    name = f"{key}.asset"
    entry = validate_payload(payload, name, loader)
    if entry["status"] == "available":
        lease = _lease(root / f".c08-{key}.lock")
        if lease is None:
            raise RuntimeError("Another process is publishing the same cached media")
        with lease:
            if (root / name).exists():
                return inspect_media(root, name, loader)
            target = tempfile.NamedTemporaryFile(dir=root, prefix=".c08-download-", delete=False)
            path = root / os.path.basename(target.name)
            try:
                with target:
                    target.write(payload)
                    target.flush()
                    os.fsync(target.fileno())
                os.replace(path, root / name)
            finally:
                path.unlink(missing_ok=True)
    return entry


def freeze(cohort, cohort_hash, scope, root, *, fetch_missing=False, fetch_workers=1):
    urls, refs = inventory(cohort)
    by_id = {key: url for url, key in urls.items()}
    eligible, exceptions, overrides = eligibility(scope, cohort_hash, refs)
    hosts = fetch_scope(scope) if fetch_missing else ()
    transport = ApprovedMedia(hosts, MAX_BYTES) if fetch_missing else None
    candidates = {}
    automatic = eligible - exceptions.keys() - overrides.keys()
    for path in root.iterdir() if automatic else ():
        if path.stem in automatic:
            candidates.setdefault(path.stem, []).append(path.name)
    loader = MediaLoader(V1Config())
    entries = {}
    missing = []
    for key in refs:
        reason = exceptions.get(key)
        files = [overrides[key]] if key in overrides else candidates.get(key, [])
        if reason is None:
            if key not in eligible:
                reason = "not_authorized"
            elif len(files) != 1:
                reason = "ambiguous_local_file" if files else "not_found"
        entries[key] = ({"status": "unavailable", "reason": reason} if reason
                        else inspect_media(root, files[0], loader))
        if transport and key in automatic and entries[key].get("reason") == "not_found":
            missing.append(key)
    if missing:
        decode_lock = Lock()  # Pillow's decode settings are process-wide.

        def fetch(key):
            return get_missing(root, key, by_id[key], hosts, transport, loader, decode_lock)

        with ThreadPoolExecutor(max_workers=fetch_workers) as pool:
            for key, entry in zip(missing, pool.map(fetch, missing), strict=True):
                entries[key] = entry
    return {"version": 2, "cohort_sha256": cohort_hash, "authorization_scope": scope,
            "authorization_sha256": sha256(json_bytes(scope)), "entries": entries}


class SnapshotMedia:
    def __init__(self, cohort, cohort_hash, document, root):
        self.urls, references = inventory(cohort)
        scope = document.get("authorization_scope")
        if (document.get("version") != 2 or document.get("cohort_sha256") != cohort_hash
                or sha256(json_bytes(scope)) != document.get("authorization_sha256")
                or not isinstance(document.get("entries"), dict)
                or document["entries"].keys() != references.keys()):
            raise ValueError("Snapshot requires verified scope and a record for every media reference")
        eligible, exceptions, overrides = eligibility(scope, cohort_hash, references)
        self.entries = document["entries"]
        self.root = root
        self.failures = []
        self.row_cohorts = {}
        self.lock = Lock()
        reasons = Counter()
        for key, entry in self.entries.items():
            excluded = exceptions.get(key) or ("not_authorized" if key not in eligible else None)
            if excluded and entry != {"status": "unavailable", "reason": excluded}:
                raise ValueError("Snapshot attempts to include media excluded from the approved scope")
            if isinstance(entry, dict) and entry.get("status") == "available":
                path = relative_path(entry.get("file"))
                if ((key in overrides and entry["file"] != overrides[key])
                        or (key not in overrides and (len(path.parts) != 1 or path.stem != key))):
                    raise ValueError("Snapshot path differs from its authorized media mapping")
            normalized(entry, root)
            if entry["status"] == "unavailable":
                reasons[entry["reason"]] += 1
        self.coverage = {
            "unique_references": len(self.entries),
            "authorization_sha256": document["authorization_sha256"],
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
        fetched = self.media.load_row(index, row)
        artworks = fetched["artworks"]
        designs = {artwork["url"] for artwork in artworks if artwork["source"] == "design"}
        if not artworks:
            cohort = "no_decodable_media"
        elif not fetched["errors"] and len(designs) == fetched["design_url_count"] and designs:
            cohort = "full_designs_available"
        else:
            cohort = "degraded_media_or_thumbnail"
        with self.lock:
            self.row_cohorts[index] = cohort
        return fetched

    def assert_unchanged_during_run(self):
        if self.failures:
            raise ValueError("At least one frozen media file changed or became unreadable during inference")
