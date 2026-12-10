"""Budget guard, resume and sampling of the RC.27 benchmark tools (offline; nothing remote)."""

import json

import pytest

from verification.perf.rc27_bench import POLICIES, prompt_at, run_arms, summarize
from verification.perf.rc27_sample import main as sample_main, pick

ARMS = [{"name": "rc26"}, {"name": "rc27"}]


class Clock:
    now = 0.0

    def __call__(self):
        return self.now


def runner(tmp_path, call, budget=0.5, timeout=12, clock=None):
    return run_arms(ARMS, tmp_path, call, usd_per_hour=1.2, timeout_minutes=timeout, budget_usd=budget,
                    clock=clock or Clock())


def test_finished_arms_are_saved_and_not_paid_twice(tmp_path):
    calls = []
    reports, _ = runner(tmp_path, lambda arm, seconds: calls.append(arm["name"]) or {"arm": arm["name"]})
    again, _ = runner(tmp_path, lambda arm, seconds: pytest.fail("a saved arm must not run again"))
    assert calls == ["rc26", "rc27"] and again == reports


def test_it_stops_before_an_arm_that_could_pass_the_budget(tmp_path):
    clock, calls = Clock(), []

    def call(arm, seconds):
        calls.append(seconds)
        clock.now += seconds  # The arm used its whole window.
        return {}

    reports, spent = runner(tmp_path, call, timeout=20, clock=clock)  # Worst case $0.41 per arm.
    assert list(reports) == ["rc26"] and calls == [1230] and spent <= 0.5


def test_an_interrupted_arm_stays_charged(tmp_path):
    def crash(arm, seconds):
        raise KeyboardInterrupt

    clock = Clock()
    clock.now = 0.0
    with pytest.raises(KeyboardInterrupt):
        runner(tmp_path, crash, clock=clock)
    ledger = json.loads((tmp_path / "spend.json").read_text())
    assert [entry["state"] for entry in ledger] == ["failed"]
    reports, _ = runner(tmp_path, lambda arm, seconds: None, clock=clock)
    assert reports == {}


@pytest.mark.parametrize("budget", [0, 0.51, 5])
def test_the_budget_can_never_exceed_half_a_dollar(tmp_path, budget):
    with pytest.raises(ValueError):
        runner(tmp_path, lambda *_: {}, budget=budget)


def test_both_policy_prompts_match_their_pinned_hashes():
    try:
        old = prompt_at("rc26")
    except Exception:
        pytest.skip("the v0.4.0-rc.26 tag is not available in this checkout")
    assert set(POLICIES) == {"rc26", "rc27"} and old != prompt_at("rc27")


def test_summary_counts_label_changes_without_row_text():
    def result(name, labels):
        rows = [{"row_index": i, "classification": label, "needs_review": label is None,
                 "status": "completed" if label else "failed"} for i, label in enumerate(labels)]
        return {"timings": {}, "arms": {name: {"rows": rows, "seconds": 10.0, "gpu": None, "stage_seconds": {}}}}

    summary = summarize({"rc26": result("rc26", ["PER", None]), "rc27": result("rc27", ["FIX", None])}, 0.1)
    assert summary["changed_labels"] == 1 and summary["arms"]["rc27"]["FAILED"] == 1
    scored = summarize({"rc27": result("rc27", ["PER", "FIX"])}, 0.1,
                       {0: ("PER", "test"), 1: ("FIX", "calibration")})["arms"]["rc27"]["human"]
    assert scored["test"]["per"]["PER"]["recall"] == 1 and scored["calibration"]["accuracy"] == 1


def test_sample_strata_use_human_labels_and_are_deterministic():
    rows = [{"title": f"t{i}", "designs": f"https://h/{i}.{'pdf' if i == 3 else 'png'}", "thumbnail": ""}
            for i in range(5)]
    truth = [{"sample": "a", "label": "PER", "key": ("t0", "https://h/0.png", "")},
             {"sample": "b", "label": "FIX", "key": ("t1", "https://h/1.png", "")}]
    results = {0: {"classification": "FIX"}, 2: {"status": "failed"}}
    chosen = pick(rows, truth, results)
    assert chosen == [(0, "per_missed", "a"), (1, "fix", "b"), (2, "failed", None), (3, "pdf", None)]
    assert chosen == pick(rows, truth, results)


def test_snapshot_with_customer_data_cannot_be_written_inside_the_repository(tmp_path):
    with pytest.raises(SystemExit):
        sample_main(["--job", str(tmp_path), "--labels", "x.xlsx", "--out", "verification/out"])
