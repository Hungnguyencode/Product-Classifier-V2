"""RC.28 step 3: per-step setup telemetry, Submit -> Hoàn tất timing, opt-in CPU thread alignment, invariants.

Telemetry is observation only: these tests pin that it never changes arguments, results, order or checks, that it
never fails a call, and that the classification code (job bundle) and Policy C are byte-for-byte unchanged."""

import json
import sys
import time
import types

import pytest

from product_classifier import deploy_config, deploy_profiles
from product_classifier.fast_v2 import setup as fast_setup
from product_classifier.fast_v2 import telemetry
from product_classifier.policy_v2 import POLICY_VERSION, PROMPT_SHA256
from product_classifier.production import worker_bundle_sha256
from product_classifier.ui_backend import job_timing
from tests.parity.test_modal_background import background  # noqa: F401  (fixture)

BUNDLE = "0b9e1d333c66292d26e602b97d6c43b4a977427e19d8fc85397c13b8c989101a"  # RC.27 v21 and RC.28.
POLICY_C = "5c304bc3f1b97572aff76aaf31d5ee4799cee6e08570a7470d0ed9e2582af0d8"
RELEASE_CONFIG = "2ea8e4474ebfed8676bd963065193cfe381e5c340ff5faf0414c6398e42e50ba"  # l4-v20


def test_classification_code_policy_and_release_configuration_are_unchanged():
    # The job bundle hashes every module that decides PER/FIX (policy, prompt, classifier, engines, media).
    assert worker_bundle_sha256() == BUNDLE
    assert (POLICY_VERSION, PROMPT_SHA256) == ("v2-rc27-qa-refined-3", POLICY_C)
    env = deploy_profiles.PROFILES[deploy_profiles.RELEASE_PROFILE]
    assert deploy_profiles.RELEASE_PROFILE == "l4-v20" and deploy_config.expected_sha256(env) == RELEASE_CONFIG
    assert "PC_FAST_CPU_THREADS" not in env  # The thread alignment stays opt-in.


def test_steps_marks_and_records_reset_per_call():
    telemetry.begin_call()
    with telemetry.step("a"):
        time.sleep(0.01)
    with telemetry.step("a"):
        pass
    telemetry.mark("seen")
    telemetry.mark("seen")
    telemetry.record(count=3)
    steps = telemetry.snapshot()
    assert steps["a"] >= 0.01 and steps["a_at"] <= steps["seen_at"] and steps["count"] == 3
    telemetry.begin_call()
    assert telemetry.snapshot() == {}


class Base:
    @classmethod
    def from_pretrained(cls, *args, **kwargs):
        return cls, args, kwargs


class Child(Base):
    pass


def test_timed_attribute_passes_through_and_restores_exactly():
    telemetry.begin_call()
    module = types.ModuleType("fake_ocr")
    module.Engine = Base
    with telemetry.timed_attribute(Child, "from_pretrained", "load_child"), \
            telemetry.timed_attribute(module, "Engine", "load_engine"):
        assert Child.from_pretrained(1, x=2) == (Child, (1,), {"x": 2})
        assert Base.from_pretrained(3) == (Base, (3,), {})  # The parent class is untouched.
        assert isinstance(module.Engine(), Base)
    assert "from_pretrained" not in vars(Child) and module.Engine is Base
    assert Child.from_pretrained() == (Child, (), {})
    steps = telemetry.snapshot()
    assert "load_child" in steps and "load_engine" in steps
    with telemetry.timed_attribute(int, "from_bytes", "immutable"):  # Built-in type: no timing, no error.
        assert int.from_bytes(b"\x01", "big") == 1
    with pytest.raises(ValueError):  # An exception inside still restores.
        with telemetry.timed_attribute(Child, "from_pretrained", "load_child"):
            raise ValueError
    assert "from_pretrained" not in vars(Child)


def test_launcher_probe_counts_builds_only_where_triton_has_the_hook(monkeypatch):
    calls = []
    driver = types.ModuleType("triton.backends.nvidia.driver")
    driver.compile_module_from_src = lambda src, name: calls.append(name) or f"module:{name}"
    for name in ("triton", "triton.backends", "triton.backends.nvidia"):
        monkeypatch.setitem(sys.modules, name, types.ModuleType(name))
    monkeypatch.setitem(sys.modules, "triton.backends.nvidia.driver", driver)
    original = driver.compile_module_from_src
    probe = telemetry.LauncherProbe().install()
    assert driver.compile_module_from_src("src", "cuda_utils") == "module:cuda_utils" and calls == ["cuda_utils"]
    report = probe.report()
    assert report["launcher_status"] == "installed" and report["launcher_builds"] == 1
    probe.remove()
    assert driver.compile_module_from_src is original
    monkeypatch.delitem(sys.modules, "triton.backends.nvidia.driver")
    assert telemetry.LauncherProbe().install().report()["launcher_status"] == "unavailable"


def test_cpu_profile_reports_usable_cpus():
    profile = telemetry.cpu_profile()
    assert profile["os_cpu_count"] >= 1 and profile["effective_cpus"] >= 1


def test_cpu_thread_alignment_is_opt_in(monkeypatch):
    set_threads = []
    fake_torch = types.SimpleNamespace(set_num_threads=set_threads.append)
    fake_cv2 = types.SimpleNamespace(setNumThreads=set_threads.append)
    monkeypatch.setitem(sys.modules, "torch", fake_torch)
    monkeypatch.setitem(sys.modules, "cv2", fake_cv2)
    monkeypatch.setattr(telemetry, "cpu_profile", lambda *a: {"effective_cpus": 2.5})
    assert fast_setup.align_cpu_threads({"PC_ENGINE": "fast"}) is None and set_threads == []
    assert fast_setup.align_cpu_threads({"PC_FAST_CPU_THREADS": "auto"}) is None  # Only with the fast engine.
    assert fast_setup.align_cpu_threads({"PC_ENGINE": "fast", "PC_FAST_CPU_THREADS": "auto"}) == 3
    assert set_threads == [3, 3]
    assert deploy_config.image_environment({"PC_ENGINE": "fast", "PC_FAST_CPU_THREADS": "8"}) == {"PC_ENGINE": "fast"}


def test_a_background_call_reports_every_step_and_the_desktop_times_submit_to_completed(background, capsys):
    b = background
    job = b.backend.prepare_rows(b.rows)
    b.backend.submit()
    queued = b.backend.status()
    assert type(queued["submit_requested_at"]) is float and "results_ready_at" not in queued
    call = next(iter(b.sdk.calls.values()))
    assert b.execute(call) == {"status": "OUTPUT_READY"}
    lines = [line for line in capsys.readouterr().out.splitlines() if line.startswith("PC_SETUP_STEPS ")]
    [steps] = [json.loads(line.split(" ", 1)[1]) for line in lines]
    for key in ("volume_jobs_reload", "attempt_validated_at", "input_read_validate", "models_volume_reload",
                "approval_scope_check", "customer_rows_started_at", "call_seconds", "effective_cpus",
                "launcher_status"):
        assert key in steps, key
    assert steps["approval_scope_check_at"] <= steps["customer_rows_started_at"]  # Scope passed before any row.
    assert b.backend.poll()["state"] == "OUTPUT_READY"
    fetched = b.backend.fetch_results()
    assert fetched["results_ready_at"] >= fetched["submit_requested_at"]
    again = b.backend.fetch_results()
    assert again["results_ready_at"] == fetched["results_ready_at"]  # Set once, by the fetch that verified it.
    timing = job_timing(b.backend.status())
    assert timing["submit_to_completed_seconds"] is not None and timing["submit_seconds"] is not None
    # Outputs unchanged by the telemetry: same labels as the pre-RC.28 parity fixture.
    final = b.backend.results()
    assert [record["row_index"] for record in final] == list(range(6))
    assert final[4]["classification"] == "FIX"


def test_a_failing_call_still_reports_its_steps(background, capsys):
    b = background
    b.backend.prepare_rows(b.rows)
    b.backend.submit()
    call = next(iter(b.sdk.calls.values()))
    original = b.sdk.volume.reload
    b.sdk.volume.reload = lambda: (_ for _ in ()).throw(OSError("volume"))
    try:
        with pytest.raises(OSError):
            b.execute(call)
    finally:
        b.sdk.volume.reload = original
    assert any(line.startswith("PC_SETUP_STEPS ") for line in capsys.readouterr().out.splitlines())


def test_job_timing_never_estimates():
    assert job_timing({}) is None
    snap = {"attempt": 1, "submit_requested_at": 100.0, "modal_spawn_started_at": 109.7,
            "results_ready_at": 180.0, "result": {"worker_started_at": 118.0, "worker_wall_seconds": 55.0,
                                                  "elapsed_seconds": 47.8, "setup_seconds": 25.8}}
    assert job_timing(snap) == {"submit_to_completed_seconds": 80.0, "submit_seconds": 9.7,
                                "queue_and_container_seconds": 8.3, "setup_seconds": 25.8,
                                "inference_seconds": 22.0, "worker_seconds": 55.0, "sync_seconds": 7.0}
    resumed = dict(snap, attempt=2, resume_from={"attempt": 1})  # Cumulative worker values: not this attempt's.
    assert job_timing(resumed)["setup_seconds"] is None and job_timing(resumed)["sync_seconds"] is None
    assert job_timing(dict(snap, results_ready_at=None))["submit_to_completed_seconds"] is None
