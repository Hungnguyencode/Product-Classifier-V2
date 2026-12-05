"""Regressions for the production-only gaps found in the v14 Desktop runs (PERFORMANCE_OPTIMIZATION.md section 14).

1. A background job runs in 120 s windows. At each deadline the frozen engine waits for in-flight media and then
   discards it, so a row whose media takes longer than a window is fetched again every window and never finishes
   until the Recovery budget runs out. The fast engine now carries that media into the next window.
2. Oversized Recovery streams were downloaded strictly one at a time (one lock around download + decode).
   With the fast engine's opt-in slot, downloads overlap and decodes still never overlap.
"""

import threading
import time
from collections import Counter

import pytest

from product_classifier.engine_v2 import EngineConfig
from product_classifier.fast_v2 import FastClassificationEngine, FastConfig
from product_classifier.fast_v2.media import accelerate
from product_classifier.production_recovery import RecoveryMedia

from .fakes import FakeQwen, media, row, runtime


def windows(engine, rows, *, seconds=1, limit=12):
    """Drive the engine like ``modal_background.Run.process``: one bounded window after another."""
    job, progress = None, []
    for _ in range(limit):
        job = engine.resume(job, max_seconds=seconds) if job else engine.start(rows, max_seconds=seconds)
        while engine.status(job)["state"] in ("STARTING", "RUNNING"):
            time.sleep(0.01)
        progress.append(engine.status(job)["processed"])
        if engine.status(job)["state"] == "COMPLETED":
            break
    return job, progress


def slow_engine(tmp_path, *, carry, delay=1.4):
    loads = Counter()

    def load(index, item):
        loads[index] += 1
        time.sleep(delay)  # Longer than the whole 1 s window, like a Recovery retry chain vs a 120 s window.
        return media(index, item)

    (tmp_path / "jobs").mkdir(parents=True)
    engine = FastClassificationEngine(tmp_path / "jobs", load_row=load, config=EngineConfig(media_revision="sha"),
                                      runtime_factory=lambda _: runtime(FakeQwen(batched=True)),
                                      fast=FastConfig(media_workers=4, carry_media=carry))
    return engine, loads


def test_media_slower_than_a_window_never_completes_without_carry(tmp_path):
    engine, loads = slow_engine(tmp_path, carry=False)
    _, progress = windows(engine, [row(f"fix {i}") for i in range(4)], limit=3)
    assert progress == [0, 0, 0]  # The production pathology: work done, thrown away, repeated.
    assert all(count == 3 for count in loads.values())


def test_carried_media_completes_in_the_next_window_and_is_fetched_once(tmp_path):
    engine, loads = slow_engine(tmp_path, carry=True)
    rows = [row(f"fix {i}") for i in range(4)]
    job, progress = windows(engine, rows)
    assert engine.status(job)["state"] == "COMPLETED" and progress[0] == 0 and progress[1] == 4
    assert loads == Counter({index: 1 for index in range(4)})
    assert [item["row_index"] for item in engine.results(job)] == [0, 1, 2, 3]


def test_carry_keeps_results_identical_to_an_unwindowed_run(tmp_path):
    rows = [row(f"{'per' if i % 3 == 0 else 'fix'} {i}") for i in range(10)]
    reference, _ = slow_engine(tmp_path / "a", carry=True, delay=0.0)
    expected = reference.results(windows(reference, rows)[0])
    windowed, _ = slow_engine(tmp_path / "b", carry=True, delay=0.6)
    job, _ = windows(windowed, rows)
    assert windowed.results(job) == expected


def test_carry_is_dropped_for_another_job_and_can_be_disabled():
    assert FastConfig.from_env({"PC_FAST_CARRY": "0"}).carry_media is False
    assert FastConfig.from_env({}).carry_media is True
    with pytest.raises(ValueError):
        FastConfig(carry_media="yes")


class _Response:
    def __init__(self, enter, leave):
        self.enter, self.leave, self.sent = enter, leave, False

    def getheader(self, name, default=""):
        return {"Content-Type": "image/png"}.get(name, default)

    def read1(self, size):
        if self.sent:
            self.leave()
            return b""
        self.enter()
        time.sleep(0.15)
        self.sent = True
        return b"x" * 10


def _streaming(monkeypatch, recovery, accelerated):
    state = {"downloading": 0, "peak_download": 0, "decoding": 0, "peak_decode": 0}
    lock = threading.Lock()

    def bump(key, delta):
        with lock:
            state[key] += delta
            peak = "peak_download" if key == "downloading" else "peak_decode"
            state[peak] = max(state[peak], state[key])

    class Opened:
        def __enter__(self):
            return _Response(lambda: bump("downloading", 1), lambda: bump("downloading", -1))

        def __exit__(self, *exc):
            return False

    monkeypatch.setattr(recovery.transport, "open_response", lambda url: Opened())

    def decode(path, mime):
        bump("decoding", 1)
        time.sleep(0.1)
        bump("decoding", -1)
        return [("image", 1)], False, 1

    monkeypatch.setattr(recovery, "_decode_file", decode)
    if accelerated:
        accelerate(recovery, host_limit=4, mode="fixed", dedup_bytes=0, large_downloads=3)
    recovery._deadline = recovery._clock() + 60
    threads = [threading.Thread(target=recovery._stream_decode, args=(f"https://h{i % 2}.example/x",))
               for i in range(6)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    return state


def test_frozen_large_stream_path_is_fully_serial(monkeypatch):
    state = _streaming(monkeypatch, RecoveryMedia(("h0.example", "h1.example")), accelerated=False)
    assert state["peak_download"] == 1 and state["peak_decode"] == 1


def test_fast_large_streams_download_concurrently_but_decode_one_at_a_time(monkeypatch):
    recovery = RecoveryMedia(("h0.example", "h1.example"))
    state = _streaming(monkeypatch, recovery, accelerated=True)
    assert 2 <= state["peak_download"] <= 3 and state["peak_decode"] == 1
    assert recovery.large_download_slot is not None


def test_large_slot_is_bounded_by_the_host_gate(monkeypatch):
    recovery = RecoveryMedia(("h0.example",))
    accel = accelerate(recovery, host_limit=1, mode="fixed", dedup_bytes=0, large_downloads=4)
    active, peak, lock = [0], [0], threading.Lock()

    def hold():
        with recovery.large_download_slot("https://h0.example/a"):
            with lock:
                active[0] += 1
                peak[0] = max(peak[0], active[0])
            time.sleep(0.05)
            with lock:
                active[0] -= 1

    threads = [threading.Thread(target=hold) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert peak[0] == 1 and accel.stats()["large_streams"] == 4


def test_background_wires_the_triton_cache_before_the_first_batch_and_never_fails_the_job(tmp_path, monkeypatch, capsys):
    """Run.load_models (real fast path): TRITON_CACHE_DIR is private and set before model load; restore runs after
    the weights' hash checks; a cache that cannot be used is reported, not raised."""
    import os
    from types import SimpleNamespace

    from product_classifier import modal_background
    from product_classifier.fast_v2 import setup, triton_cache

    for name, value in {"PC_ENGINE": "fast", "PC_FAST_KERNELS": "fla", "PC_FAST_TRITON_CACHE": "1"}.items():
        monkeypatch.setenv(name, value)
    monkeypatch.delenv("TRITON_CACHE_DIR", raising=False)
    seen = {}

    def fake_fast_load(work, job, config, *, helper_cache, timings, precision):
        seen["cache_dir_at_load"] = os.environ.get("TRITON_CACHE_DIR")
        return {"torch": "fake", "packages": {}}, "RUNTIME"

    monkeypatch.setattr(setup, "fast_load", fake_fast_load)
    monkeypatch.setattr(triton_cache, "environment_key", lambda: (_ for _ in ()).throw(ImportError("no torch")))
    stub = SimpleNamespace(should_stop=lambda: False, runtime=None, job={}, state={}, work=tmp_path / "work",
                           cache=tmp_path / "volume", triton=None)
    assert modal_background.Run.load_models(stub, config=None) == "RUNTIME"
    assert seen["cache_dir_at_load"] == str(tmp_path / "work" / "triton")
    log = capsys.readouterr().out
    assert "PC_FAST_TRITON_CACHE restore" in log and '"status": "rejected"' in log and "ImportError" in log
    assert stub.triton.publish() == {"status": "disabled"}  # Unknown environment: never written either.
    monkeypatch.delenv("PC_FAST_TRITON_CACHE")
    stub2 = SimpleNamespace(should_stop=lambda: False, runtime=None, job={}, state={}, work=tmp_path / "w2",
                            cache=tmp_path / "volume", triton=None)
    monkeypatch.delenv("TRITON_CACHE_DIR", raising=False)
    modal_background.Run.load_models(stub2, config=None)
    assert stub2.triton is None and "TRITON_CACHE_DIR" not in os.environ  # Off: no change at all.
