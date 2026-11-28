"""Execute one submitted C05 attempt with durable Modal claims and ZIP receipts."""

import json
import os
import platform
import re
import tempfile
from pathlib import Path
from types import SimpleNamespace

from .linux_worker import bounded_read, run_attempt, validate_attempt
from .modal_backend import TARGET, attempt_key
from .production import INPUT_LIMIT, ProductionConfig
from .production_artifacts import ARTIFACT_LIMIT, engine_config, publish, read_artifact
from .production_worker import prepare_runtime
from .remote_artifacts import json_bytes, sha256
from .runtime_v2 import MODEL_REVISIONS, load_runtime


def preflight(cache):
    import torch

    if (platform.python_version() != "3.13.16" or torch.__version__ != "2.11.0+cu130" or torch.version.cuda != "13.0"
            or not torch.cuda.is_available() or torch.cuda.device_count() != 1
            or "T4" not in torch.cuda.get_device_name(0)):
        raise RuntimeError("Expected the pinned single T4 CUDA runtime")
    tile = torch.ones((8, 8), device="cuda:0", dtype=torch.float16)
    if (tile @ tile).sum().item() != 512:
        raise RuntimeError("CUDA smoke check failed")
    with tempfile.TemporaryDirectory() as folder:
        job = {"qwen_devices": [0], "input_sha256": "preflight"}
        runtime = prepare_runtime(Path(folder), job, helper_cache=cache / "helpers", verify_hf_cache=True)
        loaded = load_runtime(engine_config(job, Path(folder) / "models").runtime)
        if loaded.devices != (0,) or loaded.fallback or len(loaded.helpers) != 3 or any(h is None for h in loaded.helpers):
            raise RuntimeError("All four pinned models must initialize")
    return {"device": torch.cuda.get_device_name(0), "runtime": runtime, "models": MODEL_REVISIONS}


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
    running = dict(identity, state="RUNNING")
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
    (folder / "receipt.json").write_bytes(json_bytes(receipt))
    jobs.commit()
    ledger.put(f"run:{key}", receipt)
    return {"status": receipt["state"]}
