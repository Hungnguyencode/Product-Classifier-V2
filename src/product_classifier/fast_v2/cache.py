"""Persistent versioned feature cache and bounded URL de-duplication.

Only successful values are ever stored. A temporary media or helper failure must never become a permanent
result, so every ``put`` and every cached fetch is conditional on success.
"""

import hashlib
import json
import sqlite3
import time
from collections import OrderedDict
from concurrent.futures import Future
from pathlib import Path
from threading import Lock

FEATURE_SCHEMA = 1


def _digest(value):
    text = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(text.encode()).hexdigest()


class PersistentFeatureCache:
    """OCR / face / CLIP evidence keyed by image content, invalidated by model and schema identity."""

    def __init__(self, path, identity, *, max_entries=50_000):
        self.path = Path(path)
        self.version = _digest({"schema": FEATURE_SCHEMA, "identity": identity})
        self.max_entries = max_entries
        self._lock = Lock()
        self.hits = self.misses = self.writes = self.errors = 0
        self._db = None
        self._open()

    def _open(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        try:
            self._connect()
        except sqlite3.DatabaseError:
            self._quarantine()
            self._connect()

    def _connect(self):
        self._db = sqlite3.connect(self.path, timeout=10, check_same_thread=False, isolation_level=None)
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("PRAGMA synchronous=NORMAL")
        self._db.execute("CREATE TABLE IF NOT EXISTS features (version TEXT NOT NULL, key TEXT NOT NULL, "
                         "payload TEXT NOT NULL, PRIMARY KEY (version, key))")
        self._db.execute("SELECT COUNT(*) FROM features").fetchone()

    def _quarantine(self):
        if self._db is not None:
            self._db.close()
            self._db = None
        # A damaged cache is only an optimization: set it aside and rebuild instead of failing the job.
        for suffix in ("", "-wal", "-shm"):
            source = Path(str(self.path) + suffix)
            if source.exists():
                source.replace(Path(f"{self.path}{suffix}.corrupt-{int(time.time())}"))

    def get(self, key):
        with self._lock:
            try:
                row = self._db.execute("SELECT payload FROM features WHERE version = ? AND key = ?",
                                       (self.version, key)).fetchone()
                if row is not None:
                    value = tuple(json.loads(row[0]))
                    if len(value) == 5:
                        self.hits += 1
                        return value
            except (sqlite3.DatabaseError, ValueError):
                self.errors += 1
            self.misses += 1
            return None

    def put(self, key, value):
        """Store (ocr, faces, clip, margin, gap). Callers must only pass error-free evidence."""
        with self._lock:
            try:
                self._db.execute("INSERT OR REPLACE INTO features VALUES (?, ?, ?)",
                                 (self.version, key, json.dumps(list(value), ensure_ascii=False, allow_nan=False)))
                self.writes += 1
                if self.writes % 256 == 0:
                    self._evict()
            except (sqlite3.DatabaseError, ValueError):
                self.errors += 1

    def _evict(self):
        total = self._db.execute("SELECT COUNT(*) FROM features").fetchone()[0]
        if total > self.max_entries:
            self._db.execute("DELETE FROM features WHERE rowid IN (SELECT rowid FROM features "
                             "ORDER BY rowid LIMIT ?)", (total - self.max_entries + self.max_entries // 10,))

    def stats(self):
        return {"hits": self.hits, "misses": self.misses, "writes": self.writes, "errors": self.errors}

    def close(self):
        with self._lock:
            if self._db is not None:
                self._db.close()
                self._db = None


class DedupFetcher:
    """Drop-in for ``MediaLoader.fetch_bytes``: coalesce concurrent identical URLs, keep bounded successes.

    A failure is never shared or remembered: each caller retries on its own, so recovery semantics
    (retry policy, failure reason, FAILED-product recovery) stay exactly those of the wrapped fetcher.
    """

    def __init__(self, fetch, *, max_bytes=128 * 1024 * 1024):
        self._fetch = fetch
        self.max_bytes = max_bytes
        self._values = OrderedDict()
        self._size = 0
        self._pending = {}
        self._lock = Lock()
        self.hits = self.misses = 0

    def __call__(self, url):
        if self.max_bytes <= 0:
            return self._fetch(url)
        with self._lock:
            if url in self._values:
                self._values.move_to_end(url)
                self.hits += 1
                return self._values[url]
            current = self._pending.get(url)
            own = current is None
            if own:
                current = self._pending[url] = Future()
        if not own:
            try:
                value = current.result()
            except BaseException:
                return self._fetch(url)
            with self._lock:
                self.hits += 1
            return value
        try:
            value = self._fetch(url)
        except BaseException as exc:
            current.set_exception(exc)
            raise
        else:
            current.set_result(value)
            self._store(url, value)
            return value
        finally:
            with self._lock:
                self._pending.pop(url, None)

    def _store(self, url, value):
        size = len(value[0])
        with self._lock:
            self.misses += 1
            if size > self.max_bytes:
                return
            self._values[url] = value
            self._size += size
            while self._size > self.max_bytes:
                _, old = self._values.popitem(last=False)
                self._size -= len(old[0])

    def stats(self):
        return {"hits": self.hits, "misses": self.misses, "bytes": self._size}


def wrap_media_loader(loader, *, max_bytes=128 * 1024 * 1024):
    """Install URL de-duplication on a MediaLoader-like object; returns the wrapper for telemetry."""
    wrapper = DedupFetcher(loader.fetch_bytes, max_bytes=max_bytes)
    loader.fetch_bytes = wrapper
    return wrapper
