"""Faster worker model initialization (opt-in with PC_ENGINE=fast). Same checks, overlapped instead of serial.

Original order: dependency check -> Hub round trips -> verify every weight hash -> load Qwen -> load helpers.
Here the weight-hash verification and the helper load run while Qwen loads; nothing is used before every
check has passed (``fast_load`` raises before returning a runtime), and a first run with no cached weights
falls back to the normal download path.
"""

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path

from ..config import CLIP_ID, MODEL_ID
from ..runtime_v2 import CLIP_REV, QWEN_REV, QwenV2Adapter, Runtime, _load_qwen, load_helpers, select_devices
from . import telemetry
from .precision import load_qwen
from .staged import blocks_reader, start_deferred

QWEN_PATTERNS = ["*.json", "*.jinja", "*.txt", "*.safetensors"]
# Set once the staged setup imported torch/transformers: other threads (the opt-in prewarm) import transformers only
# after it, so two threads never race on its lazy imports.
RUNTIME_IMPORTED = threading.Event()
CLIP_PATTERNS = ["*.json", "*.txt", "pytorch_model.bin", "model.safetensors"]


def _timer(timings, origin=None):
    """Accumulate stage durations; with ``origin``, also record when each stage first started (``<name>_at``,
    seconds since ``origin``), so the critical path of the setup can be read from the log."""
    @contextmanager
    def stage(name):
        tick = time.perf_counter()
        if origin is not None:
            timings.setdefault(f"{name}_at", tick - origin)
        try:
            yield
        finally:
            timings[name] = timings.get(name, 0.0) + time.perf_counter() - tick
    return stage


def load_runtime_parallel(config, timings=None, *, precision="nf4"):
    """``runtime_v2.load_runtime`` with the (CPU) helper load overlapped with the Qwen load.

    ``precision`` other than ``nf4`` loads the same pinned snapshot unquantized (see precision.py)."""
    import torch
    from transformers import (  # noqa: F401  Import once here so two threads never race on lazy imports.
        AutoModelForImageTextToText, AutoProcessor, BitsAndBytesConfig, CLIPModel, CLIPProcessor,
    )

    timings = timings if timings is not None else {}
    stage = _timer(timings)
    devices = select_devices(config, torch.cuda.device_count() if torch.cuda.is_available() else 0)
    for helper in (config.rapidocr_device, config.yunet_device, config.clip_device):
        if helper != "cpu" and int(helper.split(":")[1]) >= torch.cuda.device_count():
            raise RuntimeError("Requested helper device is unavailable")

    def helpers():
        with stage("helpers_load"):
            return load_helpers(config, torch)

    with ThreadPoolExecutor(1, thread_name_prefix="helpers") as pool:
        pending = pool.submit(helpers)
        workers, fallback = [], "device_unavailable" if devices != config.qwen_devices else None
        try:
            for device in devices:
                try:
                    with stage("qwen_load"):
                        workers.append(_load_qwen(torch, device, QwenV2Adapter) if precision == "nf4"
                                       else load_qwen(torch, device, precision, QwenV2Adapter))
                except torch.cuda.OutOfMemoryError:
                    if not workers or not config.allow_single_fallback:
                        raise
                    fallback = "secondary_oom"
                    break
            if fallback == "secondary_oom":
                with torch.cuda.device(devices[1]):
                    torch.cuda.empty_cache()
        finally:
            helper_set = pending.result()  # Always join so no thread outlives a failed load.
    actual = devices[:len(workers)]
    for device in actual:
        torch.cuda.synchronize(device)
    return Runtime(tuple(workers), helper_set, actual, fallback)


@contextmanager
def _timed_helpers():
    """Per-model load times inside ``load_helpers`` (RapidOCR, CLIP processor and model); YuNet and the CLIP text
    features are the remainder. Observation only: the same constructors run with the same arguments."""
    from contextlib import ExitStack

    with ExitStack() as stack:
        try:
            import rapidocr
            from transformers import CLIPModel, CLIPProcessor

            stack.enter_context(telemetry.timed_attribute(rapidocr, "RapidOCR", "load_rapidocr"))
            stack.enter_context(telemetry.timed_attribute(CLIPProcessor, "from_pretrained", "load_clip_processor"))
            stack.enter_context(telemetry.timed_attribute(CLIPModel, "from_pretrained", "load_clip_model"))
        except Exception:  # noqa: BLE001  Diagnostics only.
            pass
        yield


def align_cpu_threads(environ=None):
    """``PC_FAST_CPU_THREADS=auto`` (opt-in): torch and OpenCV use as many CPU threads as the container can actually
    run (cgroup quota and affinity), instead of their defaults sized for the host's cores. Unset: unchanged.
    Returns the thread count applied, or None. ONNX Runtime (RapidOCR) is configured in the job bundle and keeps
    its default."""
    import math
    import os

    environ = os.environ if environ is None else environ
    if environ.get("PC_ENGINE", "").strip() != "fast" or environ.get("PC_FAST_CPU_THREADS", "").strip() != "auto":
        return None
    import cv2
    import torch

    usable = telemetry.cpu_profile()["effective_cpus"] or 1
    threads = max(1, math.ceil(usable))
    torch.set_num_threads(threads)
    cv2.setNumThreads(threads)
    telemetry.record(cpu_threads_applied=threads)
    return threads


def _cached(hub, repo, revision):
    return (Path(hub) / f"models--{repo.replace('/', '--')}" / "snapshots" / revision).is_dir()


def fast_load(work, job, config, *, helper_cache, timings=None, precision="nf4", readers=0, staged=False,
              before_ready=(), on_ready=None, on_verified=None):
    """Return (dependency report, Runtime). Raises before returning if any integrity check fails.

    ``readers`` > 0 (PC_FAST_VERIFY_READERS): hash with parallel read-ahead and, when the weights are cached,
    start hashing before the dependency preparation. ``staged`` (PC_FAST_EARLY_FEATURES): return as soon as the
    helpers are loaded and their weights verified; the runtime's Qwen worker is then a ``DeferredQwen`` that becomes
    usable only after Qwen loaded, every weight hash passed and each ``before_ready`` callable returned. Same
    checks in every mode; only their scheduling differs.

    ``on_verified(worker, slot)`` (warm reuse, RC.28) runs for each loaded Qwen worker after every weight hash passed
    and before the worker is usable, so it sees exactly the verified weights and no customer row has used them yet."""
    from huggingface_hub import constants, snapshot_download

    from ..production_worker import YUNET_REV, _verify_hf_snapshot, prepare_runtime

    align_cpu_threads()
    timings = timings if timings is not None else {}
    began = time.perf_counter()
    stage = _timer(timings, began)
    hub = constants.HF_HUB_CACHE
    offline = (_cached(hub, MODEL_ID, QWEN_REV) and _cached(hub, CLIP_ID, CLIP_REV)
               and _cached(hub, "opencv/opencv_zoo", YUNET_REV))
    modern = bool(readers) or staged
    blocks = blocks_reader(readers)
    clip_verified = threading.Event()

    def verify(paths):
        telemetry.record(checksum_clip_bytes=telemetry.snapshot_bytes(paths[1]),
                         checksum_qwen_bytes=telemetry.snapshot_bytes(paths[0]))
        with stage("verify_overlapped"):
            if modern:  # CLIP (0.6 GB) first: CPU features may start once it passed; Qwen is used only later.
                with telemetry.step("checksum_clip"):
                    _verify_hf_snapshot(paths[1], CLIP_REV, workers=2, blocks=blocks)
                clip_verified.set()
                with telemetry.step("checksum_qwen"):
                    _verify_hf_snapshot(paths[0], QWEN_REV, workers=2, blocks=blocks)
            else:
                with telemetry.step("checksum_qwen"):
                    _verify_hf_snapshot(paths[0], QWEN_REV, workers=2)
                with telemetry.step("checksum_clip"):
                    _verify_hf_snapshot(paths[1], CLIP_REV, workers=2)
        telemetry.mark("checksum_done")  # Every pinned weight hash passed.

    def snapshot_paths():
        return (snapshot_download(MODEL_ID, revision=QWEN_REV, allow_patterns=QWEN_PATTERNS),
                snapshot_download(CLIP_ID, revision=CLIP_REV, allow_patterns=CLIP_PATTERNS))

    verifier = ThreadPoolExecutor(1, thread_name_prefix="verify")
    check = None
    previous = constants.HF_HUB_OFFLINE
    if offline:  # Everything is already in the weights Volume: skip the Hub round trips, never download.
        constants.HF_HUB_OFFLINE = True
    try:
        if offline and modern:  # Local paths only: hash while the dependencies are prepared.
            check = verifier.submit(verify, snapshot_paths())
        with stage("prepare"):
            deps = prepare_runtime(work, job, helper_cache=helper_cache, verify_hf_cache=False, stage=stage)
        if check is None:
            check = verifier.submit(verify, snapshot_paths())
    finally:
        constants.HF_HUB_OFFLINE = previous
        verifier.shutdown(wait=False)  # A submitted check still runs to completion; it is always joined below.
    timings["offline_from_cache"] = float(offline)
    runtime_config = config.runtime if hasattr(config, "runtime") else config
    if staged:
        runtime = _staged_runtime(runtime_config, timings, precision, check, clip_verified, before_ready,
                                  on_ready, began, on_verified)
        if runtime is not None:
            return deps, runtime
    try:
        runtime = load_runtime_parallel(runtime_config, timings, precision=precision)
    finally:
        check.result()  # A hash mismatch raises here, before any inference can use the weights.
    if on_verified is not None:
        for slot, worker in enumerate(runtime.workers):
            on_verified(worker, slot)
    for hook in before_ready:
        hook()
    if on_ready is not None:
        on_ready(timings)
    return deps, runtime


def _staged_runtime(config, timings, precision, check, clip_verified, before_ready, on_ready, began,
                    on_verified=None):
    """Helpers now, Qwen later (see ``fast_load``). None for a two-GPU runtime, which keeps the joint load."""
    stage = _timer(timings, began)
    with stage("runtime_imports"):  # Imports and CUDA initialization: measured, they precede the Qwen load.
        with telemetry.step("import_torch"):
            import torch
        with telemetry.step("import_transformers"):
            from transformers import (  # noqa: F401  Import once here so two threads never race on lazy imports.
                AutoModelForImageTextToText, AutoProcessor, BitsAndBytesConfig, CLIPModel, CLIPProcessor,
            )

        with telemetry.step("cuda_init"):
            devices = select_devices(config, torch.cuda.device_count() if torch.cuda.is_available() else 0)
    RUNTIME_IMPORTED.set()
    if len(devices) != 1:
        return None
    for helper in (config.rapidocr_device, config.yunet_device, config.clip_device):
        if helper != "cpu" and int(helper.split(":")[1]) >= torch.cuda.device_count():
            raise RuntimeError("Requested helper device is unavailable")
    device = devices[0]

    loaded = []

    def load():
        with stage("qwen_load"), telemetry.step("load_qwen"):
            worker = (_load_qwen(torch, device, QwenV2Adapter) if precision == "nf4"
                      else load_qwen(torch, device, precision, QwenV2Adapter))
        loaded.append(worker)
        return worker

    def report():
        timings["qwen_ready"] = time.perf_counter() - began
        if on_ready is not None:
            on_ready(timings)

    verified = (lambda: on_verified(loaded[0], 0),) if on_verified is not None else ()
    deferred = start_deferred(load, torch.cuda.OutOfMemoryError, after=(
        check.result,  # Every pinned weight hash, Qwen included.
        lambda: torch.cuda.synchronize(device),
        *verified,  # Warm reuse baseline: verified weights, not yet usable by any row.
        *before_ready, report))
    with stage("helpers_load"), telemetry.step("load_helpers"), _timed_helpers():
        helpers = load_helpers(config, torch)
    while not clip_verified.wait(0.05):  # Features use CLIP: never before its pinned hash passed.
        if check.done():
            check.result()  # Raises the mismatch; a passed check has always set the event first.
            break
    timings["helpers_ready"] = time.perf_counter() - began
    return Runtime((deferred,), helpers, (device,), "device_unavailable" if devices != config.qwen_devices else None)
