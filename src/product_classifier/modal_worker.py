"""Execute one submitted C05 attempt with durable Modal claims and ZIP receipts."""

import json
import os
import platform
import re
import tempfile
import time
from contextlib import contextmanager, nullcontext
from pathlib import Path
from types import SimpleNamespace

from .linux_worker import bounded_read, run_attempt, validate_attempt
from .modal_backend import TARGET, attempt_key
from .modal_response import validate_json_values
from .production import INPUT_LIMIT, ProductionConfig
from .production_artifacts import ARTIFACT_LIMIT, engine_config, publish, read_artifact
from .production_worker import prepare_runtime
from .remote_artifacts import json_bytes, sha256
from .runtime_v2 import MODEL_REVISIONS, load_runtime


PREFLIGHT_KEYS = ("preflight", "preflight-hf03", "preflight-hf04")
PREFLIGHT_TORCH_VERSION = "2.11.0+cu130"
STAGES = {
    "cache_reload": "Could not reload the model Volume.",
    "claim": "Could not reserve the diagnostic attempt.",
    "runtime_check": "Pinned Python, PyTorch, CUDA or single T4 check failed.",
    "cuda_smoke": "The CUDA:0 matrix check failed.",
    "runtime_dependencies": "C05 dependency check or setup failed.",
    "qwen_download": "Could not obtain the pinned Qwen snapshot.",
    "clip_download": "Could not obtain the pinned CLIP snapshot.",
    "qwen_cache_verify": "Qwen snapshot layout, revision or checksum check failed.",
    "clip_cache_verify": "CLIP snapshot layout, revision or checksum check failed.",
    "yunet_prepare": "YuNet download, checksum or staging failed.",
    "rapidocr_prepare": "RapidOCR download, checksum or staging failed.",
    "model_initialize": "Qwen NF4 or one of the three CPU helpers did not initialize.",
    "result": "Could not assemble the preflight result.",
    "cache_commit": "Could not commit the model Volume.",
    "preflight": "Preflight failed outside a timed step.",
}
SAFE_DETAILS = {
    "Unexpected model revision cache path", "Expected pinned weight files",
    "Unexpected model cache object", "Unexpected shared model cache object",
    "Model weights require SHA-256 cache objects", "Model cache checksum mismatch",
    "Model artifact checksum mismatch", "RapidOCR model checksum mismatch",
    "Qwen did not load in 4-bit mode", "YuNet initialization failed",
}


class PreflightDiagnostics:
    def __init__(self):
        self.steps = []

    @contextmanager
    def stage(self, name):
        begin = time.monotonic()
        step = {"stage": name, "status": "OK"}
        try:
            yield
        except Exception as exc:
            step.update(self.failure(name, exc))
            raise
        finally:
            step["elapsed_seconds"] = round(time.monotonic() - begin, 3)
            self.steps.append(step)

    @staticmethod
    def failure(name, exc):
        kind = type(exc).__name__
        detail = exc.args[0] if len(exc.args) == 1 else None
        return {"stage": name, "status": "FAILED",
                "error_type": kind if re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,63}", kind) else "Exception",
                "message": detail if type(detail) is str and detail in SAFE_DETAILS else STAGES[name]}


def preflight(cache, *, stage=nullcontext):
    with stage("runtime_check"):
        import torch

        device = torch.cuda.get_device_name(0) if torch.cuda.is_available() and torch.cuda.device_count() == 1 else ""
        if (platform.python_version() != "3.13.16" or torch.__version__ != PREFLIGHT_TORCH_VERSION
                or torch.version.cuda != "13.0" or "T4" not in device):
            raise RuntimeError("Expected the pinned single T4 CUDA runtime")
    with stage("cuda_smoke"):
        tile = torch.ones((8, 8), device="cuda:0", dtype=torch.float16)
        if (tile @ tile).sum().item() != 512:
            raise RuntimeError("CUDA smoke check failed")
    with tempfile.TemporaryDirectory() as folder:
        job = {"qwen_devices": [0], "input_sha256": "preflight"}
        runtime = prepare_runtime(Path(folder), job, helper_cache=cache / "helpers", verify_hf_cache=True, stage=stage)
        with stage("model_initialize"):
            loaded = load_runtime(engine_config(job, Path(folder) / "models").runtime)
            if loaded.devices != (0,) or loaded.fallback or len(loaded.helpers) != 3 or any(h is None for h in loaded.helpers):
                raise RuntimeError("All four pinned models must initialize")
    with stage("result"):
        runtime = preflight_runtime_values(runtime)
        return {"status": "PASS", "device": device, "runtime": runtime, "models": MODEL_REVISIONS}


def preflight_runtime_values(runtime):
    # TorchVersion is a str subclass. Publish the checked pin, never the runtime object.
    if str.__eq__(PREFLIGHT_TORCH_VERSION, runtime["torch"]) is not True:
        raise ValueError("PyTorch metadata differs from the preflight pin")
    return dict(runtime, torch=PREFLIGHT_TORCH_VERSION)


def run_preflight(key, call_id, cache, volume, ledger):
    diagnostics = PreflightDiagnostics()
    stage = diagnostics.stage
    try:
        with stage("cache_reload"):
            volume.reload()
        with stage("claim"):
            claimed = ledger.put(key, call_id, skip_if_exists=True)
        if not claimed:
            return {"status": "duplicate_blocked", "stages": diagnostics.steps}
    except Exception:
        return dict(diagnostics.steps[-1], stages=diagnostics.steps)

    try:
        result = preflight(cache, stage=stage)
        validate_json_values(result)
    except Exception as exc:
        result = (diagnostics.steps[-1] if diagnostics.steps[-1]["status"] == "FAILED"
                  else diagnostics.failure("preflight", exc))
    try:
        with stage("cache_commit"):
            volume.commit()
    except Exception:
        if result["status"] == "PASS":
            result = diagnostics.steps[-1]
    return dict(result, stages=diagnostics.steps)


def verify_seed(root, job, data, checkpoint):
    parent = job.get("resume_from")
    seed = bounded_read(checkpoint, ARTIFACT_LIMIT)
    if not parent:
        if seed:
            raise ValueError("Unexpected checkpoint")
        return
    previous = root.parent / f"a{parent['attempt']}"
    prior_job = json.loads(bounded_read(previous / "attempt.json", INPUT_LIMIT))
    archive = previous / "result.zip"
    if sha256(bounded_read(archive, ARTIFACT_LIMIT)) != parent["archive_sha256"]:
        raise ValueError("Parent archive changed")
    summary, verified, _ = read_artifact(archive, prior_job, json.loads(data)["rows"])
    if (prior_job["job_id"] != job["job_id"] or prior_job["attempt"] != parent["attempt"]
            or prior_job["bundle_sha256"] != job["bundle_sha256"] or prior_job["input_sha256"] != job["input_sha256"]
            or summary["outcome"] != "PARTIAL" or seed != verified
            or summary["runtime"] != parent["runtime"] or summary["engine_job_id"] != parent["engine_job_id"]):
        raise ValueError("Resume does not match the committed parent")


def execute(key, call_id, root, jobs, cache, ledger, config):
    if not re.fullmatch(r"[0-9a-f]{16}/a[1-9][0-9]{0,3}", key):
        raise ValueError("Invalid attempt key")
    jobs.reload()
    folder = root / key
    job = json.loads(bounded_read(folder / "attempt.json", INPUT_LIMIT))
    identity = {"key": key, "input_sha256": job["input_sha256"], "call_id": call_id,
                "function_id": job["modal_function_id"]}
    running = validate_json_values(dict(identity, state="RUNNING"))
    if (folder / "started.json").exists() or not ledger.put(f"run:{key}", running, skip_if_exists=True):
        return {"status": "duplicate_blocked"}
    (folder / "started.json").write_bytes(json_bytes(running))
    jobs.commit()
    receipt = dict(identity, state="FAILED")
    try:
        if (attempt_key(job) != key or config.provider != "modal"
                or job["modal_deployment"] != {"app": config.modal_app, "environment": config.modal_environment}
                or ledger.get(f"submit:{key}") != job["input_sha256"]):
            raise ValueError("Attempt does not match authorized Modal scope")
        data = bounded_read(folder / "input.json", INPUT_LIMIT)
        validate_attempt(job, data, config, target=TARGET)
        checkpoint = folder / "resume.sqlite3"
        with tempfile.TemporaryDirectory(prefix="c05-modal-") as temporary:
            work = Path(temporary)
            local = work / "result.zip"
            try:
                verify_seed(folder, job, data, checkpoint)
            except (OSError, ValueError, KeyError) as exc:
                publish(local, job, error_type=type(exc).__name__)
            else:
                run_attempt(SimpleNamespace(work_dir=work / "work", checkpoint=checkpoint,
                                            helper_cache=cache / "helpers"), local, job, data, verify_hf_cache=True)
            read_artifact(local, job, json.loads(data)["rows"])
            artifact = bounded_read(local, ARTIFACT_LIMIT)
        output = folder / "result.tmp"
        output.write_bytes(artifact)
        output.replace(folder / "result.zip")
        jobs.commit()
        receipt.update(state="OUTPUT_READY", artifact_sha256=sha256(artifact))
    except Exception as exc:
        receipt["error_type"] = type(exc).__name__
    (folder / "receipt.json").write_bytes(json_bytes(validate_json_values(receipt)))
    jobs.commit()
    ledger.put(f"run:{key}", receipt)
    return {"status": receipt["state"]}
