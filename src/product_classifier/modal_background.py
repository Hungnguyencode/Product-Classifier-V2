"""Durable C05 jobs on one T4 with independent checkpoint and GPU lifetimes."""

import json
from concurrent.futures import ThreadPoolExecutor
import math
import os
import re
import sqlite3
import tempfile
import time
from collections import Counter
from contextlib import closing
from pathlib import Path

from .engine_v2 import ACTIVE, ClassificationEngine, _encode
from .fast_v2 import make_engine
from .io import export_results
from .linux_worker import bounded_read, validate_attempt
from .modal_backend import TARGET, attempt_key
from .production import INPUT_LIMIT
from .production_artifacts import ARTIFACT_LIMIT, engine_config, inspect_checkpoint, publish, read_artifact
from .production_recovery import RecoveryMedia, annotate_blocked, needs_media_recovery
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
# Opt-in warm reuse (PC_FAST_WARM_REUSE=1): see fast_v2/warm.py for the key, lifetime, Volume reload, weight checksum
# and VRAM rules. No result, row, media or cache of a job is ever kept.
from .fast_v2 import telemetry, warm
from .fast_v2.fault import DEVICE_FAULT, FAULT, FaultGate


def _print_effective_config():
    """One log line per job with the configuration this container really runs (it is baked into the image at
    deploy time, so it can differ from the Desktop's: section 18). Only validated knob names and values."""
    from . import deploy_config
    from .fast_v2.recovery import policy_from_env

    print("PC_FAST_CONFIG", json.dumps({
        "baked_sha256": os.environ.get(deploy_config.CONFIG_ENV), "env": deploy_config.worker_state(os.environ),
        "recovery_policy": policy_from_env(os.environ), "reuse_mb": os.environ.get("PC_FAST_REUSE_MB", "0")},
        sort_keys=True), flush=True)


def _restore_triton(triton):
    tick = time.perf_counter()
    with telemetry.step("triton_restore"):
        stats = triton.restore()
    extra = {"key_seconds": triton.key_seconds} if getattr(triton, "key_seconds", None) is not None else {}
    telemetry.record(triton_restore_status=stats.get("status"), triton_key_seconds=extra.get("key_seconds"))
    print("PC_FAST_TRITON_CACHE restore", json.dumps(dict(stats, seconds=round(
        time.perf_counter() - tick, 2), **extra), sort_keys=True), flush=True)


def _reload_models(cache, job):
    """Reload the models Volume, except for a call that reuses a verified resident runtime (warm.begin_call): Modal
    refuses the reload while that runtime keeps Volume files open, and its weights are not read again. Every other
    call reloads strictly, as before; with warm reuse on, any resident runtime is released before."""
    if warm.enabled() and warm.begin_call(warm.runtime_key(job)) == "reuse":
        print("PC_FAST_WARM", json.dumps({"models_reload": "skipped_reuse"}), flush=True)
        return
    try:
        cache.reload()
    except RuntimeError:
        if warm.enabled():
            warm.retire()  # Files still open after a release: let Modal's retry use a fresh container.
        raise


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


def publish_blocked(source, target, blocked):
    """Copy of ``source`` whose FAILED rows without decodable media name the guard that refused their media.

    ``blocked`` maps a row index (str) to guard codes. Labels, confidence, needs_review and every other row are
    left exactly as they are; without any blocked row the source itself is returned (byte-identical output)."""
    if not blocked:
        return source
    _backup(source, target)
    with closing(sqlite3.connect(target)) as out, out:
        for key, codes in sorted(blocked.items()):
            row = out.execute("SELECT payload FROM results WHERE row_index=? AND classification IS NULL",
                              (int(key),)).fetchone()
            if row is None:
                continue
            payload = json.loads(row[0])
            annotated = annotate_blocked(payload, codes)
            if annotated is not payload:
                out.execute("UPDATE results SET payload=? WHERE row_index=? AND classification IS NULL",
                            (_encode(annotated), int(key)))
    return target


def _accelerated(media):
    """Opt-in (PC_ENGINE=fast): bounded per-host concurrency, in-flight coalescing and a decode limiter.

    Transport attempts, retry delays, host scope and Recovery eligibility are those of ``RecoveryMedia``.
    """
    # Opt-in only: setting PC_FAST_HOST_LIMIT enables it. The adaptive gate was rejected (T4 benchmark: timeouts
    # collapsed a host to 1 slot). This is the measured configuration instead: a FIXED per-host cap (only a genuine
    # 429 pauses a host, for its bounded Retry-After) and no response sharing (dedup_bytes=0 is a pass-through).
    # CPU benchmark, 120 rows, ABBA: 12 loaders + cap 4 = -33% wall vs v13, identical rows, Recovery 27/57 each arm.
    if (os.environ.get("PC_ENGINE", "v2").strip() != "fast" or not os.environ.get("PC_FAST_HOST_LIMIT", "").strip()
            or not (hasattr(media, "transport") and hasattr(media, "media"))):
        return media
    from .fast_v2.media import accelerate

    value = os.environ["PC_FAST_HOST_LIMIT"].strip()
    # Concurrent oversized Recovery downloads (decode stays one at a time). Default 4; 0 = the frozen serial path.
    large = os.environ.get("PC_FAST_LARGE_DOWNLOADS", "4").strip()
    # Job-scoped reuse of identical approved URLs (bytes, and decoded oversized pages). Default 0 = off.
    reuse = os.environ.get("PC_FAST_REUSE_MB", "0").strip()
    reuse = int(reuse) * 1024 * 1024 if reuse.isdecimal() and int(reuse) <= 1024 else 0
    # Opt-in (section 19): refuse a body whose declared Content-Length already exceeds the byte limit (same
    # BYTE_LIMIT outcome and Recovery eligibility, without reading 30 MiB first). Off: the call is unchanged.
    precheck = {"length_precheck": True} if os.environ.get("PC_FAST_LENGTH_PRECHECK", "0").strip() == "1" else {}
    media.acceleration = accelerate(media, host_limit=int(value) if value.isdecimal() and 1 <= int(value) <= 32 else 4,
                                    mode="fixed", dedup_bytes=reuse, reuse_bytes=reuse,
                                    large_downloads=int(large) if large.isdecimal() and int(large) <= 8 else 4,
                                    **precheck)
    return media


def _fast():
    return os.environ.get("PC_ENGINE", "v2").strip() == "fast"


def _engine_options(phase):
    """Extra ``make_engine`` arguments per phase. Host-aware dispatch (opt-in ``PC_FAST_HOST_DISPATCH=1``) reorders
    media loads, so it is used for the normal phase only: Recovery keeps the frozen order of its plan, which is part
    of the retry job's ``input_sha256`` and drives the ledger's host circuit. ``{}`` keeps the call unchanged."""
    if phase == "normal" or os.environ.get("PC_FAST_HOST_DISPATCH", "0").strip() != "1":
        return {}
    from dataclasses import replace

    from .fast_v2 import FastConfig

    return {"fast": replace(FastConfig.from_env(), host_dispatch=False)}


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
        self.media = _accelerated(RecoveryMedia(self.hosts))
        self.retry_media = None
        self.last_commit = self.last_check = self.last_control = 0
        self.stop_reason = self.runtime = None
        self.triton = None  # Opt-in persistent Triton cache (fast_v2/triton_cache.py).
        self.deps = None
        self.warm_key = None  # Set when this call may keep its runtime (warm reuse on).
        self.weights_baseline = None  # warm.Baseline: checksums taken right after the verified load.
        self.early_scope = self.preload = None  # PC_FAST_PARALLEL_SCOPE (start_early).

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
            causes = self.state.setdefault("recovery_causes", {}) if _fast() else {}
            for index in self.state["eligible"]:
                if index in available:
                    sources[str(index)] = available[index]
                    if _fast():  # Initial failure code per source ref, for Recovery accounting / policy.
                        causes[str(index)] = self.media.causes.get(index, {})
                if index in oversized:
                    large[str(index)] = oversized[index]
        self.keep_blocked(self.retry_media if phase == "retry" else self.media)
        ledger = getattr(self.retry_media, "ledger", None) if phase == "retry" else None
        if ledger is not None:
            order = self.retry_media.source_indices
            ledger.resolve(order[record["row_index"]] for record in records if record["classification"] is not None)
            self.state["recovery_ledger"] = ledger.snapshot()
        self.save()
        self.last_commit = time.monotonic()
        self.ledger.put(f"bg-progress:{self.key}", {
            "phase": phase, "processed": self.state["normal"]["processed"],
            "counts": self.state["normal"]["counts"], "attempt": self.job["attempt"],
            "input_sha256": self.job["input_sha256"],
            "recovery_processed": self.state.get("retry", {}).get("processed", 0),
        })

    def keep_blocked(self, media):
        """Guard codes per original row (no URL) in the state, so they survive a container restart."""
        blocked = getattr(media, "blocked", None)
        if not blocked:
            return
        stored = self.state.setdefault("media_blocked", {})
        for index, codes in blocked.copy().items():
            stored[str(index)] = sorted(set(stored.get(str(index), ())) | set(codes))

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
        early = getattr(self, "early_scope", None)
        self.early_scope = None
        if not self.stop_reason and (early is not None or now - self.last_check >= AUTH_CHECK_SECONDS):
            self.last_check = now
            verdict = early.result() if early is not None else self.scope_verdict()
            if verdict is not None:
                self.stop_reason = verdict
        return self.stop_reason is not None

    def scope_verdict(self):
        """None when the deployed scope is still current, else the stop reason (remote check, with retries)."""
        first = "approval_scope_check" not in telemetry.snapshot()
        with (telemetry.step("approval_scope_check") if first else telemetry.step("approval_scope_recheck")):
            return Run._scope_verdict(self)

    def _scope_verdict(self):
        for delay in (1, 2, 0):
            try:
                return None if self.check_scope() else "AUTHORIZATION_ENDED"
            except Exception:
                if not delay:
                    return "SCOPE_UNAVAILABLE"
                time.sleep(delay)

    def start_early(self, config):
        """PC_FAST_PARALLEL_SCOPE=1: the first remote scope check (a separate cold CPU container, 5-9 s measured on
        deployment v21) runs while the models load, instead of before. Loading reads only the pinned weights from
        the models Volume; the engine, and with it every customer media request, still starts only after that check
        passed (``process`` calls ``should_stop`` first, which joins it). A failed check stops exactly as before:
        PARTIAL with no row and no media; the models loaded meanwhile are discarded with the container."""
        if (self.runtime is not None or self.preload is not None or self.last_check
                or os.environ.get("PC_FAST_PARALLEL_SCOPE", "0").strip() != "1"):
            return
        pool = ThreadPoolExecutor(2, thread_name_prefix="early")
        began = time.perf_counter()

        def verdict():
            result = self.scope_verdict()
            print("PC_SCOPE_CHECK", json.dumps({"parallel": True, "passed": result is None,
                                                "seconds": round(time.perf_counter() - began, 2)}), flush=True)
            return result

        self.early_scope = pool.submit(verdict)
        self.applied = False  # Until apply_loaded: a staged Qwen becoming ready must not write the state.
        self.preload = pool.submit(Run.preload_parts, self, config)
        pool.shutdown(wait=False)

    def load_models(self, config):
        if self.should_stop():
            raise RuntimeError("Background execution was paused before model setup")
        preload = getattr(self, "preload", None)
        if self.runtime is None and preload is not None:
            self.preload = None
            # Loaded before the scope verdict; applied to the checkpoint state only now that it passed.
            Run.apply_loaded(self, preload.result(), config)
        return Run.load_runtime_unguarded(self, config)

    def load_runtime_unguarded(self, config):
        if self.runtime is None:
            Run.apply_loaded(self, Run.load_parts(self, config), config)
        return self.runtime

    def preload_parts(self, config):
        """``load_parts`` plus the model load itself, without touching the checkpoint state (start_early)."""
        parts = Run.load_parts(self, config)
        if parts["loaded"] is None:
            parts["loaded"] = load_runtime(config)
        return parts

    def load_parts(self, config):
        """Load and verify the models; no checkpoint state is written here (see ``apply_loaded``)."""
        started = time.perf_counter()
        before = self.state.get("model_initialization_seconds", 0)
        job = self.job
        if job.get("resume_runtime") == {"initialized": False}:
            # The parent sentinel remains part of the verified checkpoint identity.
            job = dict(job, resume_runtime=self.state.get("runtime"))
        from . import production_worker, runtime_v2

        real = prepare_runtime is production_worker.prepare_runtime and load_runtime is runtime_v2.load_runtime
        fast = os.environ.get("PC_ENGINE", "v2").strip() == "fast"
        warm_key = None
        if fast and real and warm.enabled():
            warm_key = self.warm_key = warm.runtime_key(self.job)
            if not warm.granted(warm_key):
                warm.drop()  # Never load while another runtime is kept (begin_call already released it).
        if warm_key is not None and warm.granted(warm_key):
            # Same container, code, configuration and models; begin_call re-checked its weights and GPU memory.
            deps, loaded = warm.STATE["deps"], warm.STATE["runtime"]
            pinned = job.get("resume_runtime")  # prepare_runtime's resume check, which this path skips.
            if pinned is not None and dict(deps, torch=str(deps["torch"])) != dict(pinned, torch=str(
                    pinned.get("torch"))):
                raise RuntimeError("Resume requires the same runtime versions")
            print("PC_FAST_SETUP", json.dumps({"warm_reuse": 1.0}), flush=True)
            telemetry.record(warm_reuse=True)
            telemetry.watch_launchers()
            self.weights_baseline = warm.Baseline(warm.STATE["baseline"])  # The load-time baseline, never a new one.
            self.triton = warm.STATE.get("triton")  # Already restored and verified in this container.
            if self.triton is not None:
                os.environ["TRITON_CACHE_DIR"] = str(self.triton.local)
        elif fast and real:
            # Same dependency/hash checks as below, overlapped with model loading (see fast_v2/setup.py).
            from .fast_v2.setup import fast_load

            from .fast_v2 import FastConfig
            from .fast_v2.precision import linear_attention_backend

            from .fast_v2.staged import early_features, verify_readers
            from .fast_v2.triton_cache import TritonCache

            staged, readers = early_features(), verify_readers()
            # Before torch/Triton compile anything: point Triton at a private directory (per job; per container
            # while warm reuse is on, so a reused runtime keeps its compiled kernels without another restore).
            local = warm.triton_dir(fresh=True) if warm_key is not None else self.work / "triton"
            self.triton = TritonCache.from_env(self.cache / "triton", local,
                                               provenance={"worker_bundle": self.job.get("bundle_sha256")})
            timings = {}
            verified = {}
            if warm_key is not None:  # Baseline of the verified weights, before any customer row uses them.
                self.weights_baseline = warm.Baseline()
                verified = {"on_verified": self.weights_baseline.qwen}
            if not staged:
                deps, loaded = fast_load(self.work, job, config, helper_cache=self.cache / "helpers",
                                         timings=timings, precision=FastConfig.from_env().precision,
                                         **({"readers": readers} if readers else {}), **verified)
                telemetry.mark("qwen_ready")
                print("PC_FAST_SETUP", json.dumps({k: round(v, 2) for k, v in timings.items()}), flush=True)
                print("PC_FAST_KERNELS", json.dumps(linear_attention_backend()), flush=True)
                if self.triton is not None:  # After the weights passed their hash checks, before the first batch.
                    _restore_triton(self.triton)
                telemetry.watch_launchers()
            else:
                # Staged: the Triton restore overlaps the model load too and is joined before Qwen is usable.
                from concurrent.futures import ThreadPoolExecutor

                restorer = ThreadPoolExecutor(1, thread_name_prefix="triton-restore")
                restoring = restorer.submit(_restore_triton, self.triton) if self.triton is not None else None
                restorer.shutdown(wait=False)
                hooks = (restoring.result,) if restoring is not None else ()
                from .fast_v2 import prewarm

                if self.triton is not None and prewarm.enabled():
                    # RC.28 research: build the fla launchers on a tiny random decoder while Qwen loads.
                    from .fast_v2.batching import _compiled_files
                    from .fast_v2.setup import RUNTIME_IMPORTED

                    warming = prewarm.start(restoring, config.runtime if hasattr(config, "runtime") else config,
                                            FastConfig.from_env().precision, origin=started,
                                            counter=_compiled_files, imported=RUNTIME_IMPORTED)
                    hooks += (warming.join,)

                def ready(values):  # Runs once Qwen is loaded, verified and the cache restored.
                    telemetry.mark("qwen_ready")
                    telemetry.watch_launchers()  # Before the first batch; observation only.
                    print("PC_FAST_SETUP", json.dumps({k: round(v, 2) for k, v in values.items()}), flush=True)
                    print("PC_FAST_KERNELS", json.dumps(linear_attention_backend()), flush=True)
                    Run.record_initialization(self, before + time.perf_counter() - started)

                timings["setup_offset"] = time.perf_counter() - started  # Aligns setup and prewarm times.
                deps, loaded = fast_load(self.work, job, config, helper_cache=self.cache / "helpers",
                                         timings=timings, precision=FastConfig.from_env().precision,
                                         readers=readers, staged=True, on_ready=ready,
                                         before_ready=hooks, **verified)
                telemetry.mark("helpers_ready")
                print("PC_FAST_STAGED", json.dumps({"helpers_ready": round(timings.get("helpers_ready", 0), 2),
                                                    "verify_readers": readers}), flush=True)
            if getattr(self, "weights_baseline", None) is not None:
                self.weights_baseline.helpers(loaded)  # CLIP passed its hash check; the engine has not used it yet.
        else:
            deps = prepare_runtime(self.work, job, helper_cache=self.cache / "helpers", verify_hf_cache=True)
            loaded = None
        return {"deps": deps, "loaded": loaded, "started": started, "before": before}

    def apply_loaded(self, parts, config):
        """Record the loaded runtime in the checkpoint state (main thread only). Same order and checks as before:
        the runtime identity is compared before a deferred (non-fast) model load."""
        deps = parts["deps"]
        runtime = dict(deps, torch=str(deps["torch"]))
        if self.state.get("runtime") not in (None, runtime):
            raise ValueError("Background worker runtime has changed")
        self.state["runtime"] = runtime
        self.deps = deps
        self.runtime = parts["loaded"] if parts["loaded"] is not None else load_runtime(config)
        self.applied = True
        # max(): a staged load may already have recorded the (later) moment Qwen became usable.
        Run.record_initialization(self, parts["before"] + time.perf_counter() - parts["started"])

    def record_initialization(self, seconds):
        """model_initialization_seconds, written to the state only once the runtime is applied (a preloaded runtime
        discarded by a stop never changes the checkpoint state)."""
        self.pending_initialization = max(getattr(self, "pending_initialization", 0) or 0, seconds)
        if getattr(self, "applied", True):
            self.state["model_initialization_seconds"] = max(self.state.get("model_initialization_seconds", 0),
                                                             self.pending_initialization)

    def process(self, phase, job, rows):
        pointer = self.state.get(phase, {})
        if pointer and (pointer["outcome"] == "COMPLETED" or self.should_stop()):
            return self.restore(phase, job, rows)[1]
        media = self.retry_media if phase == "retry" else self.media
        if os.environ.get("PC_ENGINE", "v2").strip() == "fast":
            self.start_early(engine_config(job, self.work / "models").runtime)
        build = make_engine if os.environ.get("PC_ENGINE", "v2").strip() == "fast" else ClassificationEngine
        options = _engine_options(phase) if build is make_engine else {}
        if build is make_engine:
            options["profile"] = FaultGate()  # A GPU fault stops the engine before any later row is written.
        load_row = media.load_row

        def first_customer_row(*args, **kwargs):  # Telemetry: when customer data is first touched.
            telemetry.mark("customer_rows_started")
            return load_row(*args, **kwargs)

        engine = build(self.work / phase, load_row=first_customer_row,
                       config=engine_config(job, self.work / "models"), runtime_factory=self.load_models, **options)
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
            if DEVICE_FAULT.is_set():
                print("PC_DEVICE_FAULT", json.dumps({**FAULT, "phase": phase, "engine_state": status["state"]}),
                      flush=True)
                if status["state"] != "COMPLETED":
                    # Keep the rows written before the fault (FaultGate never lets a later row in), so the bounded
                    # retry resumes from them instead of starting over.
                    if status["processed"] > self.state.get(phase, {}).get("processed", 0):
                        self.checkpoint(source, phase, job, rows, force=True)
                    if self.state["executions"] < MAX_EXECUTIONS:
                        raise RuntimeError("GPU fault: the bounded retry resumes from the verified checkpoint")
            if status["state"] not in ("COMPLETED", "INTERRUPTED") and not (self.stop_reason and before == 0):
                if self.state["executions"] < MAX_EXECUTIONS or not self.state.get(phase):
                    raise RuntimeError("Worker stopped without a verified checkpoint")
                self.stop_reason = "ENGINE_INTERRUPTED"
                break
            self.checkpoint(source, phase, job, rows, force=True)
            if status["processed"] == before and not self.should_stop():
                self.stop_reason = "NO_PROGRESS"
                break
        accel = getattr(media, "acceleration", None)
        if accel is not None:
            print("PC_FAST_MEDIA", phase, json.dumps(accel.stats(), sort_keys=True), flush=True)
        dispatch = getattr(engine, "perf", {}).get("dispatch")
        if dispatch:
            print("PC_FAST_DISPATCH", phase, json.dumps(dispatch, sort_keys=True), flush=True)
        batching = getattr(engine, "perf", {}).get("batching")
        if batching and phase == "normal":
            first = next((stats["timeline"][0] for stats in batching if stats.get("timeline")), None)
            if first is not None and "first_batch_seconds" not in telemetry.snapshot():
                telemetry.record(first_batch_seconds=first.get("seconds"), first_batch_rows=first.get("size"),
                                 first_batch_new_native_files=first.get("new_native_files"),
                                 qwen_wait_seconds=batching[0].get("ready_seconds"))
        if batching:  # Per-batch timeline of the last window (size, seconds, kernels compiled during the batch).
            print("PC_FAST_BATCHES", phase, json.dumps([{key: stats.get(key) for key in (
                "batches", "sizes", "gpu_seconds", "queue_wait_seconds", "ready_seconds", "timeline")}
                for stats in batching], sort_keys=True, default=str), flush=True)
        ledger = getattr(media, "ledger", None)
        if ledger is not None:
            print("PC_RECOVERY_LEDGER", json.dumps(ledger.summary(), sort_keys=True), flush=True)
        if self.triton is not None:  # Persisted by the caller's cache.commit() after the run.
            print("PC_FAST_TRITON_CACHE publish", phase, json.dumps(self.triton.publish(), sort_keys=True), flush=True)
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

            def base(i):
                return not large.get(str(i)), -weight[self.rows[i].get("provider", "")], i

            policy, order = self.recovery_plan(indices, base)
            retry_rows = [self.rows[i] for i in order]
            retry_job = dict(job, row_count=len(order), max_rows=None,
                             input_sha256=sha256(json_bytes([job["input_sha256"], order])))
            if not (first := self.base / "initial.zip").exists():
                publish(first, job, checkpoint=initial.read_bytes(), records=originals, outcome=outcome,
                        engine_job_id=initial_id, runtime=state["runtime"])
                self.jobs.commit()
            if not self.should_stop():
                self.retry_media = _accelerated(RecoveryMedia(self.hosts,
                    retry_sources=[self.state["recovery_sources"][str(i)] for i in order],
                    large_sources=[large.get(str(i), ()) for i in order],
                    source_indices=order))
                if policy is not None:
                    from .fast_v2.recovery import RecoveryLedger

                    self.retry_media.ledger = RecoveryLedger(policy, state.get("recovery_causes", {}),
                                                             state.get("recovery_ledger"))
                retry = self.process("retry", retry_job, retry_rows)
                if state["retry"]["outcome"] == "COMPLETED":
                    final = self.work / "merged.sqlite3"
                    merge_recovered(initial, retry, order, final)
            pending = final == initial
        public_outcome = "PARTIAL" if pending else outcome
        self.keep_blocked(self.media)
        self.keep_blocked(self.retry_media)
        final = publish_blocked(final, self.work / "published.sqlite3", state.get("media_blocked"))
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

    def recovery_plan(self, indices, base):
        """(policy, order). V2: (None, frozen order). Fast: the order and policy are frozen in the state the first
        time Recovery starts, so a Resume (even after an environment change) continues the same retry job."""
        plan = self.state.get("recovery_plan")
        if plan is not None:
            if (not isinstance(plan, dict) or sorted(plan.get("order", ())) != indices
                    or plan.get("policy") not in ("full", "adaptive")):
                raise ValueError("Invalid frozen Recovery plan")
            return plan["policy"], plan["order"]
        if not _fast():
            return None, sorted(indices, key=base)
        from .fast_v2.recovery import policy_from_env, recovery_order

        # A Recovery pass that already started without a plan (earlier worker) keeps its original order.
        policy = "full" if self.state.get("retry") else policy_from_env(os.environ)
        order = recovery_order(indices, base, self.state.get("recovery_causes", {}), policy)
        self.state["recovery_plan"] = {"version": 1, "policy": policy, "order": order}
        self.save()
        return policy, order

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
    launchers = telemetry.begin_call()
    try:
        return _execute_background(key, call_id, root, jobs, cache_root, cache, ledger, config, check_scope,
                                   max_seconds=max_seconds)
    finally:
        launchers.remove()
        try:
            import sys

            steps = dict(telemetry.snapshot(), **launchers.report(), call_seconds=telemetry.now(),
                         **telemetry.cpu_profile(sys.modules.get("torch"), sys.modules.get("cv2")))
            print("PC_SETUP_STEPS", json.dumps(steps, sort_keys=True, default=str), flush=True)
        except Exception:  # noqa: BLE001  Telemetry never fails a call.
            pass


def _execute_background(key, call_id, root, jobs, cache_root, cache, ledger, config, check_scope, *, max_seconds):
    with telemetry.step("volume_jobs_reload"):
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
    telemetry.mark("attempt_validated")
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
    keep = None
    try:
        if receipt_path.exists():
            receipt = _read(receipt_path)
            if any(receipt[field] != value for field, value in identity.items()):
                raise ValueError("Receipt does not match accepted call")
        else:
            if DEVICE_FAULT.is_set():  # Never process another call on a GPU that already failed here.
                warm.retire()
                raise RuntimeError("GPU fault earlier in this container")
            with telemetry.step("input_read_validate"):
                data = bounded_read(folder.parent / "background/input.json", INPUT_LIMIT)
                validate_attempt(job, data, config, target=TARGET)
            with telemetry.step("models_volume_reload"):
                _reload_models(cache, job)
            _print_effective_config()
            with tempfile.TemporaryDirectory(prefix="c05-background-") as folder_name:
                run = Run(folder, job, data, Path(folder_name), jobs=jobs, cache=cache_root, ledger=ledger,
                          config=config, check_scope=lambda: check_scope(job["modal_connection"]["scope_sha256"]),
                          max_seconds=max_seconds)
                try:
                    digest = run.run()
                except BaseException:
                    warm.drop()  # Never keep a runtime from a call that failed (it may hold a broken CUDA state).
                    if DEVICE_FAULT.is_set():
                        warm.retire()  # Modal's bounded retry resumes from the checkpoint on a fresh container.
                    raise
                if DEVICE_FAULT.is_set():  # Every row was written before the fault; the GPU still serves no other call.
                    warm.retire()
                elif run.warm_key is not None and run.runtime is not None and run.deps is not None:  # Completed call.
                    keep = (run.warm_key, run.deps, run.runtime, run.triton, getattr(run, "weights_baseline", None))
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
    if keep is not None:  # After the receipt: keeping (checksum of the weights) never delays the result.
        warm.keep(*keep)
    return {"status": receipt["state"]}
