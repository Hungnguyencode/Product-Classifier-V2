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
  again. Instead, a bitwise checksum of every Qwen and CLIP tensor is taken when the runtime is kept and must match
  again before each reuse; any difference, or a failure to compute it, releases the runtime and the call loads cold
  with the full file verification.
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

STATE = {}  # key, deps, runtime, triton, weights, allocated, granted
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


def _empty_cache(torch):
    if torch is not None and torch.cuda.is_available() and torch.cuda.is_initialized():
        torch.cuda.empty_cache()


def _modules(runtime):
    for slot, worker in enumerate(runtime.workers):
        ready = getattr(worker, "ready", None)  # A staged DeferredQwen: the loaded, verified worker (or its error).
        worker = ready() if callable(ready) else worker
        model = getattr(worker, "model", None)
        if model is not None and hasattr(model, "named_parameters"):
            yield f"qwen{slot}", model
    for helper in runtime.helpers:
        model = getattr(helper, "model", None)
        if model is not None and hasattr(model, "named_parameters"):
            yield type(helper).__name__, model


def _checksum(torch, tensor):
    data = tensor.detach()
    if data.numel() == 0:
        return 0
    raw = data.contiguous().reshape(-1).view(torch.uint8)
    words = raw.view(torch.int32) if raw.numel() % 4 == 0 else raw
    return sum(int(words[start:start + CHUNK_WORDS].sum(dtype=torch.int64))
               for start in range(0, words.numel(), CHUNK_WORDS))


def weights_digest(runtime, torch):
    """Bitwise checksum of every parameter and buffer of the Qwen worker(s) and of CLIP (names, shapes, dtypes and
    an exact integer sum of the raw bytes per tensor). Detects any change of a resident weight between calls."""
    digest, tensors = hashlib.sha256(), 0
    for label, module in _modules(runtime):
        for name, tensor in (*module.named_parameters(), *module.named_buffers()):
            digest.update(f"{label}/{name}/{tuple(tensor.shape)}/{tensor.dtype}/{_checksum(torch, tensor)}\n".encode())
            tensors += 1
    if not tensors:
        raise ValueError("No model tensor to verify")
    return digest.hexdigest()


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
    GPU memory or whose CUDA context is broken."""
    retire_container = retire if retire_container is None else retire_container
    STATE.pop("granted", None)
    torch = _torch()
    if STATE.get("key") == key:
        try:
            held = allocated(torch)
            if held is not None and held > STATE["allocated"] + LEAK_BYTES:
                reason = "gpu_memory_grew"
            elif weights_digest(STATE["runtime"], torch) != STATE["weights"]:
                reason = "weights_changed"
            else:
                STATE["granted"] = True
                _log(action="reuse", allocated_mb=_mb(held))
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
        _log(action="release", allocated_mb=_mb(held))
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


def keep(key, deps, runtime, triton=None):
    """Keep the runtime of a call that completed. Its checksum and the GPU memory it holds are recorded now."""
    STATE.clear()
    torch = _torch()
    try:
        gc.collect()
        _empty_cache(torch)
        weights = weights_digest(runtime, torch)
        held = allocated(torch)
    except Exception as exc:  # noqa: BLE001  A runtime that cannot be verified later is not kept.
        _log(action="not_kept", reason=type(exc).__name__)
        return False
    STATE.update(key=key, deps=deps, runtime=runtime, triton=triton, weights=weights, allocated=held or 0)
    _log(action="keep", allocated_mb=_mb(held))
    return True


def triton_dir(*, fresh):
    """The container's Triton cache directory while warm reuse is on (compiler artefacts only, no customer data).
    A cold load starts it empty so it holds exactly the restored, verified generation plus what this container
    compiles; a reused runtime keeps using it, so nothing is restored again."""
    path = Path(tempfile.gettempdir()) / TRITON_DIR
    if fresh:
        shutil.rmtree(path, ignore_errors=True)
    return path
