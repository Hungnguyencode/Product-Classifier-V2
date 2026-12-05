"""Opt-in engine: same job API, SQLite schema, states and checkpoint transaction as ``ClassificationEngine``.

Differences are confined to execution: CPU feature work and GPU batches are decoupled (up to ``classify_threads``
rows in flight while one collector batches Qwen calls), evidence is cached persistently, and an optional
router can skip Qwen for provably decorative designs. With the defaults the results are row-for-row identical
to the frozen engine and the ``engine_signature`` is unchanged, so a job can be started with one engine and
resumed with the other.
"""

import json
import os
import time
from collections import Counter, deque
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from contextlib import closing
from copy import copy
from dataclasses import dataclass, field, replace
from functools import partial
from pathlib import Path
from urllib.parse import urlsplit

from ..engine_v2 import (
    ClassificationEngine, EngineConfig, _connection, _encode, _hash, _load_media, _metadata, _save_metadata,
)
from ..profile_v2 import trace_span
from ..runtime_v2 import MODEL_REVISIONS, load_runtime
from .batching import BatchingQwen, upgrade_worker
from .cache import PersistentFeatureCache
from .classifier import FastClassifierV2
from .router import Router, RouterConfig
from .staged import DeferredQwen, StagedWorker

DEFAULT_NEW_TOKENS = 220
ENGINE_VERSION = "fast-v2-1"
IDENTITY_PACKAGES = ("rapidocr", "onnxruntime", "opencv-python", "Pillow", "numpy", "transformers", "torch")


def _package_versions():
    from importlib.metadata import PackageNotFoundError, version

    found = {}
    for name in IDENTITY_PACKAGES:
        try:
            found[name] = version(name)
        except PackageNotFoundError:
            found[name] = None
    return found


@dataclass(frozen=True)
class FastConfig:
    batch_size: int = 12  # T4 smoke: 12 and 16 beat 8 by ~1.2x; adaptive OOM halving still applies.
    batch_wait_ms: int = 40
    media_workers: int = 4  # Network-bound fetch threads (never fewer than EngineConfig.cpu_workers).
    host_limit: int = 6  # Max simultaneous attempts per media host (adaptive: backs off on 429/5xx/timeouts).
    first_pass_tokens: int = 0  # Opt-in (benchmark: no effect on the 16 invalid-output rows). Was 96; Straggler isolation (see batching.py); 0 = one pass at max_new_tokens.
    arrival_wait_ms: int = 1500  # Max extra wait for rows still computing OCR/face/CLIP; 0 = legacy behaviour.
    classify_threads: int = 0  # 0 = batch_size + 2. L4 bf16 b12: 24 measured -20% wall (fuller batches, less GPU idle).
    media_prefetch: int = 0  # 0 = 2 x classify_threads
    max_new_tokens: int = DEFAULT_NEW_TOKENS
    persistent_cache_path: str | None = None
    router: RouterConfig = field(default_factory=RouterConfig)
    # Qwen weights: "nf4" (production) or unquantized "fp16" / "bf16" (bf16 needs Ampere+, e.g. L4). Same model,
    # revision and policy, so the client-verified engine signature is unchanged; the precision is recorded in the
    # checkpoint's engine history and a job never resumes under a different precision.
    precision: str = "nf4"
    # Keep media fetched during a window's deadline drain for the next window instead of fetching it again.
    carry_media: bool = True
    # Opt-in (PC_FAST_HOST_DISPATCH=1): hand media loaders rows whose first media host is not already saturated, so
    # one unresponsive host cannot park every loader at its gate. Normal phase only (Recovery keeps its frozen plan).
    host_dispatch: bool = False

    def __post_init__(self):
        for value in (self.batch_size, self.batch_wait_ms, self.max_new_tokens):
            if type(value) is not int or value < 1:
                raise ValueError("FastConfig sizes must be positive integers")
        if self.batch_size > 32 or any(type(v) is not int or v < 0 for v in (self.classify_threads, self.media_prefetch, self.arrival_wait_ms, self.first_pass_tokens)):
            raise ValueError("Invalid FastConfig bounds")
        if any(type(v) is not int or v < 1 for v in (self.media_workers, self.host_limit)):
            raise ValueError("Invalid media bounds")
        if self.precision not in ("nf4", "fp16", "bf16"):
            raise ValueError("Invalid Qwen precision")
        if type(self.carry_media) is not bool or type(self.host_dispatch) is not bool:
            raise ValueError("Invalid carry_media / host_dispatch")

    @property
    def threads(self):
        return max(self.classify_threads or self.batch_size + 2, self.batch_size)

    @property
    def prefetch(self):
        return max(self.media_prefetch or 2 * self.threads, self.threads)

    @classmethod
    def from_env(cls, env=os.environ):
        calibration = None
        if env.get("PC_FAST_ROUTER_CALIBRATION"):
            calibration = json.loads(Path(env["PC_FAST_ROUTER_CALIBRATION"]).read_text(encoding="utf-8"))
        return cls(batch_size=int(env.get("PC_FAST_BATCH", 12)),
                   media_workers=int(env.get("PC_FAST_MEDIA_WORKERS", 4)),
                   host_limit=int(env.get("PC_FAST_HOST_LIMIT", 6)),
                   first_pass_tokens=int(env.get("PC_FAST_FIRST_PASS", 0)),
                   classify_threads=int(env.get("PC_FAST_THREADS", 0)),
                   precision=env.get("PC_FAST_PRECISION", "nf4").strip() or "nf4",
                   persistent_cache_path=env.get("PC_FAST_CACHE") or None,
                   carry_media=env.get("PC_FAST_CARRY", "1").strip() != "0",
                   host_dispatch=env.get("PC_FAST_HOST_DISPATCH", "0").strip() == "1",
                   router=RouterConfig(mode=env.get("PC_FAST_ROUTER", "off"), calibration=calibration))


def _first_host(row):
    """Host of the first media URL a row will fetch (designs before thumbnail). A scheduling hint only: None when
    it cannot be read, and such a row is never held back."""
    try:
        for url in (*str(row.get("designs", "")).split("|"), str(row.get("thumbnail", ""))):
            if url.strip():
                return (urlsplit(url.strip()).hostname or "").lower() or None
    except (AttributeError, ValueError):
        pass
    return None


class HostAwareOrder:
    """Dispatch order for media loaders (opt-in ``FastConfig.host_dispatch``).

    Production 816-row v18 job (MEASURED, section 19): 69 consecutive rows on one host timed out; with 12 loaders
    and a 4-per-host gate, all 12 loaders took those rows in input order, 8 of them only to wait at the gate, and for
    ~160 s no row of any other host completed (1,978 thread-seconds of gate wait). Here a row whose first host
    already has ``cap`` rows loading is set aside (in order) and the next row is offered instead; set-aside rows are
    taken first as soon as their host frees up. Every row is still loaded exactly once, by the same ``load_row``,
    with the same gate, retries and Recovery eligibility; only the order loaders pick rows changes, and results are
    keyed by row index. ``cap`` is above the gate's per-host limit so a single-host job keeps its gate full while
    finished downloads decode."""

    def __init__(self, indices, rows, cap):
        if type(cap) is not int or cap < 1:
            raise ValueError("Invalid host dispatch cap")
        self.cap, self._rows = cap, rows
        self._pending, self._held = deque(indices), deque()
        self._host = {}
        self.loading = Counter()
        self.stats = {"cap": cap, "held_rows": 0, "peak_held": 0}

    def host(self, index):
        if index not in self._host:
            self._host[index] = _first_host(self._rows[index])
        return self._host[index]

    def _fits(self, index):
        host = self.host(index)
        return host is None or self.loading[host] < self.cap

    def empty(self):
        return not self._pending and not self._held

    def take(self, *, force=False):
        """Next row to load, or None when every remaining row's host is saturated (``force``: never None while
        rows remain, used when nothing is loading so progress is guaranteed)."""
        for position, index in enumerate(self._held):
            if self._fits(index):
                del self._held[position]
                return index
        while self._pending:
            index = self._pending.popleft()
            if self._fits(index):
                return index
            self._held.append(index)
            self.stats["held_rows"] += 1
            self.stats["peak_held"] = max(self.stats["peak_held"], len(self._held))
        if force and self._held:
            return self._held.popleft()
        return None

    def started(self, index):
        host = self.host(index)
        if host is not None:
            self.loading[host] += 1

    def finished(self, index):
        host = self.host(index)
        if host is not None and self.loading[host] > 0:
            self.loading[host] -= 1


def _dispatch_fast(rows, indices, load_row, proxies, devices, classifier, config, fast, deadline, profile,
                   assigned=None, carry=None, telemetry=None):
    """``carry`` (optional dict, owned by the engine): media that was fetched but not classified when the previous
    window's deadline drained it. The frozen engine waits for those in-flight loads and then discards them, so the
    next window downloads them again (production 816-row v14 job, MEASURED: 513 Recovery loads for 393 rows, 84
    successful large downloads repeated). Here such rows go straight to ``ready`` in the next window instead. The
    payload is exactly what ``load_row`` returned once; only scheduling differs. Rows outside the new window are
    dropped (bounded memory) and simply load again later, as before."""
    exhausted = draining = False
    ready, futures = deque(), {}
    order = list(indices)
    if carry is not None:
        wanted = set(order)
        kept = {index: item for index, item in carry.items() if index in wanted}
        carry.clear()
        for index in order:
            if index in kept:
                ready.append((index, *kept[index]))
        order = [index for index in order if index not in kept]
    pending = iter(order)
    hosts = (HostAwareOrder(order, rows, fast.host_limit + max(1, fast.host_limit // 2))
             if fast.host_dispatch else None)
    if hosts is not None and telemetry is not None:
        telemetry["host_dispatch"] = hosts.stats
    assigned = assigned if assigned is not None else [0] * len(proxies)

    def load(index):
        with trace_span(profile, "media", row_index=index):
            return _load_media(load_row, index, rows[index])

    def classify(index, fetched, slot):
        with trace_span(profile, "worker_row", row_index=index, cuda_index=devices[slot]):
            return classifier.classify(index, rows[index], fetched, proxies[slot], cuda_index=devices[slot])

    loaders = max(config.cpu_workers, fast.media_workers)
    loading = set()  # Rows still waiting on media (network/decode/back-off). They never occupy the inference window.
    with ThreadPoolExecutor(max_workers=loaders) as cpu, ThreadPoolExecutor(max_workers=fast.threads) as gpu:
        while not exhausted or futures or ready:
            if not draining and deadline is not None and time.monotonic() >= deadline:
                draining = exhausted = True
                if carry is not None:
                    carry.update((index, (fetched, media_time)) for index, fetched, media_time in ready)
                ready.clear()
                for future, (index, slot, _) in list(futures.items()):
                    if slot is None and future.cancel():
                        del futures[future]
                        loading.discard(future)
                        if hosts is not None:
                            hosts.finished(index)
            running = sum(assigned)
            while ready and running < fast.threads:
                index, fetched, media_time = ready.popleft()
                slot = min(range(len(proxies)), key=lambda i: (assigned[i], proxies[i].pending))
                assigned[slot] += 1
                running += 1
                futures[gpu.submit(classify, index, fetched, slot)] = (index, slot, media_time)
            # Head-of-line blocking fix: a slow/failed media row no longer consumes a prefetch slot that a ready
            # row needs. Ready + inference rows are bounded by ``prefetch``; loading rows by ``loaders``.
            while (not exhausted and len(loading) < loaders
                   and (len(futures) - len(loading)) + len(ready) < fast.prefetch):
                if hosts is None:
                    index = next(pending, None)
                else:
                    index = hosts.take(force=not loading)
                    if index is None and not hosts.empty():
                        break  # Every remaining row's host is saturated: wait for a load to finish.
                if index is None:
                    exhausted = True
                else:
                    if hosts is not None:
                        hosts.started(index)
                    future = cpu.submit(load, index)
                    futures[future] = (index, None, None)
                    loading.add(future)
            if not futures:
                continue
            timeout = None if draining or deadline is None else max(0.0, deadline - time.monotonic())
            done, _ = wait(futures, timeout=timeout, return_when=FIRST_COMPLETED)
            for future in done:
                index, slot, media_time = futures.pop(future)
                loading.discard(future)
                if slot is None:
                    if hosts is not None:
                        hosts.finished(index)
                    fetched, duration = future.result()
                    if not draining:
                        ready.append((index, fetched, duration))
                    elif carry is not None:  # The drain waited for this load anyway; keep it for the next window.
                        carry[index] = (fetched, duration)
                else:
                    assigned[slot] -= 1
                    result, metrics = future.result()
                    yield result, dict(metrics, media_seconds=media_time)


class FastClassificationEngine(ClassificationEngine):
    def __init__(self, work_dir, *, load_row, config=EngineConfig(), runtime_factory=load_runtime, profile=None,
                 fast=FastConfig()):
        super().__init__(work_dir, load_row=load_row, config=config, runtime_factory=runtime_factory, profile=profile)
        self.fast = fast
        self.perf = {}
        self._carry = {"folder": None, "rows": {}}  # Media drained at a window deadline, per job folder.
        self._dispatch = {}  # Telemetry of the last window's dispatch order (opt-in host dispatch only).
        variant = {}
        if fast.router.mode == "active":
            variant["router"] = fast.router.identity
        if fast.max_new_tokens != DEFAULT_NEW_TOKENS:
            variant["max_new_tokens"] = fast.max_new_tokens
        self.decision_policy = ("router-active:" + _hash(_encode(fast.router.identity))[:16]
                                if fast.router.mode == "active" else "model-only")
        self.engine_record = {"kind": "fast", "engine_version": ENGINE_VERSION,
                              "decision_policy": self.decision_policy, "policy_version": self.policy["version"],
                              "max_new_tokens": fast.max_new_tokens, "qwen_precision": fast.precision}
        if variant:  # Only result-changing options fork the fingerprint; pure speedups stay interchangeable.
            self.signature = _hash(_encode({"base": self.signature, "variant": variant}))

    def resume(self, job_id, *, max_rows=None, max_seconds=None):
        """Refuse to continue a job whose earlier rows used a different decision policy."""
        with closing(_connection(self._folder(job_id))) as db:
            history = _metadata(db).get("engines", [])
        # Rows from a checkpoint without a record come from the frozen model-only engine.
        for record in history:
            if record.get("decision_policy", "model-only") != self.decision_policy:
                raise ValueError("Job rows were produced under a different decision policy")
            # Records without the field come from NF4-only engines (frozen V2, Fast v13).
            if record.get("qwen_precision", "nf4") != self.fast.precision:
                raise ValueError("Job rows were produced with a different Qwen precision")
        return super().resume(job_id, max_rows=max_rows, max_seconds=max_seconds)

    def _check_precision(self, worker):
        loaded = model_precision(worker)  # The signature must describe the weights that really run.
        if loaded is not None and loaded != self.fast.precision:
            raise RuntimeError("Loaded Qwen precision does not match the engine configuration")
        return worker

    def _prepare(self):
        runtime = self.runtime_factory(self.config.runtime)
        if not 1 <= len(runtime.workers) == len(runtime.devices) <= 2:
            raise RuntimeError("Runtime returned no usable worker")
        if self.candidate and any(isinstance(worker, DeferredQwen) for worker in runtime.workers):
            # Candidate prompts replace the prompt on a copy of the loaded worker: wait for it here.
            runtime = replace(runtime, workers=tuple(worker.ready() if isinstance(worker, DeferredQwen) else worker
                                                     for worker in runtime.workers))
        for worker in runtime.workers:
            if not isinstance(worker, DeferredQwen):  # A deferred worker is checked once it is loaded.
                self._check_precision(worker)
        if self.candidate:
            workers = tuple(copy(worker) for worker in runtime.workers)
            for worker in workers:
                if hasattr(worker, "system_prompt"):
                    worker.system_prompt = self.candidate.prompt
                else:
                    raise RuntimeError("Candidate requires the V2 Qwen adapter")
            runtime = replace(runtime, workers=workers)
        return runtime

    def _run(self, folder, claim, max_rows, max_seconds):
        proxies, persistent, router = [], None, None
        with claim, closing(_connection(folder)) as db:
            meta = _metadata(db)
            previous = meta["elapsed_seconds"]
            start = self._run_started = time.perf_counter()
            try:
                rows = json.loads(db.execute("SELECT input FROM job").fetchone()[0])
                done = {item[0] for item in db.execute("SELECT row_index FROM results")}
                pending = [index for index in range(len(rows)) if index not in done]
                if not pending:
                    meta["state"] = "COMPLETED"
                    self._publish(db, meta, previous, start)
                    return
                with trace_span(self.profile, "runtime_init"):
                    runtime = self._prepare()
                fast = self.fast

                def finalize(worker):
                    return upgrade_worker(self._check_precision(worker), max_new_tokens=fast.max_new_tokens,
                                          first_pass_tokens=fast.first_pass_tokens)

                workers = [StagedWorker(worker, finalize) if isinstance(worker, DeferredQwen) else finalize(worker)
                           for worker in runtime.workers]
                # Staged setup (PC_FAST_EARLY_FEATURES): media and CPU features already run while Qwen loads and is
                # verified. No row is written before every staged worker passed; a failed check fails the job.
                gate = [worker for worker in workers if isinstance(worker, StagedWorker)]
                setup_before = meta["setup_seconds"]
                assigned = [0] * len(workers)
                proxies = [BatchingQwen(worker, max_batch=fast.batch_size, max_wait=fast.batch_wait_ms / 1000,
                                        arriving=(lambda slot=slot: assigned[slot]) if fast.arrival_wait_ms else None,
                                        max_wait_arriving=fast.arrival_wait_ms / 1000)
                           for slot, worker in enumerate(workers)]
                if fast.persistent_cache_path:
                    rt = self.config.runtime
                    identity = {"models": MODEL_REVISIONS, "media": self.config.media_revision,
                                "helpers": [rt.rapidocr_device, rt.yunet_device, rt.clip_device],
                                "packages": _package_versions()}
                    persistent = PersistentFeatureCache(fast.persistent_cache_path, identity)
                router = Router(fast.router)
                classifier = FastClassifierV2(
                    runtime.helpers, persistent=persistent, router=router,
                    feature_cache_size=self.config.feature_cache_size,
                    classification_cache_size=self.config.classification_cache_size,
                    profile=self.profile, candidate=self.candidate)
                engines = meta.get("engines", [])
                if self.engine_record not in engines:
                    engines = engines + [self.engine_record]  # Mixed history stays visible, never silent.
                meta.update(state="RUNNING", devices=list(runtime.devices), fallback=runtime.fallback, engines=engines,
                            setup_seconds=meta["setup_seconds"] + time.perf_counter() - start)
                self._publish(db, meta, previous, start)
                deadline = None if max_seconds is None else time.monotonic() + max_seconds
                carry = None
                if fast.carry_media:
                    if self._carry["folder"] != str(folder):
                        self._carry = {"folder": str(folder), "rows": {}}
                    carry = self._carry["rows"]
                self._dispatch = {}
                stream = _dispatch_fast(rows, pending[:max_rows], self.load_row, proxies, runtime.devices, classifier,
                                        self.config, fast, deadline, self.profile, assigned, carry, self._dispatch)
                with closing(stream):
                    for result, metrics in stream:
                        if gate:
                            for worker in gate:
                                worker.wait_ready()
                            ready_at = max(worker.deferred.ready_at or time.perf_counter() for worker in gate)
                            # Setup lasts until Qwen is usable, not until the helpers were (never hide it).
                            meta["setup_seconds"] = setup_before + max(0.0, min(ready_at, time.perf_counter())
                                                                       - start)
                            gate = []
                        with trace_span(self.profile, "checkpoint", row_index=result["row_index"]), db:
                            db.execute("INSERT INTO results VALUES (?, ?, ?, ?, ?, ?)", (
                                result["row_index"], result["classification"], _encode(result),
                                metrics["media_seconds"], metrics["features_seconds"], metrics["inference_seconds"],
                            ))
                            self._update_elapsed(meta, previous, start)
                            _save_metadata(db, meta)
                processed = db.execute("SELECT COUNT(*) FROM results").fetchone()[0]
                meta["state"] = "COMPLETED" if processed == len(rows) else "INTERRUPTED"
            except Exception as exc:
                if self.profile is not None:
                    self.profile.record_engine_error(exc)
                meta["last_error"] = "RUNTIME_START_FAILED" if meta["state"] == "STARTING" else "ENGINE_ERROR"
                meta["state"] = "FAILED"
            finally:
                self._finish(folder, proxies, persistent, router)
            self._publish(db, meta, previous, start)

    def _finish(self, folder, proxies, persistent, router):
        for proxy in proxies:
            proxy.close()
        self.perf = {
            "batching": [dict(proxy.stats) for proxy in proxies],
            "feature_cache": persistent.stats() if persistent else None,
            "router": dict(router.counts) if router else None,
            "carried_rows": len(self._carry["rows"]),
        }
        if self._dispatch:
            self.perf["dispatch"] = dict(self._dispatch)
        busy = sum(proxy.stats["gpu_seconds"] for proxy in proxies)
        wall = time.perf_counter() - getattr(self, "_run_started", time.perf_counter())
        # Run window includes model setup; idle = time the Qwen GPU was not generating (media/feature waiting).
        self.perf.update(run_seconds_incl_setup=round(wall, 3), qwen_gpu_busy_seconds=round(busy, 3),
                         qwen_gpu_idle_seconds=round(max(0.0, wall - busy), 3))
        samples = list(router.samples) if router else []
        if persistent:
            persistent.close()
        try:  # Telemetry is best effort and lives beside, never inside, the checkpoint.
            (folder / "perf.json").write_text(json.dumps(self.perf, sort_keys=True), encoding="utf-8")
            if samples:
                (folder / "router_shadow.jsonl").write_text(
                    "\n".join(json.dumps(item, sort_keys=True) for item in samples), encoding="utf-8")
        except OSError:
            pass


def model_precision(worker):
    """``nf4`` / ``fp16`` / ``bf16`` for a loaded Qwen adapter; None when unknown (test fakes, other adapters)."""
    model = getattr(worker, "model", None)
    if model is None:
        return None
    if getattr(model, "is_loaded_in_4bit", False):
        return "nf4"
    return {"torch.float16": "fp16", "torch.bfloat16": "bf16"}.get(str(getattr(model, "dtype", "")))


def make_engine(work_dir, *, load_row, config=EngineConfig(), runtime_factory=load_runtime, profile=None,
                kind=None, fast=None):
    """Select the engine. ``v2`` (default) is the frozen original; ``fast`` is this module's opt-in engine."""
    kind = kind or os.environ.get("PC_ENGINE", "v2").strip() or "v2"
    if kind == "v2":
        return ClassificationEngine(work_dir, load_row=load_row, config=config, runtime_factory=runtime_factory,
                                    profile=profile)
    if kind == "fast":
        fast = fast or FastConfig.from_env()
        if fast.persistent_cache_path is None:  # Survives the per-window engine restarts of a background job.
            fast = replace(fast, persistent_cache_path=str(Path(work_dir) / "features.sqlite3"))
        if fast.precision != "nf4" and runtime_factory is load_runtime:
            from .setup import load_runtime_parallel

            runtime_factory = partial(load_runtime_parallel, precision=fast.precision)
        return FastClassificationEngine(work_dir, load_row=load_row, config=config, runtime_factory=runtime_factory,
                                        profile=profile, fast=fast)
    raise ValueError("Unknown engine kind")
