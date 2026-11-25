"""Integrity tests for tests/fixtures/synthetic/manifest.json and companion mock JSONs."""

from __future__ import annotations

import json
import re
from pathlib import Path
from urllib.parse import urlparse

SYNTHETIC_DIR = Path(__file__).resolve().parents[1] / "fixtures" / "synthetic"
MANIFEST_PATH = SYNTHETIC_DIR / "manifest.json"
MOCK_DOWNLOADS_PATH = SYNTHETIC_DIR / "mock_downloads.json"
MOCK_PROGRESS_PATH = SYNTHETIC_DIR / "mock_backend_progress.json"

VALID_POLICY_SCOPES = {
    "V1_parity",
    "V2_approved_direction",
    "V1_vs_V2_divergent",
    "pending_PO",
    "engine_invariant",
}
VALID_PRIORITIES = {"P0", "P1", "P2"}
REQUIRED_CASE_FIELDS = {
    "id",
    "category",
    "purpose",
    "inputs",
    "expected_v1",
    "expected_v2",
    "policy_scope",
    "rationale",
    "test_priority",
    "pending_dependencies",
}
REQUIRED_CATEGORIES = {
    "input_schema",
    "cache_context",
    "media_download",
    "aggregation_error",
    "helper_degradation",
    "qwen_runtime",
    "checkpoint_resume",
    "export_roundtrip",
    "mock_backend_progress",
    "v2_policy_style",
    "policy_guardrail",
}
URL_RE = re.compile(r"(?:https?|ftp)://[^\s\"'|]+", re.IGNORECASE)


def _load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def test_manifest_schema_and_unique_ids() -> None:
    manifest = _load_json(MANIFEST_PATH)
    assert manifest["task_id"] == "A01"
    assert "does NOT validate AI Engine" in manifest["disclaimer"]

    cases = manifest["cases"]
    assert len(cases) >= 25

    ids: set[str] = set()
    categories: set[str] = set()
    for case in cases:
        missing = REQUIRED_CASE_FIELDS - set(case.keys())
        assert not missing, f"Case {case.get('id')} missing fields: {missing}"
        assert case["id"] not in ids, f"Duplicate manifest ID: {case['id']}"
        ids.add(case["id"])
        categories.add(case["category"])

        assert case["policy_scope"] in VALID_POLICY_SCOPES, f"Bad scope in {case['id']}"
        assert case["test_priority"] in VALID_PRIORITIES, f"Bad priority in {case['id']}"
        assert "source_ref" in case["expected_v1"], f"Missing V1 source_ref in {case['id']}"
        assert isinstance(case["pending_dependencies"], list)

        if case["policy_scope"] == "pending_PO":
            assert "PO" in case["pending_dependencies"], f"{case['id']} must list PO in pending_dependencies"
            assert case["expected_v2"].get("policy_status") == "pending_PO"

    missing_cats = REQUIRED_CATEGORIES - categories
    assert not missing_cats, f"Manifest missing required categories: {missing_cats}"


def test_all_urls_use_reserved_invalid_domain() -> None:
    """Guarantee zero real/private URLs in all committed synthetic JSON files."""
    for path in (MANIFEST_PATH, MOCK_DOWNLOADS_PATH, MOCK_PROGRESS_PATH):
        text = path.read_text(encoding="utf-8")
        urls = URL_RE.findall(text)
        for url in urls:
            host = urlparse(url).hostname or ""
            assert host.endswith(".invalid"), f"Non-reserved URL host found in {path.name}: {url}"


def test_mock_downloads_covers_required_error_groups() -> None:
    data = _load_json(MOCK_DOWNLOADS_PATH)
    codes = {s.get("error_code") for s in data["scenarios"] if s.get("error_code")}
    expected_codes = {
        "HTTP_401",
        "HTTP_403",
        "HTTP_404",
        "CONNECT_TIMEOUT",
        "SIZE_LIMIT_EXCEEDED",
        "NON_HTTP_SCHEME",
        "DECODE_ERROR",
        "NOT_MEDIA",
        "PIXEL_LIMIT_EXCEEDED",
    }
    assert expected_codes.issubset(codes)


def test_v2_visual_cases_do_not_claim_vision_accuracy() -> None:
    manifest = _load_json(MANIFEST_PATH)
    v2_cases = [c for c in manifest["cases"] if c["category"] == "v2_policy_style"]
    assert len(v2_cases) >= 11
    for c in v2_cases:
        inputs_str = json.dumps(c["inputs"])
        assert "evidence_descriptor" in inputs_str, f"{c['id']} must use textual evidence descriptor"
