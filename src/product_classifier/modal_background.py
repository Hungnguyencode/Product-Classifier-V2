"""Durable C05 jobs on one T4 with independent checkpoint and GPU lifetimes."""

import json
import math
import re
import sqlite3
import tempfile
import time
from collections import Counter
from contextlib import closing
from pathlib import Path

from .engine_v2 import ACTIVE, ClassificationEngine, _encode
from .io import export_results
from .linux_worker import bounded_read, validate_attempt
from .modal_backend import TARGET, attempt_key
from .production import INPUT_LIMIT
from .production_artifacts import ARTIFACT_LIMIT, engine_config, inspect_checkpoint, publish, read_artifact
from .production_recovery import RecoveryMedia, needs_media_recovery
from .production_worker import prepare_runtime
from .remote_artifacts import counts, json_bytes, sha256
from .runtime_v2 import load_runtime

JOB_SECONDS = 8 * 3600
CALL_SECONDS = JOB_SECONDS + 300
CHECKPOINT_SECONDS = 60
WINDOW_SECONDS = 120
WINDOW_ROWS = 256
AUTH_CHECK_SECONDS = 120
MAX_EXECUTIONS = 4
EXPORT_NAMES = ("Personalized.csv", "Fixed.csv", "Failed.csv", "Combined.csv", "Combined.xlsx")


def _write(path, data):
    staging = path.with_suffix(".tmp")
    staging.write_bytes(data)
    staging.replace(path)


def _read(path):
    return json.loads(bounded_read(path, INPUT_LIMIT))


def _metadata(db):
    return json.loads(db.execute("SELECT meta FROM job").fetchone()[0])


def _backup(source, target):
    with closing(sqlite3.connect(source)) as db, closing(sqlite3.connect(target)) as out:
        db.backup(out)
        meta = _metadata(out)
        count = out.execute("SELECT COUNT(*) FROM results").fetchone()[0]
        meta["state"] = "COMPLETED" if count == meta["row_count"] else "INTERRUPTED"
        with out:
            out.execute("UPDATE job SET meta=?", (_encode(meta),))
    return meta


def merge_recovered(initial, recovered, mapping, output):
    """Replace only verified original technical failures with successful V2 retries."""
    _backup(initial, output)
    with closing(sqlite3.connect(output)) as out, closing(sqlite3.connect(recovered)) as retry, out:
        original_count = _metadata(out)["row_count"]
        if (len(mapping) != _metadata(retry)["row_count"] or len(set(mapping)) != len(mapping)
                or any(type(i) is not int or not 0 <= i < original_count for i in mapping)):
            raise ValueError("Invalid Recovery source mapping")
        for index, label, data, media, helper, infer in retry.execute("SELECT * FROM results"):
            if not 0 <= index < len(mapping):
                raise ValueError("Recovery row is outside the frozen selection")
            original = mapping[index]
            if label is None:
                if "NO_VALID_INFERENCE" in json.loads(data)["errors"]:
                    print(f"RECOVERY_INFERENCE row_index={original} code=NO_VALID_INFERENCE", flush=True)
                continue
            payload = json.loads(data)
            payload["row_index"] = original
            previous = out.execute("SELECT payload FROM results WHERE row_index=?", (original,)).fetchone()
            if previous is None or not needs_media_recovery(json.loads(previous[0])):
                raise ValueError("Recovery cannot overwrite an original successful product")
            out.execute("UPDATE results SET classification=?,payload=?,media_seconds=?,features_seconds=?,"
                        "inference_seconds=? WHERE row_index=? AND classification IS NULL",
                        (label, _encode(payload), media, helper, infer, original))
        original_meta, retry_meta = _metadata(out), _metadata(retry)
        for key in ("elapsed_seconds", "setup_seconds"):
            original_meta[key] += retry_meta[key]
        out.execute("UPDATE job SET meta=?", (_encode(original_meta),))


class Run:
    def __init__(self, folder, job, data, work, *, jobs, cache, ledger, config, check_scope, max_seconds):
        self.folder, self.job, self.input, self.work = folder, job, json.loads(data), work
        self.jobs, self.cache, self.ledger, self.check_scope = jobs, cache, ledger, check_scope
        if type(max_seconds) is not int or not 1 <= max_seconds <= JOB_SECONDS:
            raise ValueError("Invalid background compute ceiling")
        self.max_seconds = max_seconds
        self.key, self.rows = attempt_key(job), self.input["rows"]
        self.base = folder.parent / "background"
        self.state_path = self.base / "state.json"
        self.identity = {key: job[key] for key in ("input_sha256", "bundle_sha256", "modal_connection")}
        self.state = _read(self.state_path) if self.state_path.exists() else {
            **self.identity, "attempt": job["attempt"], "executions": 0, "eligible": [],
            "spent": 0, "started": time.time(), "max_seconds": max_seconds,
        }
        self.hosts = config.media_hosts
        self.media = RecoveryMedia(self.hosts)
        self.retry_media = None
        self.last_commit = self.last_check = self.last_control = 0
        self.stop_reason = self.runtime = None

    def save(self):
        _write(self.state_path, json_bytes(self.state))
        self.jobs.commit()

    def accept(self):
        state, job = self.state, self.job
        if any(state[key] != value for key, value in self.identity.items()):
            raise ValueError("Background binding or input has changed")
        state["max_seconds"] = min(state["max_seconds"], self.max_seconds)
        parent = job.get("resume_from")
        if job["attempt"] != state["attempt"]:
            previous = self.folder.parent / f"a{state['attempt']}"
            archive = previous / "result.zip"
            if (not parent or parent["attempt"] != state["attempt"]
                    or sha256(bounded_read(archive, ARTIFACT_LIMIT)) != parent["archive_sha256"]):
                raise ValueError("Background Resume requires the latest verified parent")
            summary, _, _ = read_artifact(archive, _read(previous / "attempt.json"), self.rows)
            if (summary["outcome"] != "PARTIAL" or any(summary[name] != parent[name]
                    for name in ("checkpoint_sha256", "engine_job_id", "runtime"))
                    or summary["checkpoint_sha256"] != state["normal"]["sha256"]):
                raise ValueError("Background parent identity does not match")
            if parent["runtime"] == {"initialized": False} and (
                    summary["processed"] != 0 or state.get("runtime") is not None):
                raise ValueError("An uninitialized runtime requires an empty checkpoint")
            state.update(attempt=job["attempt"], executions=0, started=time.time(),
                         base_count=state["normal"]["processed"])
        state["executions"] += 1
        self.save()

    def checkpoint(self, source, phase, job, rows, *, force=False):
        if not force and time.monotonic() - self.last_commit < CHECKPOINT_SECONDS:
            return
        slot = 1 - self.state.get(phase, {}).get("slot", 1)
        target = self.work / f"{phase}-snapshot.sqlite3"
        meta = _backup(source, target)
        outcome = "COMPLETED" if meta["state"] == "COMPLETED" else "PARTIAL"
        _, records = inspect_checkpoint(target, job, rows, outcome)
        payload = bounded_read(target, ARTIFACT_LIMIT)
        _write(self.base / f"{phase}-{slot}.sqlite3", payload)
        self.state[phase] = {"slot": slot, "sha256": sha256(payload), "processed": len(records),
                             "outcome": outcome, "counts": counts(records)}
        if phase == "normal":
            available = self.media.eligible.copy()
            self.state["eligible"] = sorted((set(self.state["eligible"]) | set(available))
                                            & {r["row_index"] for r in records if needs_media_recovery(r)})
            sources = self.state.setdefault("recovery_sources", {})
            large = self.state.setdefault("large_recovery_sources", {})
            oversized = self.media.oversized.copy()
            for index in self.state["eligible"]:
                if index in available:
                    sources[str(index)] = available[index]
                if index in oversized:
                    large[str(index)] = oversized[index]
        self.save()
        self.last_commit = time.monotonic()
        self.ledger.put(f"bg-progress:{self.key}", {
            "phase": phase, "processed": self.state["normal"]["processed"],
            "counts": self.state["normal"]["counts"], "attempt": self.job["attempt"],
            "input_sha256": self.job["input_sha256"],
            "recovery_processed": self.state.get("retry", {}).get("processed", 0),
        })

    def restore(self, phase, job, rows, engine=None):
        pointer = self.state.get(phase)
        if not pointer:
            return None
        if pointer["slot"] not in (0, 1):
            raise ValueError("Invalid background checkpoint slot")
        payload = bounded_read(self.base / f"{phase}-{pointer['slot']}.sqlite3", ARTIFACT_LIMIT)
        if sha256(payload) != pointer["sha256"]:
            raise ValueError("Background checkpoint checksum mismatch")
        copy = self.work / f"{phase}-restore.sqlite3"
        copy.write_bytes(payload)
        engine_id, _ = inspect_checkpoint(copy, job, rows, pointer["outcome"])
        if engine is not None:
            folder = engine.root / engine_id
            folder.mkdir(parents=True)
            copy.replace(folder / "job.sqlite3")
        return engine_id, copy

    def should_stop(self):
        if self.stop_reason:
            return True
        now = time.time()
        elapsed = now - self.state["started"]
        if now >= self.job["modal_authorization_expires_at"]:
            self.stop_reason = "AUTHORIZATION_ENDED"
        elif self.state["spent"] + elapsed >= self.state["max_seconds"] or self.state["executions"] > MAX_EXECUTIONS:
            self.stop_reason = "COMPUTE_LIMIT"
        elif not self.job["modal_auto_resume"] and elapsed >= self.job["max_seconds"]:
            self.stop_reason = "MANUAL_BATCH"
        elif now - self.last_control >= 5:
            self.last_control = now
            if self.ledger.get(f"bg-pause:{self.key}") == self.job["input_sha256"]:
                self.stop_reason = "SAFE_PAUSE"
        if not self.stop_reason and now - self.last_check >= AUTH_CHECK_SECONDS:
            self.last_check = now
            for delay in (1, 2, 0):
                try:
                    if not self.check_scope():
                        self.stop_reason = "AUTHORIZATION_ENDED"
                    break
                except Exception:
                    if not delay:
                        self.stop_reason = "SCOPE_UNAVAILABLE"
                    else:
                        time.sleep(delay)
        return self.stop_reason is not None

    def load_models(self, config):
        if self.should_stop():
            raise RuntimeError("Background execution was paused before model setup")
        if self.runtime is None:
            started = time.perf_counter()
            job = self.job
            if job.get("resume_runtime") == {"initialized": False}:
                # The parent sentinel remains part of the verified checkpoint identity.
                job = dict(job, resume_runtime=self.state.get("runtime"))
            deps = prepare_runtime(self.work, job, helper_cache=self.cache / "helpers", verify_hf_cache=True)
            runtime = dict(deps, torch=str(deps["torch"]))
            if self.state.get("runtime") not in (None, runtime):
                raise ValueError("Background worker runtime has changed")
            self.state["runtime"] = runtime
            self.runtime = load_runtime(config)
            self.state["model_initialization_seconds"] = (self.state.get("model_initialization_seconds", 0)
                                                           + time.perf_counter() - started)
        return self.runtime

    def process(self, phase, job, rows):
        pointer = self.state.get(phase, {})
        if pointer and (pointer["outcome"] == "COMPLETED" or self.should_stop()):
            return self.restore(phase, job, rows)[1]
        media = self.retry_media if phase == "retry" else self.media
        engine = ClassificationEngine(self.work / phase, load_row=media.load_row,
                                      config=engine_config(job, self.work / "models"),
                                      runtime_factory=self.load_models)
        restored = self.restore(phase, job, rows, engine)
        engine_id = restored[0] if restored else None
        while True:
            pointer = self.state.get(phase, {})
            before = pointer.get("processed", 0)
            remaining = len(rows) - before
            if job["max_rows"] is not None and phase == "normal":
                remaining = min(remaining, job["max_rows"] - before + self.state.get("base_count", 0))
            stopped = self.should_stop()
            if pointer and (remaining <= 0 or stopped):
                break
            now = time.time()
            wall_remaining = self.state["max_seconds"] - self.state["spent"] - (now - self.state["started"])
            scope_remaining = self.job["modal_authorization_expires_at"] - now
            manual_remaining = (self.job["max_seconds"] - (now - self.state["started"])
                                if not self.job["modal_auto_resume"] else WINDOW_SECONDS)
            budget = {"max_rows": min(WINDOW_ROWS, remaining),
                      "max_seconds": max(1, int(min(WINDOW_SECONDS, wall_remaining, scope_remaining,
                                                    manual_remaining)))}
            engine_id = engine.resume(engine_id, **budget) if engine_id else engine.start(rows, **budget)
            source = engine.root / engine_id / "job.sqlite3"
            checkpoint_error = None
            while (status := engine.status(engine_id))["state"] in ACTIVE:
                if checkpoint_error is None and status["processed"] > self.state.get(phase, {}).get("processed", 0):
                    try:
                        self.checkpoint(source, phase, job, rows)
                    except Exception as exc:
                        checkpoint_error = exc
                time.sleep(0.1)
            if checkpoint_error is not None:
                raise checkpoint_error
            if status["state"] not in ("COMPLETED", "INTERRUPTED") and not (self.stop_reason and before == 0):
                if self.state["executions"] < MAX_EXECUTIONS or not self.state.get(phase):
                    raise RuntimeError("Worker stopped without a verified checkpoint")
                self.stop_reason = "ENGINE_INTERRUPTED"
                break
            self.checkpoint(source, phase, job, rows, force=True)
            if status["processed"] == before and not self.should_stop():
                self.stop_reason = "NO_PROGRESS"
                break
        return self.restore(phase, job, rows)[1]

    def run(self):
        state, job = self.state, self.job
        publication = state.get("publication", {})
        if publication.get("attempt") == job["attempt"]:
            if (any(state[name] != value for name, value in self.identity.items())
                    or sha256(bounded_read(self.folder / "result.zip", ARTIFACT_LIMIT)) != publication["sha256"]):
                raise ValueError("Background publication changed")
            return publication["sha256"]
        self.accept()
        initial = self.process("normal", job, self.rows)
        outcome = state["normal"]["outcome"]
        final, pending = initial, False
        if outcome == "COMPLETED" and state["eligible"]:
            indices = state["eligible"]
            initial_id, originals = inspect_checkpoint(initial, job, self.rows, outcome)
            if (indices != sorted(set(indices)) or any(not 0 <= i < len(originals)
                    or not needs_media_recovery(originals[i]) for i in indices)):
                raise ValueError("Invalid frozen Recovery selection")
            # Target known oversized sources before less specific transport retries.
            weight = Counter(self.rows[i].get("provider", "") for i in indices)
            large = state.get("large_recovery_sources", {})
            order = sorted(indices, key=lambda i: (not large.get(str(i)), -weight[self.rows[i].get("provider", "")], i))
            retry_rows = [self.rows[i] for i in order]
            retry_job = dict(job, row_count=len(order), max_rows=None,
                             input_sha256=sha256(json_bytes([job["input_sha256"], order])))
            if not (first := self.base / "initial.zip").exists():
                publish(first, job, checkpoint=initial.read_bytes(), records=originals, outcome=outcome,
                        engine_job_id=initial_id, runtime=state["runtime"])
                self.jobs.commit()
            if not self.should_stop():
                self.retry_media = RecoveryMedia(self.hosts,
                    retry_sources=[self.state["recovery_sources"][str(i)] for i in order],
                    large_sources=[large.get(str(i), ()) for i in order],
                    source_indices=order)
                retry = self.process("retry", retry_job, retry_rows)
                if state["retry"]["outcome"] == "COMPLETED":
                    final = self.work / "merged.sqlite3"
                    merge_recovered(initial, retry, order, final)
            pending = final == initial
        public_outcome = "PARTIAL" if pending else outcome
        engine_id, records = inspect_checkpoint(final, job, self.rows, outcome)
        with closing(sqlite3.connect(final)) as db:
            meta = _metadata(db)
        result_counts = counts(records)
        recovered = state["normal"]["counts"]["failed"] - result_counts["failed"]
        output = self.work / "result.zip"
        runtime = state.get("runtime") or job.get("resume_runtime") or {"initialized": False}
        publish(output, job, checkpoint=final.read_bytes(), records=records, outcome=public_outcome,
                engine_job_id=engine_id, runtime=runtime, devices=meta["devices"], fallback=meta["fallback"],
                elapsed_seconds=meta["elapsed_seconds"], setup_seconds=meta["setup_seconds"],
                recovery_pending=pending, recovery_processed=state.get("retry", {}).get("processed", 0),
                recovery_indices=state["eligible"] if recovered else [],
                initial_artifact_sha256=(sha256(bounded_read(self.base / "initial.zip", ARTIFACT_LIMIT))
                                         if (self.base / "initial.zip").is_file() else None),
                recovered=recovered, stop_reason=self.stop_reason, worker_started_at=state["started"],
                worker_wall_seconds=state["spent"] + max(0, time.time() - state["started"]),
                model_initialization_seconds=state.get("model_initialization_seconds", 0))
        read_artifact(output, job, self.rows)
        if public_outcome == "COMPLETED":
            self.publish_exports(records)
        artifact = bounded_read(output, ARTIFACT_LIMIT)
        digest = sha256(artifact)
        _write(self.folder / "result.zip", artifact)
        state["spent"] += max(0, time.time() - state["started"])
        state["publication"] = {"attempt": job["attempt"], "sha256": digest, "outcome": public_outcome}
        self.save()
        return digest

    def publish_exports(self, records):
        result = export_results(self.rows, records, self.work / "exports", selection=self.input.get("selection"))
        target = self.folder / "exports"
        target.mkdir(exist_ok=True)
        hashes = {}
        for path in result.files.values():
            if path.name not in EXPORT_NAMES:
                raise ValueError("Unexpected export filename")
            data = bounded_read(path, ARTIFACT_LIMIT)
            _write(target / path.name, data)
            hashes[path.name] = sha256(data)
        if set(hashes) != set(EXPORT_NAMES):
            raise ValueError("Incomplete production exports")
        _write(self.folder / "exports.json", json_bytes(hashes))


def execute_background(key, call_id, root, jobs, cache_root, cache, ledger, config, check_scope,
                       *, max_seconds=JOB_SECONDS):
    if not isinstance(key, str) or not re.fullmatch(r"[0-9a-f]{16}/a[1-9][0-9]{0,3}", key):
        raise ValueError("Invalid background attempt")
    jobs.reload()
    folder = root / key
    job = _read(folder / "attempt.json")
    expiry = job.get("modal_authorization_expires_at")
    if (attempt_key(job) != key or job.get("modal_background") != 1 or type(job.get("modal_auto_resume")) is not bool
            or type(expiry) not in (float, int) or not math.isfinite(expiry)
            or ledger.get(f"submit:{key}") != job["input_sha256"]
            or job["modal_function_id"] != job["modal_connection"]["background_function_id"]
            or config.provider != "modal" or (config.modal_app, config.modal_environment)
            != (job["modal_deployment"]["app"], job["modal_deployment"]["environment"])):
        raise ValueError("Invalid background scope")
    identity = {"key": key, "input_sha256": job["input_sha256"], "call_id": call_id,
                "function_id": job["modal_function_id"]}
    running = dict(identity, state="RUNNING")
    started = folder / "started.json"
    if started.exists() and _read(started) != running:
        return {"status": "duplicate_blocked"}
    if not ledger.put(f"run:{key}", running, skip_if_exists=True):
        recorded = ledger.get(f"run:{key}")
        if not recorded or any(recorded[field] != value for field, value in identity.items()):
            return {"status": "duplicate_blocked"}
    if not started.exists():
        _write(started, json_bytes(running))
        jobs.commit()
    receipt_path = folder / "receipt.json"
    try:
        if receipt_path.exists():
            receipt = _read(receipt_path)
            if any(receipt[field] != value for field, value in identity.items()):
                raise ValueError("Receipt does not match accepted call")
        else:
            data = bounded_read(folder.parent / "background/input.json", INPUT_LIMIT)
            validate_attempt(job, data, config, target=TARGET)
            cache.reload()
            with tempfile.TemporaryDirectory(prefix="c05-background-") as folder_name:
                run = Run(folder, job, data, Path(folder_name), jobs=jobs, cache=cache_root, ledger=ledger,
                          config=config, check_scope=lambda: check_scope(job["modal_connection"]["scope_sha256"]),
                          max_seconds=max_seconds)
                digest = run.run()
            cache.commit()
            receipt = dict(identity, state="OUTPUT_READY", artifact_sha256=digest,
                           outcome=run.state["publication"]["outcome"])
            _write(receipt_path, json_bytes(receipt))
            jobs.commit()
    except ValueError as exc:
        if isinstance(exc, json.JSONDecodeError) or receipt_path.exists():
            raise  # A torn read may heal on retry; never replace a receipt that already exists.
        # A validation failure is deterministic: retrying the same attempt cannot succeed and only spends GPU.
        # Publish a verified FAILED receipt instead of raising into the provider's retry policy.
        receipt = dict(identity, state="FAILED")
        _write(receipt_path, json_bytes(receipt))
        jobs.commit()
        ledger.put(f"run:{key}", receipt)
        return {"status": "FAILED", "error_type": type(exc).__name__}
    ledger.put(f"run:{key}", receipt)
    return {"status": receipt["state"]}
