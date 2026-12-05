"""The fast engine must be a drop-in: same results, schema, fingerprint and recovery behaviour as V2."""

import json
import sqlite3
import time
from dataclasses import replace

import pytest

from product_classifier import production
from product_classifier.classifier_v2 import ClassifierV2
from product_classifier.engine_v2 import ClassificationEngine, EngineConfig
from product_classifier.fast_v2 import FastClassificationEngine, FastConfig, make_engine
from product_classifier.fast_v2.classifier import FastClassifierV2
from product_classifier.io import prepare_export_rows
from product_classifier.production_recovery import needs_media_recovery

from .fakes import FakeQwen, art, fetch, helpers, media, row, runtime

SCENARIOS = {
    "fix": lambda: fetch(art(b"1")),
    "per": lambda: fetch(art(b"2")),
    "invalid": lambda: fetch(art(b"3")),
    "error": lambda: fetch(art(b"4")),
    "oom": lambda: fetch(art(b"5")),
    "second_artwork_per": lambda: fetch(art(b"6"), art(b"7")),
    "media_error_with_art": lambda: fetch(art(b"8"), errors=["Design URL failed"]),
    "media_error_only": lambda: fetch(errors=["Design URL failed"]),
    "thumbnail": lambda: fetch(art(b"9", "thumbnail")),
}
TITLES = {"per": "per photo", "invalid": "bad one", "error": "boom", "oom": "oom case", "second_artwork_per": "fix then",
          "fix": "fix", "media_error_with_art": "fix", "media_error_only": "fix", "thumbnail": "fix"}


@pytest.mark.parametrize("name", SCENARIOS)
@pytest.mark.parametrize("helper_kwargs", [{}, {"ocr": "[OCR_ERROR] x"}, {"faces": -1}, {"clip": "error: x"}])
def test_classifier_matches_frozen_v2_for_every_outcome(name, helper_kwargs):
    original = ClassifierV2(helpers(**helper_kwargs))
    fast = FastClassifierV2(helpers(**helper_kwargs))
    title = TITLES[name]
    expected, _ = original.classify(3, row(title), SCENARIOS[name](), FakeQwen())
    actual, _ = fast.classify(3, row(title), SCENARIOS[name](), FakeQwen())
    assert actual == expected


def test_second_artwork_per_wins_like_the_original():
    class Mixed(FakeQwen):
        def generate(self, image, context, *, image_limit):
            self.calls.append(context)
            return super().generate(image, context.replace("fix then", "per second" if len(self.calls) > 1 else "fix"),
                                    image_limit=image_limit)

    result, _ = FastClassifierV2(helpers()).classify(0, row("fix then"), fetch(art(b"a"), art(b"b")), Mixed())
    assert result["classification"] == "PER" and result["source_used"] == "design"


def run_job(engine, rows, **budget):
    job = engine.start(rows, **budget)
    deadline = time.monotonic() + 20
    while engine.status(job)["state"] in ("STARTING", "RUNNING"):
        assert time.monotonic() < deadline
        time.sleep(0.01)
    return job


def rows_for(n=40):
    titles = ["per a", "fix b", "bad c", "boom d", "oom e", "fix f"]
    return [row(f"{titles[i % len(titles)]} {i}") for i in range(n)]


def pair(tmp_path, *, fast_config=FastConfig(), worker=None, **kwargs):
    config = EngineConfig(media_revision="sha")
    original = ClassificationEngine(tmp_path / "orig", load_row=media, config=config,
                                    runtime_factory=lambda _: runtime(), **kwargs)
    fast = FastClassificationEngine(tmp_path / "fast", load_row=media, config=config, fast=fast_config,
                                    runtime_factory=lambda _: runtime(worker or FakeQwen(batched=True)), **kwargs)
    return original, fast


def test_engine_results_schema_and_fingerprint_equal_the_original(tmp_path):
    (tmp_path / "orig").mkdir(), (tmp_path / "fast").mkdir()
    original, fast = pair(tmp_path)
    assert fast.signature == original.signature  # Pure speedups keep checkpoints interchangeable.
    rows = rows_for()
    a, b = run_job(original, rows), run_job(fast, rows)
    assert fast.results(b) == original.results(a)
    assert [item["row_index"] for item in fast.results(b)] == list(range(len(rows)))
    for key in ("state", "processed", "pending", "counts"):
        assert fast.status(b)[key] == original.status(a)[key]
    schemas = []
    for engine, job in ((original, a), (fast, b)):
        with sqlite3.connect(engine.root / job / "job.sqlite3") as db:
            schemas.append(set(db.execute("SELECT name, type, sql FROM sqlite_schema WHERE name NOT LIKE 'sqlite_%'")))
    assert schemas[0] == schemas[1]
    assert prepare_export_rows(rows, fast.results(b)) == prepare_export_rows(rows, original.results(a))


def test_batching_is_real_inside_the_engine_and_oom_is_recovered_like_v2(tmp_path):
    (tmp_path / "orig").mkdir(), (tmp_path / "fast").mkdir()
    worker = FakeQwen(batched=True, delay=0.005)
    original, fast = pair(tmp_path, worker=worker, fast_config=FastConfig(batch_size=8, batch_wait_ms=60))
    rows = [row(f"oom {i}") for i in range(16)]
    a, b = run_job(original, rows), run_job(fast, rows)
    assert fast.results(b) == original.results(a)
    assert all(item["errors"] == ["QWEN_OOM_RECOVERED"] for item in fast.results(b))
    assert max(worker.batch_sizes) > 1
    perf = json.loads((fast.root / b / "perf.json").read_text())
    assert perf["batching"][0]["max_size"] > 1


def test_cross_engine_resume_both_directions_without_loss_or_duplicates(tmp_path):
    (tmp_path / "orig").mkdir(), (tmp_path / "fast").mkdir()
    rows = rows_for(30)
    config = EngineConfig(media_revision="sha")
    reference = ClassificationEngine(tmp_path / "ref", load_row=media, config=config, runtime_factory=lambda _: runtime())
    (tmp_path / "ref").mkdir()
    expected = reference.results(run_job(reference, rows))
    original, fast = pair(tmp_path)
    for first, second in ((original, fast), (fast, original)):
        job = run_job(first, rows, max_rows=11)
        assert first.status(job)["state"] == "INTERRUPTED" and first.status(job)["processed"] == 11
        second.root = first.root  # Same job folder, other engine.
        second.resume(job)
        while second.status(job)["state"] in ("STARTING", "RUNNING"):
            time.sleep(0.01)
        assert second.status(job)["state"] == "COMPLETED"
        assert second.results(job) == expected


def test_deadline_pause_then_resume_completes_exactly_once(tmp_path):
    (tmp_path / "fast").mkdir()

    def slow(index, _row):
        time.sleep(0.03)
        return media(index, _row)

    # Four media workers keep the premise (the 1 s deadline expires mid-job); wider media concurrency would
    # finish all 150 rows first, which test_media.py covers separately.
    fast = FastClassificationEngine(tmp_path / "fast", load_row=slow, config=EngineConfig(media_revision="sha"),
                                    runtime_factory=lambda _: runtime(FakeQwen(batched=True)),
                                    fast=FastConfig(media_workers=4))
    rows = [row(f"fix {i}") for i in range(150)]
    job = fast.start(rows, max_seconds=1)
    while fast.status(job)["state"] in ("STARTING", "RUNNING"):
        time.sleep(0.01)
    paused = fast.status(job)
    assert paused["state"] == "INTERRUPTED" and 0 < paused["processed"] < 150
    fast.resume(job)
    while fast.status(job)["state"] in ("STARTING", "RUNNING"):
        time.sleep(0.01)
    results = fast.results(job)
    assert fast.status(job)["state"] == "COMPLETED"
    assert [item["row_index"] for item in results] == list(range(150))


def test_failed_media_stays_failed_never_fix_and_is_recoverable_on_a_new_attempt(tmp_path):
    (tmp_path / "fast").mkdir()
    healthy = {"on": False}

    def flaky(index, _row):
        if index % 2 == 0 and not healthy["on"]:
            raise OSError("HTTP 503")
        return media(index, _row)

    cache = tmp_path / "cache.sqlite3"
    config = FastConfig(persistent_cache_path=str(cache))
    engine = FastClassificationEngine(tmp_path / "fast", load_row=flaky, config=EngineConfig(media_revision="sha"),
                                      runtime_factory=lambda _: runtime(FakeQwen(batched=True)), fast=config)
    rows = [row(f"fix {i}") for i in range(10)]
    job = run_job(engine, rows)
    results = engine.results(job)
    failed = [item for item in results if item["status"] == "failed"]
    assert len(failed) == 5 and all(item["classification"] is None and needs_media_recovery(item) for item in failed)
    assert all("MEDIA_ERROR" in item["errors"] for item in failed)
    healthy["on"] = True  # The outage ends. Nothing about the failure was cached.
    job2 = run_job(engine, rows)
    assert {item["status"] for item in engine.results(job2)} == {"completed"}


def test_engine_error_marks_failed_keeps_committed_rows_and_original_engine_can_finish(tmp_path):
    (tmp_path / "fast").mkdir()

    def poisoned(index, _row):
        if index == 9:
            broken = art(b"x")
            broken["image"].tobytes = lambda: (_ for _ in ()).throw(MemoryError("decoder blew up"))
            return fetch(broken)
        time.sleep(0.01 if index < 9 else 0)
        return media(index, _row)

    config = EngineConfig(media_revision="sha")
    fast = FastClassificationEngine(tmp_path / "fast", load_row=poisoned, config=config,
                                    runtime_factory=lambda _: runtime(FakeQwen(batched=True)))
    rows = [row(f"fix {i}") for i in range(14)]
    job = run_job(fast, rows)
    state = fast.status(job)
    assert state["state"] == "FAILED" and state["last_error"] == "ENGINE_ERROR"
    committed = fast.results(job)
    assert len(committed) < 14 and len({item["row_index"] for item in committed}) == len(committed)
    original = ClassificationEngine(tmp_path / "fast", load_row=media, config=config, runtime_factory=lambda _: runtime())
    original.resume(job)
    while original.status(job)["state"] in ("STARTING", "RUNNING"):
        time.sleep(0.01)
    final = original.results(job)
    assert original.status(job)["state"] == "COMPLETED" and len(final) == 14
    assert all(item in final for item in committed)


def test_concurrent_writer_is_rejected(tmp_path):
    (tmp_path / "fast").mkdir()
    gate = __import__("threading").Event()

    def blocking(index, _row):
        gate.wait(5)
        return media(index, _row)

    fast = FastClassificationEngine(tmp_path / "fast", load_row=blocking, config=EngineConfig(media_revision="sha"),
                                    runtime_factory=lambda _: runtime(FakeQwen(batched=True)))
    job = fast.start([row(f"fix {i}") for i in range(3)])
    try:
        with pytest.raises(RuntimeError, match="owns"):
            fast.resume(job)
    finally:
        gate.set()
    while fast.status(job)["state"] in ("STARTING", "RUNNING"):
        time.sleep(0.01)


def test_result_changing_options_fork_the_fingerprint_but_speedups_do_not(tmp_path):
    base = ClassificationEngine(tmp_path, load_row=media).signature
    make = lambda fast: FastClassificationEngine(tmp_path, load_row=media, fast=fast).signature
    assert make(FastConfig(batch_size=2, classify_threads=3, persistent_cache_path="x")) == base
    assert make(FastConfig(max_new_tokens=96)) != base


def test_default_engine_is_the_frozen_original_and_fast_is_opt_in(tmp_path, monkeypatch):
    monkeypatch.delenv("PC_ENGINE", raising=False)
    assert type(make_engine(tmp_path, load_row=media)) is ClassificationEngine
    monkeypatch.setenv("PC_ENGINE", "fast")
    assert type(make_engine(tmp_path, load_row=media)) is FastClassificationEngine
    with pytest.raises(ValueError):
        make_engine(tmp_path, load_row=media, kind="other")


def test_fast_modules_are_part_of_the_fingerprinted_bundle_and_rc25_stays_accepted():
    files = production._worker_files()
    for name in ("__init__", "cache", "batching", "router", "classifier", "engine"):
        assert f"product_classifier/fast_v2/{name}.py" in files  # Unfingerprinted code must never run in the worker.
    rc25 = "39f90a4ee65a732ce7bb487b6d9b3f47b0013f30a2fb6157d691533f3c73f4bd"
    assert production.worker_compatibility_sha256() != rc25 and rc25 in production.worker_compatibility_candidates()
