import sqlite3
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event

import pytest

from product_classifier.fast_v2.cache import DedupFetcher, PersistentFeatureCache
from product_classifier.fast_v2.classifier import FastClassifierV2

from .fakes import FakeQwen, art, fetch, helpers, row

IDENTITY = {"models": {"qwen": "a"}, "media": "m1"}


def test_persistent_cache_round_trips_and_survives_reopen(tmp_path):
    cache = PersistentFeatureCache(tmp_path / "f.sqlite3", IDENTITY)
    assert cache.get("k") is None
    cache.put("k", ("ocr text", 0, "typography", -0.2, 0.1))
    cache.close()
    reopened = PersistentFeatureCache(tmp_path / "f.sqlite3", IDENTITY)
    assert reopened.get("k") == ("ocr text", 0, "typography", -0.2, 0.1)
    assert reopened.stats()["hits"] == 1


def test_cache_is_versioned_by_model_and_schema_identity(tmp_path):
    path = tmp_path / "f.sqlite3"
    first = PersistentFeatureCache(path, IDENTITY)
    first.put("k", ("t", 1, "c", 0.5, None))
    other = PersistentFeatureCache(path, {"models": {"qwen": "b"}, "media": "m1"})
    assert other.version != first.version and other.get("k") is None


def test_corrupt_cache_is_quarantined_and_rebuilt_not_fatal(tmp_path):
    path = tmp_path / "f.sqlite3"
    path.write_bytes(b"this is not a sqlite database" * 50)
    cache = PersistentFeatureCache(path, IDENTITY)
    cache.put("k", ("t", 0, "c", 0.1, None))
    assert cache.get("k") is not None
    assert list(tmp_path.glob("f.sqlite3.corrupt-*"))


def test_cache_eviction_bounds_the_table(tmp_path):
    cache = PersistentFeatureCache(tmp_path / "f.sqlite3", IDENTITY, max_entries=300)
    for i in range(1024):
        cache.put(f"k{i}", ("t", 0, "c", 0.1, None))
    with sqlite3.connect(tmp_path / "f.sqlite3") as db:
        assert db.execute("SELECT COUNT(*) FROM features").fetchone()[0] <= 300 + 256


def test_failed_helper_evidence_is_never_persisted_and_success_is_reused(tmp_path):
    cache = PersistentFeatureCache(tmp_path / "f.sqlite3", IDENTITY)
    bad = FastClassifierV2(helpers(ocr="[OCR_ERROR] boom"), persistent=cache)
    result, _ = bad.classify(0, row(), fetch(art(b"x")), FakeQwen())
    assert "OCR_ERROR" in result["errors"] and cache.stats()["writes"] == 0
    good_helpers = helpers()
    good = FastClassifierV2(good_helpers, persistent=cache)
    good.classify(0, row(), fetch(art(b"x")), FakeQwen())
    assert cache.stats()["writes"] == 1
    again_helpers = helpers()
    again = FastClassifierV2(again_helpers, persistent=cache)  # Fresh in-memory caches, like a new window.
    again.classify(1, row(), fetch(art(b"x")), FakeQwen())
    assert all(item.call_count == 0 for item in (again_helpers[0].read, again_helpers[1].count, again_helpers[2].score))
    assert cache.stats()["hits"] == 1


def test_dedup_fetcher_coalesces_concurrent_identical_urls():
    gate, calls = Event(), []

    def slow(url):
        calls.append(url)
        gate.wait(5)
        return b"payload", "image/png"

    fetcher = DedupFetcher(slow)
    with ThreadPoolExecutor(6) as pool:
        futures = [pool.submit(fetcher, "https://x/a.png") for _ in range(6)]
        while not calls:
            pass
        gate.set()
        assert {future.result(5) for future in futures} == {(b"payload", "image/png")}
    assert calls == ["https://x/a.png"] and fetcher(  "https://x/a.png") == (b"payload", "image/png")


def test_dedup_fetcher_never_caches_or_shares_a_failure():
    outcomes = iter([OSError("HTTP 503 temporary"), (b"ok", "image/png"), (b"ok", "image/png")])
    calls = []

    def flaky(url):
        calls.append(url)
        outcome = next(outcomes)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    fetcher = DedupFetcher(flaky)
    with pytest.raises(OSError, match="503"):
        fetcher("u")
    assert fetcher("u") == (b"ok", "image/png")  # A later retry reaches the origin: no permanent failure.
    assert fetcher("u") == (b"ok", "image/png") and len(calls) == 2


def test_dedup_fetcher_respects_the_byte_budget_and_can_be_disabled():
    fetcher = DedupFetcher(lambda url: (b"x" * 40, ""), max_bytes=100)
    for name in "abc":
        fetcher(name)
    assert fetcher.stats()["bytes"] <= 100
    calls = []
    off = DedupFetcher(lambda url: calls.append(url) or (b"x", ""), max_bytes=0)
    off("u"), off("u")
    assert len(calls) == 2
