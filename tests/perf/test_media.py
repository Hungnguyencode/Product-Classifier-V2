"""Media-path acceleration: bounded concurrency, adaptive per-host backpressure, no failure caching."""

import io
import time
from concurrent.futures import ThreadPoolExecutor
from threading import Lock

import pytest

from product_classifier.engine_v2 import EngineConfig
from product_classifier.fast_v2 import FastClassificationEngine, FastConfig
from product_classifier.fast_v2.media import HostGate, accelerate
from product_classifier.production_media import MediaResponseError
from product_classifier.production_recovery import RecoveryMedia

from .fakes import FakeQwen, art, fetch, row, runtime
from .test_fast_parity import run_job


def png():
    from PIL import Image

    buffer = io.BytesIO()
    Image.new("RGB", (8, 8), (10, 20, 30)).save(buffer, "PNG")
    return buffer.getvalue()


def test_host_gate_caps_concurrency_backs_off_on_pressure_and_recovers():
    gate = HostGate(limit=4, floor=1, restore_after=3)
    active, peak, lock = [0], [0], Lock()

    def work(url):
        with lock:
            active[0] += 1
            peak[0] = max(peak[0], active[0])
        time.sleep(0.02)
        with lock:
            active[0] -= 1
        return b"x", ""

    call = gate.gate(work)
    with ThreadPoolExecutor(12) as pool:
        list(pool.map(call, [f"https://a.example/{i}" for i in range(24)]))
    assert 1 < peak[0] <= 4
    failing = gate.gate(lambda url: (_ for _ in ()).throw(MediaResponseError("rate_limited", "x")))
    for _ in range(3):
        with pytest.raises(MediaResponseError):
            failing("https://a.example/z")
    assert gate.limits()["a.example"] == 1  # 4 -> 2 -> 1 -> floor
    assert gate.stats["throttles"] == 3
    for _ in range(6):
        call("https://a.example/ok")
    assert gate.limits()["a.example"] == 3  # Restored one step per three successes.
    other = gate.gate(lambda url: (b"y", ""))
    other("https://b.example/1")
    assert gate.limits()["b.example"] == 4  # Hosts are independent.


def test_non_pressure_failures_do_not_throttle_and_are_not_swallowed():
    gate = HostGate(limit=4)
    call = gate.gate(lambda url: (_ for _ in ()).throw(MediaResponseError("not_found", "x")))
    with pytest.raises(MediaResponseError) as caught:
        call("https://a.example/1")
    assert caught.value.reason == "not_found" and gate.stats["throttles"] == 0


def make_recovery(fetch_impl):
    recovery = RecoveryMedia({"a.example"})
    recovery.transport.fetch = fetch_impl
    return recovery, accelerate(recovery, host_limit=2, decode_slots=1)


def test_transient_failure_is_not_cached_and_keeps_recovery_eligibility():
    calls = []

    def flaky(url):
        calls.append(url)
        if len(calls) == 1:
            raise MediaResponseError("server_unavailable", "private detail")
        return png(), "image/png"

    recovery = RecoveryMedia({"a.example"})
    recovery.transport.fetch = flaky
    accel = accelerate(recovery, host_limit=2, decode_slots=1)
    first = recovery.load_row(0, {"designs": "https://a.example/x.png", "thumbnail": ""})
    assert not first["artworks"] and 0 in recovery.eligible  # Still a recoverable, failed row.
    second = recovery.load_row(1, {"designs": "https://a.example/x.png", "thumbnail": ""})
    assert len(second["artworks"]) == 1 and len(calls) == 2  # The failure was neither shared nor remembered.
    assert accel.stats()["dedup"]["hits"] == 0 and accel.gate.stats["throttles"] == 1


def test_identical_in_flight_urls_are_fetched_once():
    calls, lock = [], Lock()

    def slow(url):
        with lock:
            calls.append(url)
        time.sleep(0.15)
        return png(), "image/png"

    recovery, accel = make_recovery(slow)
    with ThreadPoolExecutor(6) as pool:
        loaded = list(pool.map(lambda i: recovery.load_row(i, {"designs": "https://a.example/same.png", "thumbnail": ""}),
                               range(6)))
    assert len(calls) == 1 and all(len(item["artworks"]) == 1 for item in loaded)


def test_concurrent_full_size_decodes_are_bounded_while_downloads_overlap():
    seen, lock = {"now": 0, "peak": 0}, Lock()
    real = RecoveryMedia({"a.example"}).media.bytes_to_images

    def slow_decode(data, ctype):
        with lock:
            seen["now"] += 1
            seen["peak"] = max(seen["peak"], seen["now"])
        time.sleep(0.05)
        with lock:
            seen["now"] -= 1
        return real(data, ctype)

    recovery = RecoveryMedia({"a.example"})
    payload = png()
    recovery.transport.fetch = lambda url: (payload, "image/png")
    recovery.media.bytes_to_images = slow_decode
    accelerate(recovery, host_limit=6, decode_slots=2)
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(lambda i: recovery.load_row(i, {"designs": f"https://a.example/{i}.png", "thumbnail": ""}),
                      range(8)))
    assert seen["peak"] <= 2


def test_slow_media_rows_do_not_starve_the_engine(tmp_path):
    slow_rows = set(range(0, 24))

    def load(index, _row):
        time.sleep(0.25 if index in slow_rows else 0.0)  # Simulated network waiting / back-off.
        return fetch(art(index.to_bytes(4, "big")))

    rows = [row(f"r{i}") for i in range(30)]

    def timed(media_workers):
        folder = tmp_path / f"m{media_workers}"
        folder.mkdir()
        engine = FastClassificationEngine(folder, load_row=load, config=EngineConfig(cpu_workers=4),
                                          runtime_factory=lambda _c: runtime(FakeQwen(batched=True)),
                                          fast=FastConfig(batch_size=4, media_workers=media_workers))
        started = time.perf_counter()
        job = run_job(engine, rows)
        return time.perf_counter() - started, engine.results(job)

    narrow, a = timed(4)
    wide, b = timed(16)
    assert a == b and [r["row_index"] for r in b] == list(range(30)) and all(r["status"] == "completed" for r in b)
    assert wide < narrow * 0.7  # 24 slow rows: ~1.5 s with 4 loaders vs ~0.4 s with 16.
