"""Benchmark plumbing on synthetic data only. These are NOT performance or quality results."""

import csv
from pathlib import Path
import io
import json

import pytest
from PIL import Image

from product_classifier.runtime_v2 import Runtime
from verification.perf.arms import ARMS, AbstainWorker, finalize, run_arm
from verification.perf.metrics import cost_report, fallback_rate, gpu_summary, load_truth, score

from .fakes import FakeQwen, helpers, row


def write_truth(path, rows):
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        writer.writerow(["row_index", "label", "split"])
        writer.writerows(rows)
    return path


def test_truth_requires_separate_calibration_and_test_splits(tmp_path):
    ok = write_truth(tmp_path / "t.csv", [(0, "PER", "calibration"), (1, "FIX", "test")])
    assert load_truth(ok) == {0: ("PER", "calibration"), 1: ("FIX", "test")}
    for rows in ([(0, "PER", "test")], [(0, "PER", "calibration")], [(0, "PER", "test"), (0, "FIX", "calibration")],
                 [(0, "MAYBE", "test"), (1, "FIX", "calibration")], [(0, "PER", "dev"), (1, "FIX", "test")]):
        with pytest.raises(ValueError):
            load_truth(write_truth(tmp_path / "bad.csv", rows))


def test_score_reports_precision_recall_macro_f1_and_never_counts_failures_as_fix():
    truth = {0: ("PER", "test"), 1: ("PER", "test"), 2: ("FIX", "test"), 3: ("FIX", "test"), 4: ("PER", "test"),
             9: ("PER", "calibration")}
    results = [
        dict(row_index=0, status="completed", classification="PER"),
        dict(row_index=1, status="completed", classification="FIX"),
        dict(row_index=2, status="completed", classification="FIX"),
        dict(row_index=3, status="completed", classification="PER"),
        dict(row_index=4, status="failed", classification=None),
        dict(row_index=9, status="completed", classification="FIX"),  # Calibration rows never enter the test score.
    ]
    s = score(results, truth)
    assert s["cohort"] == 5 and s["covered"] == 4 and s["uncovered"] == {"PER": 1, "FIX": 0}
    assert s["per"]["PER"]["precision"] == 0.5 and s["per"]["PER"]["recall"] == 0.5
    assert s["per"]["PER"]["recall_all_cohort"] == pytest.approx(1 / 3)  # The failed PER stays in the denominator.
    assert s["macro_f1"] == pytest.approx(0.5) and s["coverage"] == 0.8


def test_cost_gpu_and_fallback_helpers():
    assert cost_report(3600, 2000, 0.59)["usd_per_1000_rows"] == pytest.approx(0.295)
    assert gpu_summary([]) is None
    summary = gpu_summary([{"utilization_pct": 10, "device_memory_mib": 5}, {"utilization_pct": 90, "device_memory_mib": 9}])
    assert summary["max_pct"] == 90 and summary["peak_memory_mib"] == 9 and summary["share_ge_50pct"] == 0.5
    assert fallback_rate(None) == 1.0
    assert fallback_rate({"routed_fix": 3, "clip_class": 1, "shadow_agree": 99}) == 0.25


def png(color):
    buffer = io.BytesIO()
    Image.new("RGB", (32, 32), color).save(buffer, "PNG")
    return buffer.getvalue()


@pytest.mark.parametrize("arm", ARMS)
def test_every_arm_runs_end_to_end_on_synthetic_data_and_reports_all_required_fields(tmp_path, arm):
    rows = [dict(row(f"fix {i}"), designs=f"https://example.test/{i}.png") for i in range(12)]
    blobs = {f"https://example.test/{i}.png": (png((i * 7 % 256, i, 0)), "image/png") for i in range(12)}
    calibration = tmp_path / "cal.json"
    calibration.write_text(json.dumps({"calibration": {
        "validated": True, "calibration_set": "c", "test_set": "t", "fix_precision": 0.999, "routed_count": 500,
        "approved_by": "PO"}}))
    truth = load_truth(write_truth(tmp_path / "t.csv", [(i, "FIX", "test" if i % 2 else "calibration") for i in range(12)]))
    pattern = dict(ocr="", faces=0, clip="typography", margin=-0.3, scores={"typography": 0.9, "x": 0.1})
    worker = AbstainWorker() if arm == "cv-only" else FakeQwen(batched=True)
    report = run_arm(arm, rows, lambda url: blobs[url], lambda _c: Runtime((worker,), helpers(**pattern), (0,)),
                     tmp_path, dataset_sha="sha", calibration=calibration)
    finalize(report, truth, 0.59)
    for key in ("seconds", "worker_seconds", "rows_per_hour", "stage_seconds", "cost", "quality", "qwen_fallback_rate"):
        assert key in report
    assert len(report["rows"]) == 12 and [r["row_index"] for r in report["rows"]] == list(range(12))
    assert report["quality"]["cohort"] == 6
    if arm == "cv-only":
        assert report["quality"]["coverage"] == 1.0 and report["qwen_fallback_rate"] == 0.0  # All decorative.
    if arm == "hybrid":
        assert report["qwen_fallback_rate"] < 1.0 and worker.calls == []  # Every pattern row was routed.
    if arm in ("v2", "fast"):
        assert report["qwen_fallback_rate"] == 1.0


def test_router_arms_refuse_to_run_without_a_validated_calibration(tmp_path):
    with pytest.raises(ValueError, match="calibration"):
        run_arm("hybrid", [row()], lambda u: (b"", ""), lambda _c: Runtime((FakeQwen(),), helpers(), (0,)),
                tmp_path, dataset_sha="s", calibration=None)


def _args(tmp_path, **kw):
    from types import SimpleNamespace
    snap = tmp_path / "s.json"
    snap.write_text("{}")
    base = dict(arms=["v2", "fast"], snapshot=snap, work=tmp_path / "w", model_dir=tmp_path, truth=None,
                router_calibration=None, usd_per_hour=0.6, batch_size=8, budget_usd=1.0, arm_timeout_minutes=20)
    return SimpleNamespace(**{**base, **kw})


def test_benchmark_refuses_a_run_whose_worst_case_exceeds_the_budget(tmp_path):
    from verification.perf.arms import compare
    with pytest.raises(SystemExit, match="exceeds"):
        compare(_args(tmp_path, budget_usd=0.1))
    assert not (tmp_path / "w").exists()


def _fake_runner(statuses):
    def run(command, check, timeout):
        arm = command[4]
        work = Path(command[6])
        if statuses[arm] == "timeout":
            import subprocess as sp
            raise sp.TimeoutExpired(command, timeout)
        if statuses[arm] == "ok":
            rows = [dict(row_index=i, status="completed", classification="FIX") for i in range(3)]
            if statuses.get("worse") and arm == "fast":
                rows[0] = dict(row_index=0, status="failed", classification=None)
            (work / "arm.json").write_text(json.dumps({
                "arm": arm, "rows": rows, "seconds": 10.0, "worker_seconds": 10.0, "input_sha256": statuses["sha"],
                "platform": {"p": 1}, "model_revisions": {"m": 1}, "cost": {"usd_total": 0.01}}))
    return run


def test_benchmark_stops_on_timeout_failure_and_flags_a_worse_fast_arm(tmp_path, monkeypatch):
    import hashlib
    from pathlib import Path as P
    from verification.perf import arms
    sha = hashlib.sha256(b"{}").hexdigest()
    monkeypatch.setattr(arms.subprocess, "run", _fake_runner({"v2": "timeout", "fast": "ok", "sha": sha}))
    arms.compare(_args(tmp_path, work=tmp_path / "a"))
    out = json.loads((tmp_path / "a" / "comparison.json").read_text())
    assert out["stop"].startswith("STOP: v2") and "fast" not in out["arms"]
    monkeypatch.setattr(arms.subprocess, "run", _fake_runner({"v2": "ok", "fast": "ok", "worse": True, "sha": sha}))
    arms.compare(_args(tmp_path, work=tmp_path / "b"))
    out = json.loads((tmp_path / "b" / "comparison.json").read_text())
    assert out["stop"].startswith("FLAG") and out["arms"]["fast"]["agreement_vs_v2"]["agreement"] == pytest.approx(2 / 3)
