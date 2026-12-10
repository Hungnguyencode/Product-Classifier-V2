"""Row selection, streaming, parse diagnosis and cost caps of the RC.27 diagnosis (offline; nothing remote)."""

import base64
import json

import pytest

from product_classifier.policy_v2 import parse_assessment
from verification.perf import rc27_diag
from verification.perf.rc27_diag import parse_reason, reserve, select, settle, shape, stream_snapshot, worst_usd

GOOD = '{"classification":"FIX","confidence":0.9,"needs_review":false,"evidence":["commercial_art"]}'


def test_selection_takes_every_invalid_row_and_a_few_correct_controls():
    row = lambda label, *errors: {"classification": label, "status": "completed" if label else "failed",
                                  "errors": list(errors)}
    new = [row(None, "QWEN_INVALID_OUTPUT"), row("PER"), row("FIX"), row("PER"), row(None, "MEDIA_ERROR")]
    old = [row("FIX"), row("FIX"), row("FIX"), row("PER"), row(None)]
    truth = {0: "PER", 1: "PER", 2: "FIX", 3: "PER"}
    assert select(old, new, truth) == [(0, "failed"), (1, "control"), (2, "control")]


def test_snapshot_is_streamed_entry_by_entry(tmp_path):
    assets = {"https://h/a.png": [base64.b64encode(b"A" * 50).decode(), "image/png"],
              "https://h/b \"q\".pdf": ["", "application/pdf"]}
    path = tmp_path / "snapshot.json"
    path.write_text(json.dumps({"rows": [{"title": "x"}], "assets": assets}), encoding="utf-8")
    stream = stream_snapshot(path)
    assert next(stream) == [{"title": "x"}]
    assert {url: (base64.b64decode(raw), mime) for url, raw, mime in stream} == {
        "https://h/a.png": (b"A" * 50, "image/png"), "https://h/b \"q\".pdf": (b"", "application/pdf")}
    path.write_text(path.read_text(encoding="utf-8")[:-10], encoding="utf-8")
    with pytest.raises(ValueError):
        list(stream_snapshot(path))


@pytest.mark.parametrize("raw,reason", [
    (GOOD, None),
    ("The artwork shows a name.", "no JSON object"),
    ("Let me think. " + GOOD, "text before JSON"),
    (GOOD + " Because it is merchandise.", "text after JSON"),
    (GOOD[:60], "unterminated or malformed JSON"),
    (GOOD.replace('"commercial_art"', '"athlete_merch"'), "unknown evidence code"),
    (GOOD.replace('"confidence":0.9,', ""), "missing confidence"),
])
def test_parse_reason_agrees_with_the_production_parser(raw, reason):
    assert parse_reason(raw) == reason
    assert (parse_assessment(raw) is None) == (reason is not None)


def test_shape_counts_repetition_without_returning_text():
    raw = '{"classification":"FIX","evidence":[' + '"generic_design",' * 30
    seen = shape(raw)
    assert seen["evidence_codes_listed"] == 30 and seen["distinct_codes"] == 1
    assert seen["most_repeated_trigram"] > 20 and not seen["think"]


def test_worst_case_of_both_calls_fits_the_approved_budget():
    cpu = worst_usd(rc27_diag.CPU_RATE, 60, 200)
    gpu = worst_usd(rc27_diag.GPU_RATE, 75, 320) + rc27_diag.OVERHEAD_USD
    assert cpu + gpu <= rc27_diag.DIAG_BUDGET_USD and 0.34 + cpu + gpu <= rc27_diag.TOTAL_BUDGET_USD


def test_a_call_that_would_pass_either_cap_is_refused_before_it_starts(tmp_path):
    reserve(tmp_path, "capture", 0.02, prior_usd=0.34)
    with pytest.raises(SystemExit):
        reserve(tmp_path, "generate", 0.14, prior_usd=0.34)  # Diagnosis cap.
    with pytest.raises(SystemExit):
        reserve(tmp_path, "generate", 0.12, prior_usd=0.40)  # Overall cap.
    reserve(tmp_path, "generate", 0.12, prior_usd=0.34)
    settle(tmp_path, "capture", 0.005, "done")
    settle(tmp_path, "generate", 9.0, "failed")  # Never more than what was reserved.
    ledger = json.loads((tmp_path / "spend.json").read_text())
    assert [e["usd"] for e in ledger] == [0.005, 0.12]


def test_raw_outputs_cannot_be_written_inside_the_repository(tmp_path):
    with pytest.raises(SystemExit):
        rc27_diag.main([str(tmp_path), str(tmp_path), "verification/out"])
