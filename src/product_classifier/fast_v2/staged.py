"""Staged model setup for the fast engine (opt-in). Section 17 of PERFORMANCE_OPTIMIZATION.md.

Production R21 on L4 (v16, MEASURED): setup 30.6 s, of which 25.85 s is the SHA-256 check of 9.9 GB of pinned
weights. The largest shard (5.33 GB) is read by one sequential stream at ~0.22 GB/s, far below the CPU's hashing
speed, so the check waits on Volume reads, not on hashing. Media and CPU features also only started after the
whole setup, so the first batch held 4 rows and R21 needed three GPU passes.

``read_ahead``: the same file, in order, read by several threads ahead of a single hasher. The digest, the bytes
and the pinned token are unchanged (``production_worker._verify_hf_file(blocks=...)``).

``DeferredQwen``: the Qwen worker of a runtime whose helpers are ready (helper weights verified) while Qwen still
loads and is verified. Anything that needs Qwen waits for ``ready()``, which raises the load or integrity error.
``StagedWorker`` is what the engine hands to the batcher; the engine also waits for it before it writes its first
row, so a failed integrity check fails the job and never produces rows.
"""

import os
import threading
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from itertools import islice

CHUNK = 16 * 1024 * 1024
MAX_READERS = 16


def verify_readers(env=os.environ):
    """``PC_FAST_VERIFY_READERS``: 0 (default) keeps the sequential 1 MiB reads; 2-16 reads ahead in parallel."""
    raw = env.get("PC_FAST_VERIFY_READERS", "0").strip() or "0"
    value = int(raw) if raw.isdigit() else -1
    if value == 1 or not 0 <= value <= MAX_READERS:
        raise ValueError("PC_FAST_VERIFY_READERS must be 0 or 2-16")
    return value


def early_features(env=os.environ):
    raw = env.get("PC_FAST_EARLY_FEATURES", "0").strip() or "0"
    if raw not in ("0", "1"):
        raise ValueError("PC_FAST_EARLY_FEATURES must be 0 or 1")
    return raw == "1"


def read_ahead(path, *, readers=4, chunk=CHUNK, depth=None):
    """Yield the bytes of ``path`` in order; ``readers`` threads keep up to ``depth`` chunks in flight.

    Memory is bounded by ``depth * chunk``. A file that grows or shrinks while it is read yields exactly the bytes
    that were read, so a pinned digest can only mismatch, never pass on bytes it did not see."""
    if type(readers) is not int or not 1 <= readers <= MAX_READERS or type(chunk) is not int or chunk < 4096:
        raise ValueError("Invalid read-ahead bounds")
    depth = depth or 2 * readers
    size = os.stat(path).st_size
    local, handles, lock = threading.local(), [], threading.Lock()

    def read(offset, length):
        handle = getattr(local, "handle", None)
        if handle is None:
            handle = local.handle = open(path, "rb")
            with lock:
                handles.append(handle)
        handle.seek(offset)
        return handle.read(length)

    pool = ThreadPoolExecutor(readers, thread_name_prefix="verify-read")
    pending = deque()
    try:
        offsets = iter(range(0, size, chunk))
        for offset in islice(offsets, depth):
            pending.append(pool.submit(read, offset, chunk))
        while pending:
            data = pending.popleft().result()
            following = next(offsets, None)
            if following is not None:
                pending.append(pool.submit(read, following, chunk))
            if data:
                yield data
        # Bytes appended after the size was taken are part of the file too: never stop short of its end.
        offset = size
        while tail := read(offset, chunk):
            yield tail
            offset += len(tail)
    finally:
        for future in pending:
            future.cancel()
        pool.shutdown(wait=True)
        for handle in handles:
            handle.close()


def blocks_reader(readers):
    """``blocks`` argument for ``_verify_hf_snapshot``; None keeps the original sequential path."""
    if not readers:
        return None
    return lambda path: read_ahead(path, readers=readers)


class DeferredQwen:
    """Qwen worker placeholder. ``ready()`` returns the loaded worker only after its load and every integrity
    check succeeded, and raises their error otherwise (every time it is asked)."""

    def __init__(self, future, oom_error):
        self._future = future
        self.oom_error = oom_error
        self.ready_at = None  # time.perf_counter() when Qwen became usable (set by the loader).

    def ready(self, timeout=None):
        return self._future.result(timeout)

    def done(self):
        return self._future.done()


class StagedWorker:
    """Batcher-facing stand-in for a ``DeferredQwen``. ``finalize`` (precision check, batch upgrade) runs once on
    the loaded worker; until it succeeded, every call waits for it or raises its error."""

    def __init__(self, deferred, finalize):
        self.deferred = deferred
        self.oom_error = deferred.oom_error
        self._finalize = finalize
        self._worker = None
        self._lock = threading.Lock()

    def wait_ready(self):
        with self._lock:
            if self._worker is None:
                self._worker = self._finalize(self.deferred.ready())
            return self._worker

    @property
    def system_prompt(self):
        return self.wait_ready().system_prompt

    def generate_batch(self, images, contexts, *, image_limit):
        worker = self.wait_ready()
        if hasattr(worker, "generate_batch"):
            return worker.generate_batch(images, contexts, image_limit=image_limit)
        return [worker.generate(image, text, image_limit=image_limit) for image, text in zip(images, contexts)]

    def generate(self, image, model_context, *, image_limit):
        return self.wait_ready().generate(image, model_context, image_limit=image_limit)

    def empty_cache(self):
        self.wait_ready().empty_cache()


def start_deferred(load, oom_error, *, after=()):
    """Run ``load`` in its own thread; the result is usable only after ``load`` and every callable in ``after``
    (integrity checks, cache restores) returned without raising."""
    deferred = DeferredQwen(None, oom_error)

    def run():
        worker = load()
        for check in after:
            check()
        deferred.ready_at = time.perf_counter()
        return worker

    pool = ThreadPoolExecutor(1, thread_name_prefix="qwen-stage")
    deferred._future = pool.submit(run)
    pool.shutdown(wait=False)  # The submitted load still runs to completion.
    return deferred
