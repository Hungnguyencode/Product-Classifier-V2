"""RC.28: a GPU fault is never published as a successful job (fast_v2/fault.py).

Staging deployment 4, third warm call: every Qwen call failed (QWEN_ERROR, also the one-row retries) and the job
still ended COMPLETED with 21/21 failed rows. Now a CUDA error, or an out-of-memory error for one image at the smallest
retry size, marks the container faulty; no later row is written; the call fails so Modal's bounded retry resumes from
the last checkpoint on a fresh container (the faulty one is retired); the same call id is reused, so no second job.
The job bundle (engine, batcher, classifier) is unchanged: RC.27 jobs and the deployed RC.27 worker stay compatible.
"""
from __future__ import annotations

import json
import time

import pytest

from product_classifier import modal_background
from product_classifier.fast_v2 import fault, warm
from product_classifier.fast_v2.fault import DeviceFault, FaultGate
from tests.parity.test_modal_background import background  # noqa: F401  (pytest fixture)

CUDA = "CUDA error: an illegal memory access was encountered"


class OutOfMemoryError(RuntimeError):
    """Same name as torch.cuda.OutOfMemoryError."""


@pytest.fixture(autouse=True)
def clean_fault(monkeypatch):
    fault.DEVICE_FAULT.clear()
    fault.FAULT.clear()
    retired = []
    monkeypatch.setattr(warm, "retire", lambda: retired.append(1) or True)
    yield retired
    fault.DEVICE_FAULT.clear()
    fault.FAULT.clear()


def _leave(gate, stage, exc, **fields):
    with pytest.raises(type(exc)):
        with gate.span(stage, **fields):
            raise exc


def test_the_first_out_of_memory_is_the_normal_512_px_retry_not_a_fault():
    gate = FaultGate()
    _leave(gate, "qwen_generate", OutOfMemoryError("CUDA out of memory"), image_limit=768)
    assert not fault.DEVICE_FAULT.is_set()
    with gate.span("checkpoint", row_index=0):
        pass  # Rows are still written.
    _leave(gate, "qwen_generate", OutOfMemoryError("CUDA out of memory"), image_limit=512)
    assert fault.DEVICE_FAULT.is_set() and fault.FAULT == {"stage": "qwen_generate", "error": "OutOfMemoryError"}
    with pytest.raises(DeviceFault), gate.span("checkpoint", row_index=1):
        pytest.fail("A row after the fault must never be written")


@pytest.mark.parametrize("stage", ["qwen_generate", "clip", "worker_row"])
def test_a_cuda_error_anywhere_is_a_fault(stage):
    _leave(FaultGate(), stage, RuntimeError(CUDA))
    assert fault.DEVICE_FAULT.is_set() and fault.FAULT["stage"] == stage


def test_an_ordinary_row_error_is_not_a_fault():
    gate = FaultGate()
    _leave(gate, "qwen_generate", ValueError("bad sample"), image_limit=768)
    _leave(gate, "rapidocr", RuntimeError("decode failed"))
    assert not fault.DEVICE_FAULT.is_set()
    with gate.span("checkpoint", row_index=0):
        pass


def test_the_job_bundle_is_unchanged_by_the_fault_handling():
    from product_classifier.production import LEGACY_WORKER_BUNDLE_SHA256, WORKER_MODULES, worker_bundle_sha256

    assert "fast_v2/fault" not in WORKER_MODULES and "fast_v2/warm" not in WORKER_MODULES
    rc27 = "997bf661a107c00877ee01dfd4557b63ef79ba1b875baa2a29c51e06939d1109"
    assert LEGACY_WORKER_BUNDLE_SHA256[rc27] == worker_bundle_sha256()


def _faulty_runtime(b, monkeypatch, fails, *, delay=0.0):
    """The fixture runtime; its Qwen raises a CUDA error when ``fails(load, call)`` (both counted from 1), after
    ``delay`` seconds (lets rows computed before the fault be written first; otherwise the engine stops at the first
    faulty result and discards the rows still in flight, which the retry then recomputes)."""
    loads, calls = [], []
    real = b.sdk.engine.runtime

    def runtime(config):
        loaded = real(config)
        loads.append(1)
        calls.append(0)
        for worker in loaded.workers:
            generate = worker.generate

            def faulty(*args, _generate=generate, _load=len(loads), **kwargs):
                calls[_load - 1] += 1
                if fails(_load, calls[_load - 1]):
                    time.sleep(delay)
                    raise RuntimeError(CUDA)
                return _generate(*args, **kwargs)

            worker.generate = faulty
        return loaded

    monkeypatch.setattr(modal_background, "load_runtime", runtime)
    monkeypatch.setenv("PC_ENGINE", "fast")
    for name in ("PC_FAST_WARM_REUSE", "PC_FAST_EARLY_FEATURES", "PC_FAST_PARALLEL_SCOPE"):
        monkeypatch.delenv(name, raising=False)
    return calls


def test_a_gpu_fault_fails_the_call_and_the_bounded_retry_completes_on_a_fresh_container(
        background, monkeypatch, clean_fault):  # noqa: F811
    b = background
    healthy = []
    calls = _faulty_runtime(b, monkeypatch, lambda load, call: not healthy and call >= 2, delay=0.5)
    job = b.backend.prepare_rows(b.rows)
    submitted = b.backend.submit()
    call = b.sdk.calls[submitted["modal_call_id"]]
    with pytest.raises(RuntimeError, match="verified checkpoint"):
        b.execute(call)  # Modal retries this input (retries=3); nothing was published.
    assert clean_fault == [1] and fault.DEVICE_FAULT.is_set()  # The faulty container is retired.
    folder = b.sdk.volume.root / job["job_id"]
    assert not (folder / "a1/receipt.json").exists() and b.backend.poll()["state"] != "OUTPUT_READY"
    kept = json.loads((folder / "background/state.json").read_bytes())["normal"]
    assert kept["outcome"] == "PARTIAL" and kept["processed"] > 0  # Rows written before the fault are checkpointed.
    with pytest.raises(RuntimeError, match="GPU fault earlier"):
        b.execute(call)  # Defence in depth: the same container never serves another call.

    fault.DEVICE_FAULT.clear()  # Modal's retry runs on a fresh container (new process).
    healthy.append(True)
    assert b.execute(call) == {"status": "OUTPUT_READY"}
    assert b.backend.poll()["state"] == "OUTPUT_READY"
    result = b.backend.fetch_results()
    assert result["state"] == "COMPLETED" and len(b.sdk.calls) == 1  # Same call id: no duplicate job.
    rows = b.backend.results()
    assert [r["row_index"] for r in rows] == list(range(6))
    assert not any(code.startswith("QWEN") for r in rows for code in r["errors"])  # No row from the faulty GPU.
    state = json.loads((folder / "background/state.json").read_bytes())
    assert state["executions"] == 2 and len(calls) == 2


def test_a_gpu_fault_with_no_verified_row_never_publishes_and_stays_bounded(background, monkeypatch):  # noqa: F811
    b = background
    b.rows = [dict(row) for row in b.rows[:3]]  # Rows that all reach Qwen: nothing is written before the fault.
    _faulty_runtime(b, monkeypatch, lambda load, call: True)
    job = b.backend.prepare_rows(b.rows)
    call = b.sdk.calls[b.backend.submit()["modal_call_id"]]
    for _ in range(4):  # Modal: 1 call + 3 retries, each on a fresh container.
        fault.FAULT.clear()
        fault.DEVICE_FAULT.clear()
        with pytest.raises(RuntimeError, match="verified checkpoint"):
            b.execute(call)
    folder = b.sdk.volume.root / job["job_id"]
    assert not (folder / "a1/receipt.json").exists() and not (folder / "a1/result.zip").exists()
    assert json.loads((folder / "background/state.json").read_bytes())["executions"] == 4
    assert len(b.sdk.calls) == 1 and b.sdk.ledger[f"run:{job['job_id']}/a1"]["state"] == "RUNNING"


def test_a_warm_container_with_a_fault_is_never_reused(monkeypatch):
    monkeypatch.setattr(warm, "STATE", {"key": "k", "runtime": object(), "baseline": {}, "allocated": 0})
    fault.DEVICE_FAULT.set()
    retired = []
    with pytest.raises(warm.WarmStateError, match="GPU fault"):
        warm.begin_call("k", retire_container=lambda: retired.append(1))
    assert retired == [1] and warm.STATE == {}


def test_a_fault_on_the_last_allowed_execution_publishes_only_verified_rows_as_partial(
        background, monkeypatch):  # noqa: F811
    """After MAX_EXECUTIONS the existing stop rule applies: the rows checkpointed before each fault are published as an
    interrupted (partial) result, never as COMPLETED, and no row carries the GPU's failure."""
    from product_classifier.modal_background import MAX_EXECUTIONS

    b = background
    _faulty_runtime(b, monkeypatch, lambda load, call: load > 1 or call >= 2, delay=0.5)  # Verified rows, then faults.
    job = b.backend.prepare_rows(b.rows)
    call = b.sdk.calls[b.backend.submit()["modal_call_id"]]
    outcome = None
    for _ in range(MAX_EXECUTIONS):
        fault.FAULT.clear()
        fault.DEVICE_FAULT.clear()
        try:
            outcome = b.execute(call)
        except RuntimeError:
            continue
            continue
    assert outcome == {"status": "OUTPUT_READY"} and b.backend.poll()["state"] == "OUTPUT_READY"
    result = b.backend.fetch_results()
    assert result["state"] != "COMPLETED" and len(b.sdk.calls) == 1
    rows = b.backend.results()
    assert 0 < len(rows) < 6
    assert not any(code.startswith("QWEN") for r in rows for code in r["errors"])
