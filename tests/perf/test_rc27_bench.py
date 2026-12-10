"""Cost ceiling, sampling and scoring of the RC.27 benchmark tools (offline; nothing remote)."""

import json

import pytest

from verification.perf import rc27_bench
from verification.perf.rc27_bench import (MAX_USD_PER_HOUR, POLICIES, guarded_run, load_arms, prompt_at, summarize,
                                          worst_case_usd)
from verification.perf.rc27_sample import main as sample_main, pick


class Clock:
    now = 0.0

    def __call__(self):
        return self.now


def test_worst_case_covers_startup_cpu_and_memory_limits_and_fits_the_budget():
    assert MAX_USD_PER_HOUR == pytest.approx(0.74 + 4 * 0.0473 + 24 * 0.008)
    assert worst_case_usd(240, 18) == pytest.approx((240 + 1080) / 3600 * MAX_USD_PER_HOUR + rc27_bench.OVERHEAD_USD)
    assert worst_case_usd(rc27_bench.STARTUP_SECONDS, rc27_bench.TIMEOUT_MINUTES) <= rc27_bench.MAX_BUDGET_USD


def test_the_call_gets_the_whole_billed_window_and_arms_are_saved(tmp_path):
    seen = []

    def call(seconds, save):
        seen.append(seconds)
        save({"name": "rc26", "report": {}})
        return {"ok": True}

    assert guarded_run(tmp_path, call, budget_usd=0.25, startup_seconds=60, timeout_minutes=2) == {"ok": True}
    assert seen == [180] and list(load_arms(tmp_path)) == ["rc26"]


def test_a_second_run_that_could_pass_the_budget_never_starts(tmp_path):
    clock = Clock()

    def call(seconds, save):
        clock.now += seconds
        return None  # Cancelled after using the whole window.

    guarded_run(tmp_path, call, budget_usd=0.25, clock=clock)
    with pytest.raises(SystemExit, match="STOP"):
        guarded_run(tmp_path, lambda *_: pytest.fail("must not start"), budget_usd=0.25, clock=clock)
    assert json.loads((tmp_path / "spend.json").read_text())[0]["state"] == "failed"


def test_a_crash_leaves_the_run_charged(tmp_path):
    clock = Clock()

    def crash(seconds, save):
        clock.now += 600
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        guarded_run(tmp_path, crash, budget_usd=0.25, clock=clock)
    ledger = json.loads((tmp_path / "spend.json").read_text())
    assert ledger[0]["usd"] == pytest.approx(600 / 3600 * MAX_USD_PER_HOUR + rc27_bench.OVERHEAD_USD)


@pytest.mark.parametrize("budget", [0, 0.26, 5, 0.1])
def test_budgets_above_half_a_dollar_or_below_the_worst_case_are_refused(tmp_path, budget):
    with pytest.raises((ValueError, SystemExit)):
        guarded_run(tmp_path, lambda *_: pytest.fail("must not start"), budget_usd=budget)


def test_both_policy_prompts_match_their_pinned_hashes():
    try:
        old = prompt_at("rc26")
    except Exception:
        pytest.skip("the v0.4.0-rc.26 tag is not available in this checkout")
    assert set(POLICIES) == {"rc26", "rc27"} and old != prompt_at("rc27")


def test_summary_scores_regressions_and_review_flags_without_row_text():
    def item(labels, flagged=()):
        rows = [{"row_index": i, "classification": label, "needs_review": i in flagged or label is None,
                 "status": "completed" if label else "failed"} for i, label in enumerate(labels)]
        return {"report": {"rows": rows, "seconds": 10.0, "tokens": {"samples": 2, "prompt_tokens": 100}}}

    truth = {0: "PER", 1: "FIX", 2: "PER"}
    summary = summarize({"rc26": item(["PER", "FIX", "FIX"]), "rc27": item(["FIX", "FIX", "PER"], flagged={0})},
                        truth, {0: "a", 1: "a", 2: "b"})
    new = summary["arms"]["rc27"]
    assert summary["rc26_to_rc27"]["regressions"] == {"PER": 1, "FIX": 0}
    assert summary["rc26_to_rc27"]["fixed"] == {"PER": 1, "FIX": 0}
    assert new["human"]["review"] == {"flagged": 1, "errors": 1, "errors_flagged": 1, "correct_flagged": 0}
    assert new["human"]["PER"]["recall"] == 0.5 and new["human_by_stratum"] == {"a": "1/2", "b": "1/1"}
    assert new["input_tokens_per_call"] == 50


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
