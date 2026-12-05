"""Offline checks for the final benchmark analysis tools (synthetic data only, no Modal import)."""

import json

from verification.perf import final_hybrid, final_report


def test_metrics_keep_coverage_separate_from_accuracy():
    m = final_report.metrics([("PER", "PER"), ("FIX", "FIX"), ("FIX", "PER"), ("PER", None)])
    assert m["covered"] == 3 and abs(m["coverage"] - 0.75) < 1e-9
    assert m["PER"]["precision"] == 0.5 and m["PER"]["recall"] == 1.0 and m["FIX"]["recall"] == 0.5
    assert m["accuracy"] == round(2 / 3, 4)


def test_hybrid_follows_first_per_wins_and_never_turns_failed_into_fix():
    routed = {"router": "routed_fix", "qwen": "FIX"}
    assert final_hybrid.hybrid_label([routed, {"router": "ocr_text", "qwen": "PER"}]) == "PER"
    assert final_hybrid.hybrid_label([{"router": "weak_clip", "qwen": None}]) is None
    assert final_hybrid.hybrid_label([routed]) == "FIX"


def test_evaluate_uses_only_scored_human_labels_and_reports_gates():
    labels = [{"label": "FIX", "split": "test", "scored": True}, {"label": "PER", "split": "test", "scored": True},
              {"label": "FIX", "split": "calibration", "scored": True}, {"label": "PER", "split": "test", "scored": False}]
    payload = {"refs": [["l600", 0], ["l600", 1], ["l600", 2], ["l600", 3], ["inv16", 0]]}
    shadow = [{"row_index": i, "router": "routed_fix" if i == 0 else "ocr_text", "qwen": q, "ocr_chars": c,
               "faces": 0, "margin": 0.1, "gap": 0.2}
              for i, q, c in ((0, "FIX", 0), (1, "PER", 50), (2, "FIX", 1), (3, "PER", 40), (4, None, 0))]
    results = [{"row_index": i, "status": "completed", "classification": q} for i, q in ((0, "FIX"), (1, "PER"),
                                                                                         (2, "FIX"), (3, "PER"))]
    results.append({"row_index": 4, "status": "failed", "classification": None})
    report = final_hybrid.evaluate(labels, payload, {"results": results, "shadow": shadow})
    assert report["test"]["rows"] == 2  # The unscored row 3 and the unlabeled row 4 are excluded.
    assert report["test"]["routed_artworks"] == 1 and report["test"]["routed_fix_precision"] == 1.0
    assert report["gates"]["test_routed_count"] is False and report["gates"]["approver_named"] is False
    json.dumps(report)


def test_report_summarizes_arms_against_the_baseline(tmp_path):
    labels = [{"label": "PER", "split": "test", "scored": True}, {"label": "FIX", "split": "calibration", "scored": True}]
    payload = {"refs": [["l600", 0], ["l600", 1]]}
    def arm(classes, wall):
        return {"results": [{"row_index": i, "status": "completed" if c else "failed", "classification": c,
                             "errors": [] if c else ["QWEN_INVALID_OUTPUT"]} for i, c in enumerate(classes)],
                "wall_seconds": wall, "rows_per_hour": 2 / wall * 3600, "tokens": {"prompt_tokens": 80,
                "padded_prompt_tokens": 100}, "invalid": [{"reason": "malformed_json"}] if None in classes else []}
    path = tmp_path / "r.json"
    path.write_text(json.dumps({"gpu": "L4", "cpu": 4.0, "result": {"arms": {"base": arm(["PER", "FIX"], 10),
                                                                              "cand": arm(["PER", None], 5)}}}))
    table = final_report.summarize(labels, payload, final_report.load([path]), "base")
    assert table["cand"]["diff_vs_baseline"] == 1 and table["cand"]["invalid_reasons"] == {"malformed_json": 1}
    assert table["base"]["pad_waste"] == 0.2 and table["cand"]["quality_all"]["coverage"] == 0.5
    assert table["cand"]["usd_per_1000"] < table["base"]["usd_per_1000"]


def test_invalid_output_categories_are_structural_and_carry_no_model_text():
    import pytest
    final_bench = pytest.importorskip("verification.perf.final_bench")
    from product_classifier.policy_v2 import EVIDENCE_CODES, parse_assessment

    good = {"classification": "FIX", "confidence": 0.9, "needs_review": False, "evidence": [sorted(EVIDENCE_CODES)[0]]}
    assert parse_assessment(json.dumps(good)) is not None
    cases = {
        "": "empty", "Sorry, John Smith": "no_json_object", '{"classification": "PER", "conf': "truncated_or_malformed_json",
        json.dumps(good) + " trailing words": "json_with_extra_text",
        json.dumps(dict(good, classification="MAYBE")): "bad_label:other",
        json.dumps(dict(good, classification="unknown")): "bad_label:UNKNOWN",
        json.dumps(dict(good, classification="Jane Doe's name")): "bad_label:other",
        json.dumps(dict(good, classification="John")): "bad_label:other",
        json.dumps(dict(good, classification="fix ")): "bad_label:case_or_space",
        json.dumps(dict(good, confidence=1.5)): "confidence_out_of_range",
        json.dumps(dict(good, needs_review="no")): "bad_needs_review_type",
        json.dumps(dict(good, evidence=["portrait_of_jane"])): "bad_evidence:unknown_x1",
        json.dumps(dict(good, evidence=["Jane Doe", "x"])): "bad_evidence:unknown_x2",
        json.dumps(dict(good, evidence=[sorted(EVIDENCE_CODES)[0].upper()])): "bad_evidence:case_or_space",
        json.dumps({k: v for k, v in good.items() if k != "evidence"}): "missing:evidence",
        "<think>unfinished": "think_block",
        "\x60\x60\x60json\n" + json.dumps(dict(good, confidence="high")) + "\n\x60\x60\x60": "bad_confidence_type",
    }
    for raw, expected in cases.items():
        assert final_bench._categorize(raw) == expected, raw
    out = json.dumps([final_bench._categorize(raw) for raw in cases]).lower()
    assert "jane" not in out and "john" not in out


def test_chunk_merge_concatenates_rows_and_sums_time(tmp_path):
    from verification.perf import final_merge

    def chunk(offset, wall):
        return {"spec": {"name": "x", "offset": offset, "rows": 2, "precision": "bf16"}, "state": "COMPLETED",
                "results": [{"row_index": offset + i} for i in range(2)], "shadow": [{"row_index": offset}],
                "invalid": [], "wall_seconds": wall, "qwen_gpu_idle_seconds": 1.0,
                "tokens": {"calls": 1, "max_generated": 10 * wall}, "vram_peak_allocated": wall}
    arms = {"l4_c2": chunk(2, 3.0), "l4_c1": chunk(0, 1.0), "other": {}}
    merged = final_merge.merge(arms, "l4")
    assert [r["row_index"] for r in merged["results"]] == [0, 1, 2, 3] and merged["wall_seconds"] == 4.0
    assert merged["tokens"] == {"calls": 2, "max_generated": 30.0} and merged["spec"]["precision"] == "bf16"
    import pytest
    with pytest.raises(ValueError):
        final_merge.merge({"l4_c1": {"error": "x", "spec": {}}}, "l4")
