"""Parser V2.1-strict proposal (PO-gated, not wired): backward compatible, strict, explicit review flag."""

import json

import pytest

from product_classifier import parser_v21
from product_classifier.parser_v21 import INVALID, UNKNOWN_EVIDENCE, parse_assessment_v21, policy_identity
from product_classifier.policy_v2 import POLICY_VERSION, parse_assessment


def out(**fields):
    base = {"classification": "FIX", "confidence": 0.9, "needs_review": False, "evidence": ["commercial_art"]}
    base.update(fields)
    return json.dumps({k: v for k, v in base.items() if v is not ...})


V2_ACCEPTED = [
    out(),
    out(classification="PER", evidence=["personal_photo", "personal_text"]),
    out(evidence=[]),
    out(evidence=["ambiguous"]),
    out(confidence=1),
    "<think>x</think>" + out(),
    "```json\n" + out() + "\n```",
    '{"classification":"FIX","classification":"PER","confidence":0.5,"needs_review":false,"evidence":[]}',
]


@pytest.mark.parametrize("raw", V2_ACCEPTED)
def test_everything_v2_accepts_is_unchanged(raw):
    assert parse_assessment(raw) is not None
    assert parse_assessment_v21(raw) == (parse_assessment(raw), ())


@pytest.mark.parametrize("label", ["FIX", "PER"])
@pytest.mark.parametrize("evidence", [["religious_art"], ["religious_art", "commercial_art"],
                                      ["landscape_art", "typography", "illustrated_style"]])
def test_unknown_evidence_keeps_the_model_label_and_forces_review(label, evidence):
    raw = out(classification=label, evidence=evidence, needs_review=False)
    assert parse_assessment(raw) is None  # Today: QWEN_INVALID_OUTPUT.
    assessment, diagnostics = parse_assessment_v21(raw)
    assert diagnostics == (UNKNOWN_EVIDENCE,)
    assert assessment.classification == label  # Never relabelled, never defaulted to FIX.
    assert assessment.needs_review is True
    assert assessment.evidence == tuple(code for code in evidence if code == "commercial_art")


BAD = out(evidence=["religious_art"])  # Recoverable by itself; each case below adds one more defect.


@pytest.mark.parametrize("raw", [
    None, "", "not json", BAD[:-1], BAD + " thanks", "Sure: " + BAD, BAD + BAD, "```json\n" + BAD,
    json.dumps([json.loads(BAD)]), json.dumps(dict(json.loads(BAD), extra=1)),
    out(evidence=["religious_art"], needs_review=...), out(evidence=["religious_art"], confidence=...),
    out(evidence=..., classification="FIX"),
    out(evidence=["religious_art"], classification="MAYBE"), out(evidence=["religious_art"], classification="per"),
    out(evidence=["religious_art"], confidence=True), out(evidence=["religious_art"], confidence=1.5),
    out(evidence=["religious_art"], confidence="0.9"), out(evidence=["religious_art"], needs_review="false"),
    out(evidence=["religious_art"]).replace("0.9", "NaN"), out(evidence=["religious_art"]).replace("0.9", "Infinity"),
    out(evidence="religious_art"), out(evidence=[]).replace("[]", '["Religious Art"]'),
    out(evidence=["religious_art", 3]), out(evidence=["x" * 65]), out(evidence=["a"] * 9),
    '{"classification":"FIX","confidence":0.9,"needs_review":false,"needs_review":true,"evidence":["religious_art"]}',
    "x" * 5000,
])
def test_strict_schema_rejects_everything_else(raw):
    assert parse_assessment_v21(raw) == (None, (INVALID,))


def test_policy_is_versioned_apart_from_v2():
    identity = policy_identity()
    assert identity["version"] != POLICY_VERSION and identity["version"].startswith(POLICY_VERSION + "+")
    assert identity["parser"] == parser_v21.PARSER_VERSION and len(identity["sha256"]) == 64


def test_not_wired_into_any_worker_path():
    """Enabling it is a PO policy decision plus a client/worker protocol change (signature), never an env flag."""
    from pathlib import Path

    source = Path(parser_v21.__file__).parent
    users = [path.name for path in source.rglob("*.py") if path.name != "parser_v21.py"
             and "parser_v21" in path.read_text(encoding="utf-8")]
    assert users == []
