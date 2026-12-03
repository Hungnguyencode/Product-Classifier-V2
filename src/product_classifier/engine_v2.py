"""Local V2 job API, bounded CPU/GPU dispatch and transactional checkpoints."""

import hashlib
import json
import os
import re
import sqlite3
import time
from collections import deque
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from contextlib import closing
from copy import copy
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from threading import Thread
from uuid import uuid4

from .classifier_v2 import ClassifierV2
from .config import SOURCE_FIELDS
from .policy_v2 import POLICY_VERSION, PROMPT_SHA256
from .quality_v21 import CANDIDATES
from .profile_v2 import trace_span
from .runtime_v2 import MODEL_REVISIONS, RuntimeConfig, load_runtime

ACTIVE = {"STARTING", "RUNNING"}
SCHEMA_VERSION = 1


@dataclass(frozen=True)
class EngineConfig:
    runtime: RuntimeConfig = field(default_factory=RuntimeConfig)
    cpu_workers: int = 4
    max_in_flight: int = 8
    feature_cache_size: int = 256
    classification_cache_size: int = 256
    media_revision: str = ""
    candidate: str | None = None

    def __post_init__(self):
        if self.candidate is not None and (not isinstance(self.candidate, str) or self.candidate not in CANDIDATES):
            raise ValueError("Unknown V2.1 research candidate")
        if any(type(value) is not int or value < 1 for value in (self.cpu_workers, self.max_in_flight)):
            raise ValueError("Worker and in-flight bounds must be positive integers")
        if any(type(value) is not int or value < 0 for value in
               (self.feature_cache_size, self.classification_cache_size)):
            raise ValueError("Cache sizes must be non-negative integers")


def _encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _hash(text):
    return hashlib.sha256(text.encode()).hexdigest()


def _lease(path):
    """Use an OS lock so a crashed process cannot leave a permanent writer claim."""
    handle = path.open("a+b")
    try:
        if os.name == "nt":
            import msvcrt

            if handle.tell() == 0:
                handle.write(b"\0")
                handle.flush()
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        handle.close()
        return None
    return handle


def _connection(folder):
    return sqlite3.connect(folder / "job.sqlite3", timeout=10)


def _metadata(db):
    return json.loads(db.execute("SELECT meta FROM job").fetchone()[0])


def _save_metadata(db, meta):
    db.execute("UPDATE job SET meta = ?", (_encode(meta),))


def _load_media(load_row, index, row):
    tick = time.perf_counter()
    try:
        fetched = load_row(index, dict(row))
    except Exception:
        fetched = {"artworks": [], "errors": ["MEDIA_LOAD_ERROR"]}
    return fetched, time.perf_counter() - tick


def _dispatch(rows, indices, load_row, runtime, classifier, config, deadline=None, profile=None, stop=None):
    """Keep at most max_in_flight rows across CPU, ready and GPU stages."""
    pending = iter(indices)
    exhausted = False
    ready = deque()
    free = deque(runtime.workers)
    futures = {}
    draining = False

    def load(index, submitted):
        profile.mark("media_queue", submitted, time.perf_counter_ns(), row_index=index)
        with profile.span("media", row_index=index):
            fetched, duration = _load_media(load_row, index, rows[index])
        return fetched, duration, time.perf_counter_ns()

    def classify(index, fetched, worker, media_done, submitted):
        device = worker_devices[id(worker)]
        fields = {"row_index": index, "cuda_index": device}
        profile.mark("ready_wait", media_done, submitted, **fields)
        profile.mark("worker_queue", submitted, time.perf_counter_ns(), **fields)
        with profile.span("worker_row", **fields):
            return classifier.classify(index, rows[index], fetched, worker, cuda_index=device)

    worker_devices = {id(worker): device for worker, device in zip(runtime.workers, runtime.devices)}
    with ThreadPoolExecutor(max_workers=config.cpu_workers) as cpu, ThreadPoolExecutor(
        max_workers=len(runtime.workers),
    ) as gpu:
        while not exhausted or futures or ready:
            if not draining and ((deadline is not None and time.monotonic() >= deadline)
                                 or (stop is not None and stop())):
                draining = exhausted = True
                ready.clear()
                for future, (_, worker, _) in list(futures.items()):
                    if worker is None and future.cancel():
                        del futures[future]
            while ready and free:
                worker = free.popleft()
                index, fetched, media_time, media_done = ready.popleft()
                if profile is None:
                    future = gpu.submit(classifier.classify, index, rows[index], fetched, worker)
                else:
                    future = gpu.submit(classify, index, fetched, worker, media_done, time.perf_counter_ns())
                futures[future] = (index, worker, media_time)
            while not exhausted and len(futures) + len(ready) < config.max_in_flight:
                index = next(pending, None)
                if index is None:
                    exhausted = True
                else:
                    if profile is None:
                        future = cpu.submit(_load_media, load_row, index, rows[index])
                    else:
                        future = cpu.submit(load, index, time.perf_counter_ns())
                    futures[future] = (index, None, None)
            if not futures:
                continue
            timeout = None if draining or deadline is None else max(0.0, deadline - time.monotonic())
            if not draining and stop is not None:
                timeout = 1.0 if timeout is None else min(1.0, timeout)
            done, _ = wait(futures, timeout=timeout, return_when=FIRST_COMPLETED)
            for future in done:
                index, worker, media_time = futures.pop(future)
                if worker is None:
                    fetched, duration, *finished = future.result()
                    if not draining:
                        ready.append((index, fetched, duration, finished[0] if finished else None))
                else:
                    free.append(worker)
                    result, metrics = future.result()
                    yield result, dict(metrics, media_seconds=media_time)


class ClassificationEngine:
    def __init__(self, work_dir, *, load_row, config=EngineConfig(), runtime_factory=load_runtime, profile=None, stop=None, on_commit=None):
        self.root = Path(work_dir)
        self.load_row = load_row
        self.config = config
        self.runtime_factory = runtime_factory
        self.profile = profile
        self.stop = stop
        self.on_commit = on_commit
        self.candidate = CANDIDATES[config.candidate] if config.candidate else None
        settings = asdict(config)
        del settings["runtime"]["model_dir"]  # Only pin identities affect semantics.
        del settings["candidate"]  # Preserve the exact V2 checkpoint fingerprint.
        self.policy = self.candidate.identity if self.candidate else {"version": POLICY_VERSION, "prompt": PROMPT_SHA256}
        if self.candidate:
            settings["candidate"] = self.policy
        self.signature = _hash(_encode({
            "schema": SCHEMA_VERSION, "policy": self.policy["version"], "prompt": self.policy["prompt"],
            "models": MODEL_REVISIONS, "settings": settings,
        }))

    def _folder(self, job_id):
        if not isinstance(job_id, str) or not re.fullmatch(r"[0-9a-f]{32}", job_id):
            raise ValueError("Invalid job ID")
        folder = self.root / job_id
        if not (folder / "job.sqlite3").is_file():
            raise FileNotFoundError("Unknown classification job")
        return folder

    @staticmethod
    def _budget(max_rows, max_seconds):
        if max_rows is not None and (type(max_rows) is not int or max_rows < 1):
            raise ValueError("max_rows must be a positive integer")
        if max_seconds is not None and (type(max_seconds) is not int or max_seconds < 1):
            raise ValueError("max_seconds must be a positive integer")

    def start(self, rows, *, max_rows=None, max_seconds=None):
        self._budget(max_rows, max_seconds)
        copies = []
        for row in rows:
            if not isinstance(row, dict) or any(not isinstance(row.get(k), str) for k in SOURCE_FIELDS):
                raise ValueError("Expected six validated string fields per row")
            copies.append({key: row[key] for key in SOURCE_FIELDS})
        if not copies:
            raise ValueError("At least one validated row is required")
        job_id = uuid4().hex
        folder = self.root / job_id
        folder.mkdir(parents=True, exist_ok=False)
        stored = _encode(copies)
        meta = {
            "schema_version": SCHEMA_VERSION, "job_id": job_id, "row_count": len(copies),
            "state": "STARTING", "input_sha256": _hash(stored), "engine_signature": self.signature,
            "policy_version": self.policy["version"], "prompt_sha256": self.policy["prompt"], "models": MODEL_REVISIONS,
            "devices": [], "fallback": None, "last_error": None, "setup_seconds": 0.0,
            "elapsed_seconds": 0.0, "_updated_at": time.time(),
        }
        with closing(_connection(folder)) as db, db:
            db.executescript("""
                CREATE TABLE job (input TEXT NOT NULL, meta TEXT NOT NULL);
                CREATE TABLE results (
                    row_index INTEGER PRIMARY KEY, classification TEXT, payload TEXT NOT NULL,
                    media_seconds REAL NOT NULL, features_seconds REAL NOT NULL, inference_seconds REAL NOT NULL
                );
            """)
            db.execute("INSERT INTO job VALUES (?, ?)", (stored, _encode(meta)))
        return self.resume(job_id, max_rows=max_rows, max_seconds=max_seconds)

    def resume(self, job_id, *, max_rows=None, max_seconds=None):
        self._budget(max_rows, max_seconds)
        folder = self._folder(job_id)
        claim = _lease(folder / "writer.lock")
        if claim is None:
            raise RuntimeError("A worker already owns this job")
        try:
            with closing(_connection(folder)) as db, db:
                meta = _metadata(db)
                stored = db.execute("SELECT input FROM job").fetchone()[0]
                if (meta["engine_signature"] != self.signature or meta["input_sha256"] != _hash(stored)
                        or meta["row_count"] != len(json.loads(stored))):
                    raise ValueError("Job input or engine fingerprint changed")
                if meta["state"] == "COMPLETED":
                    claim.close()
                    return job_id
                meta.update(state="STARTING", devices=[], fallback=None, last_error=None, _updated_at=time.time())
                _save_metadata(db, meta)
            Thread(target=self._run, args=(folder, claim, max_rows, max_seconds),
                   name=f"v2-{job_id[:8]}", daemon=True).start()
        except BaseException:
            claim.close()
            raise
        return job_id

    def _run(self, folder, claim, max_rows, max_seconds):
        with claim, closing(_connection(folder)) as db:
            meta = _metadata(db)
            previous = meta["elapsed_seconds"]
            start = time.perf_counter()
            try:
                rows = json.loads(db.execute("SELECT input FROM job").fetchone()[0])
                done = {item[0] for item in db.execute("SELECT row_index FROM results")}
                pending = [index for index in range(len(rows)) if index not in done]
                if not pending:
                    meta["state"] = "COMPLETED"
                    self._publish(db, meta, previous, start)
                    return
                if self.stop is not None and self.stop():
                    meta["state"] = "INTERRUPTED"
                    self._publish(db, meta, previous, start)
                    return
                with trace_span(self.profile, "runtime_init"):
                    runtime = self.runtime_factory(self.config.runtime)
                if not 1 <= len(runtime.workers) == len(runtime.devices) <= 2:
                    raise RuntimeError("Runtime returned no usable worker")
                if self.candidate:
                    workers = tuple(copy(worker) for worker in runtime.workers)
                    for worker in workers:
                        if hasattr(worker, "system_prompt"):
                            worker.system_prompt = self.candidate.prompt
                        else:
                            raise RuntimeError("Candidate requires the V2 Qwen adapter")
                    runtime = replace(runtime, workers=workers)
                classifier = ClassifierV2(runtime.helpers, feature_cache_size=self.config.feature_cache_size,
                                          classification_cache_size=self.config.classification_cache_size,
                                          profile=self.profile, candidate=self.candidate)
                meta.update(state="RUNNING", devices=list(runtime.devices), fallback=runtime.fallback,
                            setup_seconds=meta["setup_seconds"] + time.perf_counter() - start)
                self._publish(db, meta, previous, start)
                deadline = None if max_seconds is None else time.monotonic() + max_seconds
                for result, metrics in _dispatch(rows, pending[:max_rows], self.load_row, runtime, classifier,
                                                 self.config, deadline, self.profile, self.stop):
                    with trace_span(self.profile, "checkpoint", row_index=result["row_index"]), db:
                        db.execute("INSERT INTO results VALUES (?, ?, ?, ?, ?, ?)", (
                            result["row_index"], result["classification"], _encode(result),
                            metrics["media_seconds"], metrics["features_seconds"], metrics["inference_seconds"],
                        ))
                        self._update_elapsed(meta, previous, start)
                        _save_metadata(db, meta)
                    if self.on_commit is not None:
                        self.on_commit(folder / "job.sqlite3", result)
                processed = db.execute("SELECT COUNT(*) FROM results").fetchone()[0]
                meta["state"] = "COMPLETED" if processed == len(rows) else "INTERRUPTED"
            except Exception as exc:
                if self.profile is not None:
                    self.profile.record_engine_error(exc)
                meta["last_error"] = "RUNTIME_START_FAILED" if meta["state"] == "STARTING" else "ENGINE_ERROR"
                meta["state"] = "FAILED"
            self._publish(db, meta, previous, start)

    @staticmethod
    def _update_elapsed(meta, previous, start):
        meta.update(elapsed_seconds=previous + time.perf_counter() - start, _updated_at=time.time())

    @classmethod
    def _publish(cls, db, meta, previous, start):
        cls._update_elapsed(meta, previous, start)
        with db:
            _save_metadata(db, meta)

    def status(self, job_id):
        folder = self._folder(job_id)
        with closing(_connection(folder)) as db:
            db.execute("BEGIN")
            meta = _metadata(db)
            counts = {"PER": 0, "FIX": 0, "failed": 0}
            for label, total in db.execute("SELECT classification, COUNT(*) FROM results GROUP BY classification"):
                counts[label or "failed"] = total
            timing = db.execute("SELECT SUM(media_seconds), SUM(features_seconds), SUM(inference_seconds) FROM results").fetchone()
        updated = meta.pop("_updated_at")
        if meta["state"] in ACTIVE:
            probe = _lease(folder / "writer.lock")
            if probe is None:
                meta["elapsed_seconds"] += max(0.0, time.time() - updated)
            else:
                probe.close()
                # A final commit may have occurred after the read transaction.
                with closing(_connection(folder)) as db:
                    if _metadata(db)["state"] not in ACTIVE:
                        return self.status(job_id)
                meta["state"] = "INTERRUPTED"
        processed = sum(counts.values())
        return dict(meta, processed=processed, pending=meta["row_count"] - processed, counts=counts,
                    timings=dict(zip(("media_seconds", "features_seconds", "inference_seconds"),
                                     (item or 0.0 for item in timing))))

    def results(self, job_id):
        with closing(_connection(self._folder(job_id))) as db:
            return [json.loads(payload) for (payload,) in db.execute("SELECT payload FROM results ORDER BY row_index")]
