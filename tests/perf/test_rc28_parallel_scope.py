"""RC.28 research: the first remote scope check overlaps the model load (PC_FAST_PARALLEL_SCOPE=1).

Deployment v21 logs showed 5-9 s between PC_FAST_CONFIG and the start of model setup: the first ``should_stop`` waits
for ``check_connection_scope`` (a single-use CPU container on the full image) before anything loads. The option
starts the load at the same time; the engine, and with it every customer media request, still waits for the verdict.
"""
from __future__ import annotations

import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from product_classifier import deploy_config, modal_background
from product_classifier.modal_app_entry import container_timing, process_started_at
from tests.parity.test_modal_background import background  # noqa: F401

ROOT = Path(__file__).resolve().parents[2]


def _run(check, load, monkeypatch=None):
    run = modal_background.Run.__new__(modal_background.Run)
    if monkeypatch is not None:  # The preload thread loads only; the main thread applies (apply_loaded).
        monkeypatch.setattr(modal_background.Run, "preload_parts", lambda self, config: {"loaded": load(config)})
        monkeypatch.setattr(modal_background.Run, "apply_loaded",
                            lambda self, parts, config: setattr(self, "runtime", parts["loaded"]))
        monkeypatch.setattr(modal_background.Run, "load_runtime_unguarded", lambda self, config: self.runtime)
    run.stop_reason = run.runtime = run.early_scope = run.preload = None
    run.last_check = run.last_control = 0
    run.state = {"started": time.time(), "spent": 0, "max_seconds": 3600, "executions": 0}
    run.job = {"modal_authorization_expires_at": time.time() + 3600, "modal_auto_resume": True, "max_seconds": 3600,
               "input_sha256": "x"}
    run.key = "k/a1"
    run.ledger = SimpleNamespace(get=lambda key: None)
    run.check_scope = check
    run.load_runtime_unguarded = load
    return run


def test_off_by_default_the_check_stays_before_the_load(monkeypatch):
    monkeypatch.delenv("PC_FAST_PARALLEL_SCOPE", raising=False)
    order = []
    run = _run(lambda: order.append("scope") or True, lambda config: order.append("load") or "RUNTIME")
    run.start_early("cfg")
    assert run.early_scope is None and run.preload is None and order == []
    assert run.should_stop() is False and order == ["scope"]


def test_the_load_starts_before_the_verdict_and_is_used_once(monkeypatch):
    monkeypatch.setenv("PC_FAST_PARALLEL_SCOPE", "1")
    release, loading, loads = threading.Event(), threading.Event(), []

    def slow_scope():
        assert loading.wait(5)  # The load is already running while the remote check is pending.
        release.wait(5)
        return True

    def load(config):
        loads.append(config)
        loading.set()
        return "RUNTIME"

    run = _run(slow_scope, load, monkeypatch)
    run.start_early("cfg")
    threading.Timer(0.05, release.set).start()
    assert run.should_stop() is False  # Joins the pending verdict instead of a second remote call.
    assert run.last_check and run.early_scope is None
    assert modal_background.Run.load_models(run, "cfg") == "RUNTIME" and loads == ["cfg"]


@pytest.mark.parametrize("verdict, reason", [(False, "AUTHORIZATION_ENDED"), (RuntimeError(), "SCOPE_UNAVAILABLE")])
def test_a_failed_verdict_stops_before_the_engine_exactly_as_before(monkeypatch, verdict, reason):
    monkeypatch.setenv("PC_FAST_PARALLEL_SCOPE", "1")
    monkeypatch.setattr(modal_background.time, "sleep", lambda seconds: None)

    def check():
        if isinstance(verdict, Exception):
            raise verdict
        return verdict

    run = _run(check, lambda config: "RUNTIME", monkeypatch)
    run.start_early("cfg")
    assert run.should_stop() is True and run.stop_reason == reason
    with pytest.raises(RuntimeError, match="paused before model setup"):
        modal_background.Run.load_models(run, "cfg")


def test_parallel_scope_end_to_end_ended_approval_downloads_nothing(background, monkeypatch):  # noqa: F811
    monkeypatch.setenv("PC_ENGINE", "fast")
    monkeypatch.setenv("PC_FAST_PARALLEL_SCOPE", "1")
    b = background
    b.backend.prepare_rows(b.rows)
    job = b.backend.submit()
    b.execute(b.sdk.calls[job["modal_call_id"]], check=lambda: False)
    b.backend.poll()
    partial = b.backend.fetch_results()
    assert partial["state"] == "PARTIAL" and partial["result"]["processed"] == 0
    assert partial["result"]["stop_reason"] == "AUTHORIZATION_ENDED"
    assert not b.downloads  # No customer media before the verdict. (The models may have loaded meanwhile.)


def test_parallel_scope_end_to_end_completes_with_the_same_results(background, monkeypatch):  # noqa: F811
    monkeypatch.setenv("PC_ENGINE", "fast")
    b = background
    b.backend.prepare_rows(b.rows)
    monkeypatch.setenv("PC_FAST_PARALLEL_SCOPE", "1")
    job = b.backend.submit()
    b.execute(b.sdk.calls[job["modal_call_id"]])
    b.backend.poll()
    assert b.backend.fetch_results()["state"] == "COMPLETED" and len(b.backend.results()) == len(b.rows)


def test_pause_before_setup_keeps_the_uninitialized_runtime_and_resumes(background, monkeypatch):  # noqa: F811
    monkeypatch.setenv("PC_ENGINE", "fast")
    monkeypatch.setenv("PC_FAST_PARALLEL_SCOPE", "1")
    b = background
    b.backend.prepare_rows(b.rows)
    job = b.backend.submit()
    with b.backend._writer():
        b.backend.pause()
    b.execute(b.sdk.calls[job["modal_call_id"]])
    b.backend.poll()
    paused = b.backend.fetch_results()
    # The models preloaded during the scope check are discarded: the checkpoint identity is unchanged.
    assert paused["result"]["runtime"] == {"initialized": False} and paused["result"]["processed"] == 0
    assert paused["result"]["stop_reason"] == "SAFE_PAUSE" and not b.downloads
    second = b.backend.resume()
    b.execute(b.sdk.calls[second["modal_call_id"]])
    b.backend.poll()
    assert b.backend.fetch_results()["state"] == "COMPLETED" and len(b.backend.results()) == len(b.rows)
    assert len(b.sdk.engine.model_configs) == 2  # The known cost: one discarded load on the paused attempt.


def test_pause_resume_and_recovery_suites_pass_with_the_parallel_scope():
    env = dict(os.environ, PC_ENGINE="fast", PC_FAST_PARALLEL_SCOPE="1")
    # Two deselected tests count model loads when the job stops before setup (approval ended, paused): with the
    # option the load starts first by design (no customer data). The two end-to-end tests above cover both cases.
    deselect = []
    for name in ("test_authorization_ending_before_setup_preserves_empty_checkpoint",
                 "test_pause_during_poll_and_resume_before_first_model_setup"):
        deselect += ["--deselect", f"tests/parity/test_modal_background.py::{name}"]
    done = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
                           "tests/parity/test_modal_background.py", "tests/parity/test_large_media_recovery.py",
                           "tests/parity/test_renewed_scope_resume.py", *deselect],
                          cwd=ROOT, env=env, capture_output=True, text=True, timeout=280)
    assert done.returncode == 0, done.stdout[-1500:]


def test_the_option_is_a_validated_deploy_choice():
    assert deploy_config.CHOICES["PC_FAST_PARALLEL_SCOPE"] == ("0", "1")
    applied = deploy_config.image_environment({"PC_ENGINE": "fast", "PC_FAST_PARALLEL_SCOPE": "1"})
    assert applied["PC_FAST_PARALLEL_SCOPE"] == "1"
    assert "PC_FAST_PARALLEL_SCOPE" not in deploy_config.image_environment({"PC_FAST_PARALLEL_SCOPE": "1"})


def test_container_timing_reads_proc_and_carries_no_input(tmp_path):
    (tmp_path / "self").mkdir()
    (tmp_path / "stat").write_text("cpu  1 2 3\nbtime 1796925000\n")
    fields = ["S"] + ["0"] * 18 + ["700"] + ["0"] * 10  # Field 22 (index 19 after the name) = 700 ticks.
    (tmp_path / "self" / "stat").write_text("42 (python (worker)) " + " ".join(fields) + "\n")
    started = process_started_at(tmp_path)
    assert started == pytest.approx(1796925000 + 700 / os.sysconf("SC_CLK_TCK")) if hasattr(os, "sysconf") else True
    assert process_started_at(tmp_path / "missing") is None
    timing = container_timing(2, now=1796925010.5)
    assert set(timing) == {"call_index", "process_started_at", "imported_at", "call_started_at"}
    assert timing["call_index"] == 2 and timing["call_started_at"] == 1796925010.5
