"""RC.28: a GPU fault is never published as a successful job (Modal worker only; not part of the job bundle).

Staging deployment 4, third warm call: every Qwen call failed (QWEN_ERROR, also the one-row retries) and the job still
ended COMPLETED with 21/21 failed rows. A failed GPU is a device failure, not a row result:

* ``FaultGate`` is the engine's ``profile`` (a seam the bundled engines already have: every Qwen, CLIP, OCR and face
  call and every checkpoint write runs inside one of its spans). A span left by a CUDA error, or by an out-of-memory
  error for one image at the smallest retry size (512 px; ``ClassifierV2._infer`` retries 768 px once at 512 px), marks
  the container faulty before the row result exists. From then on the next checkpoint write raises ``DeviceFault``,
  so no row computed after the fault is ever written; the engine ends FAILED.
* The background worker then fails the call without publishing. Modal's bounded retry (``retries=3``; the worker
  allows at most ``MAX_EXECUTIONS`` executions) resumes the same call id from the last verified checkpoint, on a fresh
  container: the faulty one is retired (``warm.retire``) and refuses any further call.
"""
from __future__ import annotations

import re
from contextlib import contextmanager
from threading import Event

DEVICE_FAULT = Event()  # Per process (= per Modal container).
SMALLEST_RETRY_LIMIT = 512
FAULT = {}  # stage and error type of the first fault, for the log.
_CUDA_ERROR = re.compile(r"CUDA error|CUBLAS_STATUS_|CUDNN_STATUS_|cuDNN error|device-side assert|illegal memory access")


class DeviceFault(RuntimeError):
    """The GPU failed; rows computed after it are not trustworthy and are never written."""


def is_device_error(exc, image_limit=None):
    name = type(exc).__name__
    if name == "AcceleratorError" or _CUDA_ERROR.search(str(exc)):
        return True
    return name == "OutOfMemoryError" and image_limit is not None and image_limit <= SMALLEST_RETRY_LIMIT


def mark(stage, exc):
    if not DEVICE_FAULT.is_set():
        FAULT.update(stage=stage, error=type(exc).__name__)
    DEVICE_FAULT.set()


class FaultGate:
    """Engine profile that records nothing but GPU faults (see module doc)."""

    def __init__(self):
        self.errors = []

    @contextmanager
    def span(self, stage, **fields):
        if stage == "checkpoint" and DEVICE_FAULT.is_set():
            raise DeviceFault(f"GPU fault during {FAULT.get('stage')} ({FAULT.get('error')}); no row is written")
        try:
            yield
        except BaseException as exc:
            if is_device_error(exc, fields.get("image_limit")):
                mark(stage, exc)
            raise

    def mark(self, *args, **kwargs):  # The frozen V2 engine also records queue marks; nothing to keep here.
        return None

    def record_engine_error(self, exc):
        self.errors.append(type(exc).__name__)
