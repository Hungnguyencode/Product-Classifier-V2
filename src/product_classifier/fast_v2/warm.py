"""Opt-in reuse of one loaded, verified runtime across the calls of one Modal container (``PC_FAST_WARM_REUSE=1``).

RC.28 root-cause rework. On the staging GPU (deployment 4) no warm call ever reused its models and the third warm call
failed 21/21 while the job still reported COMPLETED. Causes and what replaces them:

* Key. The former key contained ``repr(RuntimeConfig)``, whose ``model_dir`` is the per-call temporary directory, so it
  never matched. ``runtime_key`` now covers the worker bundle, the container's ``PC_*`` configuration, every runtime
  field except that directory and the pinned model revisions.
* Lifetime. The former code kept the previous runtime referenced while every call loaded a new one, so two Qwen copies
  shared the GPU and the allocator eventually failed. Now at most one runtime is resident: ``begin_call`` decides
  before the models Volume reload, and a call that will not reuse the resident runtime releases it first (references
  dropped, ``gc``, CUDA cache emptied). A cold load never starts while another runtime is kept.
* Volume reload. Modal refuses ``Volume.reload()`` while files of the Volume are open, which a resident runtime does.
  The reload is skipped only when that runtime is reused (its weights are not read from the Volume again); a call that
  loads cold first releases the runtime and then reloads strictly, exactly as a new container does.
* Weights. A reused runtime is not read from the Volume, so the pinned SHA-256 checks of the files do not apply to it
  again. Instead a baseline is taken at the only trustworthy moment: right after the weights passed those file checks
  and before any customer row is processed (Qwen: in the staged loader, after the hash check and before the worker is
  usable; CLIP: before the runtime is handed to the engine). It is a bitwise checksum of every Qwen and CLIP tensor.
  It is never re-taken: the runtime is kept only if its tensors still equal the baseline when the job ends, and reused
  only if they still equal it when the next call starts. Any difference or failure releases it (cold load, full checks).
* Identity. The kept runtime is bound to the key it was verified under (worker bundle, PC_* configuration, runtime
  fields, pinned model revisions) and to the dependency report of its load; reuse needs the same key.
* VRAM. GPU memory still held after a release, or more memory than the kept runtime when reusing, means something
  leaked. The container is then retired (Modal sends it no further input) and the call fails before any customer data
  is read, so Modal's retry runs it on a fresh container.
* Isolation. Only the ``Runtime`` (model objects), its dependency report and the container's Triton cache view are
  kept. Rows, media, feature and classification caches, checkpoints, engines and batchers are per call and never kept.
"""

import dataclasses
import gc
import hashlib
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

STATE = {}  # key, deps, runtime, triton, baseline, allocated, reuses, granted
LEAK_BYTES = 512 * 1024 * 1024  # GPU memory a released container may still hold (no model copy is that small).
CHUNK_WORDS = 1 << 26  # Checksum chunk (int64 temporary of 512 MiB at most).
TRITON_DIR = "pc-warm-triton"


class WarmStateError(RuntimeError):
    """The container cannot run another call safely (leaked GPU memory or a broken CUDA context)."""


def enabled(env=None):
    env = os.environ if env is None else env
    return (str(env.get("PC_ENGINE", "v2")).strip() == "fast"
            and str(env.get("PC_FAST_WARM_REUSE", "0")).strip() == "1")


def runtime_key(job, env=None):
    """Identity of what a load would produce for ``job`` in this container. Never contains a per-call path."""
    from ..production_artifacts import engine_config
    from ..runtime_v2 import MODEL_REVISIONS

    env = os.environ if env is None else env
    runtime = engine_config(job, Path("models")).runtime
    fields = {field.name: getattr(runtime, field.name) for field in dataclasses.fields(runtime)
              if field.name != "model_dir"}
    identity = {"bundle": job.get("bundle_sha256"), "runtime": fields, "models": MODEL_REVISIONS,
                "env": {name: value for name, value in sorted(env.items()) if name.startswith("PC_")}}
    return hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()


def _log(**data):
    print("PC_FAST_WARM", json.dumps(data, sort_keys=True), flush=True)


def _mb(value):
    return None if value is None else round(value / 1048576, 1)


def _torch():
    return sys.modules.get("torch")  # Never imports torch: a container that never loaded a runtime holds nothing.


def allocated(torch=None):
    """CUDA bytes held by tensors, or None when CUDA was never initialised here. Raises if the context is broken."""
    torch = _torch() if torch is None else torch
    if torch is None or not torch.cuda.is_available() or not torch.cuda.is_initialized():
        return None
    torch.cuda.synchronize()
    return int(torch.cuda.memory_allocated())


def reserved(torch=None):
    torch = _torch() if torch is None else torch
    try:
        if torch is None or not torch.cuda.is_available() or not torch.cuda.is_initialized():
            return None
        return int(torch.cuda.memory_reserved())
    except Exception:  # noqa: BLE001  Telemetry only.
        return None


def _empty_cache(torch):
    if torch is not None and torch.cuda.is_available() and torch.cuda.is_initialized():
        torch.cuda.empty_cache()


def _helper_modules(helpers):
    for helper in helpers:
        model = getattr(helper, "model", None)
        if model is not None and hasattr(model, "named_parameters"):
            yield type(helper).__name__, model


def _modules(runtime):
    for slot, worker in enumerate(runtime.workers):
        ready = getattr(worker, "ready", None)  # A staged DeferredQwen: the loaded, verified worker (or its error).
        worker = ready() if callable(ready) else worker
        model = getattr(worker, "model", None)
        if model is not None and hasattr(model, "named_parameters"):
            yield f"qwen{slot}", model
    yield from _helper_modules(runtime.helpers)


def _checksum(torch, tensor):
    data = tensor.detach()
    if data.numel() == 0:
        return 0
    raw = data.contiguous().reshape(-1).view(torch.uint8)
    words = raw.view(torch.int32) if raw.numel() % 4 == 0 else raw
    return sum(int(words[start:start + CHUNK_WORDS].sum(dtype=torch.int64))
               for start in range(0, words.numel(), CHUNK_WORDS))


def module_digest(module, torch):
    """Bitwise checksum of one module: names, shapes, dtypes and an exact integer sum of the raw bytes per tensor."""
    digest, tensors = hashlib.sha256(), 0
    for name, tensor in (*module.named_parameters(), *module.named_buffers()):
        digest.update(f"{name}/{tuple(tensor.shape)}/{tensor.dtype}/{_checksum(torch, tensor)}\n".encode())
        tensors += 1
    if not tensors:
        raise ValueError("No model tensor to verify")
    return digest.hexdigest()


def weights_digests(runtime, torch):
    """``{label: digest}`` for every Qwen worker and for CLIP."""
    digests = {label: module_digest(module, torch) for label, module in _modules(runtime)}
    if not digests:
        raise ValueError("No model tensor to verify")
    return digests


def weights_digest(runtime, torch):
    return hashlib.sha256(json.dumps(weights_digests(runtime, torch), sort_keys=True).encode()).hexdigest()


class Baseline:
    """Checksums taken right after the weights passed their file checks, before any customer row (see module doc)."""

    def __init__(self, digests=None):
        self.digests, self.seconds, self.error = dict(digests or {}), 0.0, None

    def _take(self, label, model):
        import time

        torch = _torch()
        began = time.perf_counter()
        try:
            if model is None or not hasattr(model, "named_parameters"):
                raise ValueError("No model tensor to verify")
            self.digests[label] = module_digest(model, torch)
        except Exception as exc:  # noqa: BLE001  No baseline: the runtime is simply never kept.
            self.error = type(exc).__name__
        self.seconds += time.perf_counter() - began

    def qwen(self, worker, slot=0):
        """``on_verified`` hook of fast_load: the loaded Qwen worker, after its hash check, before it is usable."""
        self._take(f"qwen{slot}", getattr(worker, "model", None))  # Never raises into the loader.

    def helpers(self, runtime):
        """After fast_load returned (CLIP verified), before the runtime reaches the engine."""
        for label, module in _helper_modules(runtime.helpers):
            self._take(label, module)

    def complete_for(self, runtime):
        return self.error is None and set(self.digests) == {label for label, _ in _modules(runtime)}


def _matches(runtime, torch, baseline):
    import time

    began = time.perf_counter()
    current = weights_digests(runtime, torch)
    return current == baseline, round(time.perf_counter() - began, 3)


def retire():
    """Ask Modal to send this container no further input (it exits after the current call)."""
    try:
        import modal
        import modal.experimental

        if modal.is_local():
            return False
        modal.experimental.stop_fetching_inputs()
        return True
    except Exception:  # noqa: BLE001  Outside a Modal container: nothing to retire.
        return False


def begin_call(key, *, retire_container=None):
    """``"reuse"`` (the resident runtime is verified for this call: skip the models Volume reload) or ``"cold"`` (no
    runtime is resident any more: reload the Volume and load with every file check). Runs before the models Volume
    reload and before any customer data is read. Raises ``WarmStateError`` after retiring a container that still holds
    GPU memory, saw a GPU fault, or whose CUDA context is broken."""
    from .fault import DEVICE_FAULT

    retire_container = retire if retire_container is None else retire_container
    STATE.pop("granted", None)
    if DEVICE_FAULT.is_set():
        STATE.clear()
        retire_container()
        raise WarmStateError("This container saw a GPU fault")
    torch = _torch()
    if STATE.get("key") == key:
        try:
            held = allocated(torch)
            same, seconds = _matches(STATE["runtime"], torch, STATE["baseline"])
            if held is not None and held > STATE["allocated"] + LEAK_BYTES:
                reason = "gpu_memory_grew"
            elif not same:
                reason = "weights_changed"
            else:
                STATE["granted"] = True
                STATE["reuses"] = STATE.get("reuses", 0) + 1
                _log(action="reuse", allocated_mb=_mb(held), reserved_mb=_mb(reserved(torch)),
                     checksum_seconds=seconds, reuses=STATE["reuses"])
                return "reuse"
        except Exception as exc:  # noqa: BLE001  Unverifiable: never reuse it.
            reason = f"check_failed_{type(exc).__name__}"
        _log(action="reject", reason=reason)
    elif STATE:
        _log(action="reject", reason="key_changed")
    had = bool(STATE)
    STATE.clear()
    gc.collect()
    try:
        _empty_cache(torch)
        held = allocated(torch)
    except Exception as exc:  # noqa: BLE001  A broken CUDA context cannot serve another call.
        retire_container()
        raise WarmStateError(f"CUDA context unusable ({type(exc).__name__})") from None
    if had or held is not None:
        _log(action="release", allocated_mb=_mb(held), reserved_mb=_mb(reserved(torch)))
    if held is not None and held > LEAK_BYTES:
        retire_container()
        raise WarmStateError("GPU memory is still held after the runtime was released")
    return "cold"


def granted(key):
    """True only for the runtime that ``begin_call`` verified for the current call."""
    return STATE.get("granted") is True and STATE.get("key") == key


def drop():
    """Forget the resident runtime without touching CUDA (a call failed; ``begin_call`` frees and checks later)."""
    STATE.clear()


def keep(key, deps, runtime, triton=None, baseline=None):
    """Keep the runtime of a call that completed, only if its tensors still equal the baseline taken right after its
    verified load (``Baseline``). The end of a job is never a new trusted state."""
    reused = STATE.get("reuses", 0) if STATE.get("runtime") is runtime else 0
    STATE.clear()
    torch = _torch()
    try:
        if baseline is None or not baseline.complete_for(runtime):
            raise ValueError("no_verified_baseline")
        gc.collect()
        _empty_cache(torch)
        same, seconds = _matches(runtime, torch, baseline.digests)
        if not same:
            raise ValueError("weights_changed_during_job")
        held = allocated(torch)
    except Exception as exc:  # noqa: BLE001  A runtime that cannot be verified later is not kept.
        reason = str(exc) if str(exc) in ("no_verified_baseline", "weights_changed_during_job") else type(exc).__name__
        _log(action="not_kept", reason=reason)
        return False
    STATE.update(key=key, deps=deps, runtime=runtime, triton=triton, baseline=dict(baseline.digests),
                 allocated=held or 0, reuses=reused)
    _log(action="keep", allocated_mb=_mb(held), reserved_mb=_mb(reserved(torch)), checksum_seconds=seconds,
         baseline_seconds=round(baseline.seconds, 3))
    return True


def triton_dir(*, fresh):
    """The container's Triton cache directory while warm reuse is on (compiler artefacts only, no customer data).
    A cold load starts it empty so it holds exactly the restored, verified generation plus what this container
    compiles; a reused runtime keeps using it, so nothing is restored again."""
    path = Path(tempfile.gettempdir()) / TRITON_DIR
    if fresh:
        shutil.rmtree(path, ignore_errors=True)
    return path
