"""Media-path acceleration for the fast engine. Concurrency control only: no policy, host scope or retry change.

* ``HostGate``: per-host concurrency with adaptive backpressure (a rate limit, 5xx or timeout halves that host's
  limit; sustained success restores it). A gate wraps one transport attempt, never a retry sleep, so a row that is
  backing off does not hold a host slot.
* ``DedupFetcher`` (cache.py) coalesces identical in-flight URLs and keeps bounded successes. Failures are never
  shared or remembered, so each row still sees its own failure reason and its own Recovery eligibility.
* A decode limiter keeps the number of simultaneous full-size decodes at the original level while more downloads
  (network waiting) overlap, so peak memory does not grow with the extra fetch threads.
* Large Recovery streams (``large_downloads``): the frozen path holds one process-wide lock across download *and*
  decode, so every oversized file is fetched strictly one after another whatever the loader count (production
  816-row v14 job, MEASURED: 288 streamed loads serialized; per-row media time grew with loaders 4 -> 12 by 2.6x
  while the phase wall did not move). Here up to ``large_downloads`` streams download at once (each also holds
  its host's gate slot), and the full-size decode still runs one file at a time under the original lock.
* ``reuse_bytes`` (opt-in, ``PC_FAST_REUSE_MB``): identical approved URLs inside one job share one transfer.
  Ordinary fetches share the downloaded bytes (``DedupFetcher``); oversized Recovery streams share the decoded,
  already size-reduced pages (``DecodedReuse``; production 816-row v15 job, MEASURED: 192 streamed loads for 164
  distinct sources). Each row still decodes/receives its own copy and is classified on its own; a failure is
  never shared, the next row makes its own attempt.
"""

import time
from collections import OrderedDict
from concurrent.futures import Future
from contextlib import contextmanager
from threading import BoundedSemaphore, Condition, Lock
from urllib.parse import urlsplit

from ..production_media import ApprovedMedia, MediaResponseError
from .cache import DedupFetcher

# The exact function ``declared_length_fetch`` mirrors, captured at import: if ``ApprovedMedia.fetch`` is replaced
# later (a test double, another wrapper), the precheck is not installed and the replacement is used unchanged.
_FROZEN_FETCH = ApprovedMedia.fetch

PRESSURE_REASONS = frozenset({"rate_limited", "server_unavailable"})


def _pressure(exc):
    return isinstance(exc, TimeoutError) or getattr(exc, "reason", None) in PRESSURE_REASONS


class HostGate:
    """``adaptive`` (rejected on T4: timeouts collapsed slow hosts to one slot) or ``fixed``: a constant per-host cap;
    only a genuine 429 pauses that host, for its Retry-After (bounded) or 5 s, without lowering the cap."""

    def __init__(self, limit=6, floor=1, restore_after=20, *, mode="adaptive", clock=time.monotonic):
        if limit < 1 or floor < 1 or floor > limit or restore_after < 1 or mode not in ("adaptive", "fixed"):
            raise ValueError("Invalid host gate bounds")
        self.limit, self.floor, self.restore_after, self.mode, self._clock = limit, floor, restore_after, mode, clock
        self._cv = Condition()
        self._hosts = {}
        self.stats = {"waited_seconds": 0.0, "throttles": 0, "attempts": 0, "peak_active": 0}

    @contextmanager
    def slot(self, host):
        began = time.perf_counter()
        with self._cv:
            state = self._hosts.setdefault(host, {"active": 0, "limit": self.limit, "ok": 0, "paused_until": 0.0})
            while state["active"] >= state["limit"] or self._clock() < state["paused_until"]:
                pause = state["paused_until"] - self._clock()
                self._cv.wait(pause if pause > 0 else None)
            state["active"] += 1
            self.stats["attempts"] += 1
            self.stats["waited_seconds"] += time.perf_counter() - began
            self.stats["peak_active"] = max(self.stats["peak_active"], state["active"])
        try:
            yield state
        finally:
            with self._cv:
                state["active"] -= 1
                self._cv.notify_all()

    def report(self, host, *, ok, pressure=False, retry_after=None, rate_limited=False):
        with self._cv:
            state = self._hosts[host]
            if self.mode == "fixed":
                if rate_limited:
                    state["paused_until"] = max(state["paused_until"],
                                                self._clock() + min(max(retry_after or 5, 1), 60))
                    self.stats["throttles"] += 1
                return
            if pressure:
                if state["limit"] > self.floor:
                    state["limit"] = max(self.floor, state["limit"] // 2)
                self.stats["throttles"] += 1
                state["ok"] = 0
            elif ok:
                state["ok"] += 1
                if state["ok"] >= self.restore_after and state["limit"] < self.limit:
                    state["limit"] += 1
                    state["ok"] = 0
                    self._cv.notify_all()

    def limits(self):
        with self._cv:
            return {host: state["limit"] for host, state in self._hosts.items()}

    def gate(self, fetch):
        def gated(url):
            host = urlsplit(url).hostname or ""
            with self.slot(host):
                try:
                    value = fetch(url)
                except Exception as exc:
                    self.report(host, ok=False, pressure=_pressure(exc), retry_after=getattr(exc, "retry_after", None),
                                rate_limited=getattr(exc, "reason", None) == "rate_limited")
                    raise
                self.report(host, ok=True)
                return value
        return gated


def _pages_bytes(value):
    pages = value[0]
    total = 0
    for image, _ in pages:
        nbytes = getattr(image, "nbytes", None)
        if nbytes is None:
            width, height = image.size
            nbytes = width * height * max(1, len(image.getbands()))
        total += nbytes
    return total


def _copy_pages(value):
    pages, truncated, total = value
    return [(image.copy(), page) for image, page in pages], truncated, total


class DecodedReuse:
    """Single-flight, bounded reuse of decoded oversized media for one ``RecoveryMedia`` (one job phase).

    Keyed by the exact approved URL. Callers have already passed their own row's approval check. Every caller,
    including the one that downloaded, receives its own copy of the pages. A failed load is never shared or
    remembered: waiting callers make their own attempt.
    """

    def __init__(self, max_bytes):
        if type(max_bytes) is not int or max_bytes <= 0:
            raise ValueError("Invalid reuse budget")
        self.max_bytes = max_bytes
        self._lock = Lock()
        self._values, self._pending, self._size = OrderedDict(), {}, 0
        self.hits = self.misses = 0

    def __call__(self, url, load):
        """Returns ``(value, shared)``."""
        with self._lock:
            if url in self._values:
                self._values.move_to_end(url)
                self.hits += 1
                return _copy_pages(self._values[url]), True
            current = self._pending.get(url)
            own = current is None
            if own:
                current = self._pending[url] = Future()
        if not own:
            try:
                value = current.result()
            except BaseException:
                return load(url), False
            with self._lock:
                self.hits += 1
            return _copy_pages(value), True
        try:
            value = load(url)
        except BaseException as exc:
            current.set_exception(exc)
            raise
        else:
            current.set_result(value)
            self._store(url, value)
            return _copy_pages(value), False
        finally:
            with self._lock:
                self._pending.pop(url, None)

    def _store(self, url, value):
        size = _pages_bytes(value)
        with self._lock:
            self.misses += 1
            if size > self.max_bytes:
                return
            self._values[url] = value
            self._size += size
            while self._size > self.max_bytes:
                _, old = self._values.popitem(last=False)
                self._size -= _pages_bytes(old)

    def stats(self):
        with self._lock:
            return {"hits": self.hits, "misses": self.misses, "bytes": self._size}


class MediaAcceleration:
    def __init__(self, gate, dedup, decode_slots):
        self.gate, self.dedup, self.decode_slots = gate, dedup, decode_slots
        self._lock = Lock()
        self.decode_wait = 0.0
        self.large_downloads, self.large_streams, self.large_wait = 0, 0, 0.0
        self.reuse = None
        self.length_rejects = None  # None: precheck off; else [count] of bodies never read (declared too large).

    def stats(self):
        report = {"dedup": self.dedup.stats(), "host_gate": dict(self.gate.stats, limits=self.gate.limits()),
                  "decode_slots": self.decode_slots, "decode_wait_seconds": round(self.decode_wait, 3),
                  "large_downloads": self.large_downloads, "large_streams": self.large_streams,
                  "large_wait_seconds": round(self.large_wait, 3),
                  "large_reuse": self.reuse.stats() if self.reuse is not None else None}
        if self.length_rejects is not None:
            report["length_rejects"] = self.length_rejects[0]
        return report


def declared_length_fetch(transport, on_reject=None):
    """``ApprovedMedia.fetch`` that refuses a body whose declared ``Content-Length`` already exceeds the byte limit.

    Production 816-row v18 job (MEASURED, section 19): 197 sources ended the first pass as ``BYTE_LIMIT`` after
    reading 30 MiB + 1 byte each (~5.9 GB), then Recovery streamed the same files again. The outcome is the very
    same exception (``too_large`` -> ``BYTE_LIMIT``, oversized + Recovery-eligible), raised before the body is read.
    Everything else is ``ApprovedMedia.fetch`` unchanged (same host scope, redirects, statuses, limits, and the
    actual-size check still applies when the header is absent, malformed or understated). A server that overstates
    its length now ends ``BYTE_LIMIT`` too, so that row is still Recovery-eligible and streamed like any large file.
    """
    limit = transport.byte_limit

    def fetch(url):
        with transport.open_response(url) as response:
            declared = (response.getheader("Content-Length", "") or "").strip()
            if declared.isascii() and declared.isdigit() and (len(declared) > 15 or int(declared) > limit):
                if on_reject is not None:
                    on_reject()
                raise MediaResponseError("too_large", "Media byte limit exceeded")
            data = response.read(limit + 1)
            if not data:
                raise MediaResponseError("empty", "Media response is empty")
            if len(data) > limit:
                raise MediaResponseError("too_large", "Media byte limit exceeded")
            return data, response.getheader("Content-Type", "")
    return fetch


def _precheck_supported(transport):
    """Only the unmodified production transport: its ``fetch`` is exactly the body mirrored above (not replaced on
    the class, a subclass or the instance)."""
    return (isinstance(transport, ApprovedMedia) and ApprovedMedia.fetch is _FROZEN_FETCH
            and type(transport).fetch is _FROZEN_FETCH and isinstance(getattr(transport, "byte_limit", None), int)
            and getattr(getattr(transport, "fetch", None), "__func__", None) is _FROZEN_FETCH)


def accelerate(recovery, *, host_limit=6, decode_slots=4, dedup_bytes=128 * 1024 * 1024, mode="adaptive",
               large_downloads=0, reuse_bytes=0, length_precheck=False):
    """Install the gates on a ``RecoveryMedia``-like object (one with ``transport`` and ``media``)."""
    gate = HostGate(host_limit, mode=mode)
    transport = recovery.transport
    fetch, rejects = transport.fetch, None
    if length_precheck and _precheck_supported(transport):
        rejects = [0]
        reject_lock = Lock()

        def counted():
            with reject_lock:
                rejects[0] += 1

        fetch = declared_length_fetch(transport, counted)
    dedup = DedupFetcher(gate.gate(fetch), max_bytes=dedup_bytes)
    transport.fetch = dedup
    permits = BoundedSemaphore(decode_slots)
    accel = MediaAcceleration(gate, dedup, decode_slots)
    accel.length_rejects = rejects
    decode = recovery.media.bytes_to_images

    def limited(data, content_type):
        began = time.perf_counter()
        with permits:
            waited = time.perf_counter() - began
            if waited > 0.001:
                with accel._lock:
                    accel.decode_wait += waited
            return decode(data, content_type)

    recovery.media.bytes_to_images = limited
    if large_downloads and hasattr(recovery, "large_download_slot"):
        streams = BoundedSemaphore(large_downloads)
        accel.large_downloads = large_downloads

        @contextmanager
        def large_slot(url):
            began = time.perf_counter()
            with streams, gate.slot(urlsplit(url).hostname or ""):
                with accel._lock:
                    accel.large_wait += time.perf_counter() - began
                    accel.large_streams += 1
                yield

        recovery.large_download_slot = large_slot
    if reuse_bytes and hasattr(recovery, "large_reuse"):
        accel.reuse = recovery.large_reuse = DecodedReuse(reuse_bytes)
    return accel
