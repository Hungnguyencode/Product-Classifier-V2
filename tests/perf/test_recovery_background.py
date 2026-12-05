"""Section 15 end to end: the windowed background runner with the fast engine, the opt-in adaptive Recovery
policy and reuse, across a Pause/Resume. Same fixture and expectations as the frozen V2 background tests."""

import json

from product_classifier import modal_background
from tests.parity.test_modal_background import background  # noqa: F401  (pytest fixture)


def _fast(monkeypatch, policy):
    for name, value in {"PC_ENGINE": "fast", "PC_FAST_HOST_LIMIT": "4", "PC_FAST_MEDIA_WORKERS": "4",
                        "PC_RECOVERY_POLICY": policy, "PC_FAST_REUSE_MB": "64"}.items():
        monkeypatch.setenv(name, value)


def test_adaptive_recovery_plan_and_ledger_survive_pause_resume(background, monkeypatch, capsys):  # noqa: F811
    b = background
    _fast(monkeypatch, "adaptive")
    job = b.backend.prepare_rows(b.rows)
    submitted = b.backend.submit()
    checkpoint = modal_background.Run.checkpoint

    def pause_at_boundary(self, *args, **kwargs):
        checkpoint(self, *args, **kwargs)
        if self.state["normal"]["outcome"] == "COMPLETED" and self.job["attempt"] == 1:
            self.ledger.put(f"bg-pause:{self.key}", self.job["input_sha256"])
            self.last_control = 0

    monkeypatch.setattr(modal_background.Run, "checkpoint", pause_at_boundary)
    b.execute(b.sdk.calls[submitted["modal_call_id"]])
    b.backend.poll()
    paused = b.backend.fetch_results()
    assert paused["state"] == "PARTIAL" and paused["result"]["recovery_pending"]
    state_path = b.sdk.volume.root / job["job_id"] / "background/state.json"
    state = json.loads(state_path.read_bytes())
    assert state["eligible"] == [4]  # Only the transient failure; access denied is not eligible.
    assert list(state["recovery_causes"]["4"].values()) == ["FETCH_TIMEOUT"]
    assert state["recovery_plan"] == {"version": 1, "policy": "adaptive", "order": [4]}
    initial = b.backend.results()

    monkeypatch.setenv("PC_RECOVERY_POLICY", "full")  # An environment change must not re-plan a started job.
    again = b.backend.resume()
    b.execute(b.sdk.calls[again["modal_call_id"]])
    b.backend.poll()
    final = b.backend.fetch_results()
    assert final["state"] == "COMPLETED" and final["result"]["recovered"] == 1
    results = b.backend.results()
    assert [r["row_index"] for r in results] == list(range(6))  # No lost or duplicate rows.
    assert results[:4] == initial[:4] and results[5] == initial[5] and results[4]["classification"] == "FIX"
    assert b.downloads["transient"] == 2 and b.downloads["denied"] == 1  # One Recovery attempt, no repeats.
    state = json.loads(state_path.read_bytes())
    assert state["recovery_plan"]["policy"] == "adaptive"
    entry = state["recovery_ledger"]["rows"]["4"]
    assert entry["outcome"] == "resolved" and sum(s["attempts"] for s in entry["sources"].values()) == 1
    log = capsys.readouterr().out
    assert "PC_RECOVERY_LEDGER" in log and '"policy": "adaptive"' in log
    exports = json.loads((b.sdk.volume.root / job["job_id"] / "a2/exports.json").read_bytes())
    assert set(exports) == set(modal_background.EXPORT_NAMES)  # All five exports still published.


def test_full_policy_fast_run_matches_the_frozen_expectations(background, monkeypatch):  # noqa: F811
    b = background
    _fast(monkeypatch, "full")
    job = b.backend.prepare_rows(b.rows)
    submitted = b.backend.submit()
    b.execute(b.sdk.calls[submitted["modal_call_id"]])
    b.backend.poll()
    assert b.backend.fetch_results()["result"]["recovered"] == 1
    # V2 fixture: {"good": 3, ...}. The three rows with one identical approved URL now share one transfer
    # (PC_FAST_REUSE_MB); every other count, and every row's own result, is unchanged.
    assert b.downloads == {"good": 1, "missing": 1, "transient": 2, "denied": 1}
    results = b.backend.results()
    assert [r["row_index"] for r in results] == list(range(6))
    assert [r["classification"] for r in results] == ["PER", "FIX", "FIX", None, "FIX", None]  # = V2 run.
    state = json.loads((b.sdk.volume.root / job["job_id"] / "background/state.json").read_bytes())
    assert state["recovery_plan"]["policy"] == "full"
    assert state["recovery_ledger"]["rows"]["4"]["outcome"] == "resolved"


def test_v2_background_state_is_unchanged(background, monkeypatch):  # noqa: F811
    b = background
    monkeypatch.delenv("PC_ENGINE", raising=False)
    monkeypatch.setenv("PC_RECOVERY_POLICY", "adaptive")  # Ignored without the fast engine.
    job = b.backend.prepare_rows(b.rows)
    submitted = b.backend.submit()
    b.execute(b.sdk.calls[submitted["modal_call_id"]])
    state = json.loads((b.sdk.volume.root / job["job_id"] / "background/state.json").read_bytes())
    assert not {"recovery_plan", "recovery_ledger", "recovery_causes"} & set(state)
