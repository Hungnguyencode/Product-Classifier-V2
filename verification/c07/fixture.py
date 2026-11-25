"""Immutable C06-derived fixture and wire identity shared by both C07 ends."""

import json

from product_classifier.production_artifacts import SCOPE as C05_SCOPE
from product_classifier.remote_artifacts import json_bytes, sha256

KIND = "c07_bundled_synthetic"
MANIFEST_SHA256 = "8ff4245ba58e24441617f746f94b72ea9f08cf312a5849ec5cc46a6053730edd"
ROW_COUNT = 6
BUDGETS = {1: 2, 2: 4}


def read_manifest(data):
    if sha256(data) != MANIFEST_SHA256:
        raise ValueError("C07 fixture manifest differs from its reviewed SHA-256")
    return json.loads(data)


def snapshot(manifest):
    return json_bytes({"rows": manifest["rows"], "fixture_manifest_sha256": MANIFEST_SHA256})


def verify_media(manifest, media):
    if media.keys() != manifest["assets"].keys() or any(
        sha256(payload) != manifest["assets"][url] for url, payload in media.items()
    ):
        raise ValueError("C07 bundled media differs from its reviewed SHA-256 manifest")


def verify_job(job):
    if (job.get("scope") != "synthetic" or job.get("verification_kind") != KIND
            or job.get("fixture_manifest_sha256") != MANIFEST_SHA256 or job.get("row_count") != ROW_COUNT
            or job.get("media_hosts") != [] or job.get("qwen_devices") != [0]):
        raise ValueError("Expected an isolated C07 job with one GPU and the fixed synthetic fixture")


def verify_attempt(job):
    attempt = job["attempt"]
    parent = job.get("resume_from")
    if (type(attempt) is not int or attempt not in BUDGETS or job["max_rows"] != BUDGETS[attempt]
            or (parent is None) != (attempt == 1)
            or (parent and parent["attempt"] != 1)):
        raise ValueError("C07 requires attempts of exactly two and four rows in order")


def c05_job(job):
    """Project only the worker/artifact scope required by the C05 contract."""
    verify_job(job)
    return dict(job, scope=C05_SCOPE)
