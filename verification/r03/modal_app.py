"""Private Modal deployment for one supervised C05 T4 worker."""

import json
import os
from hmac import compare_digest
from pathlib import Path

import modal

from product_classifier.modal_backend import EXECUTION_LIMIT, STARTUP_LIMIT
from product_classifier.modal_connection import scope_sha
from product_classifier.modal_response import validate_json_values
from product_classifier.modal_worker import PREFLIGHT_KEYS, execute, run_preflight
from product_classifier.production import ProductionConfig
from product_classifier.production_worker import PACKAGES

NAME = os.environ.get("PC_MODAL_APP", "pc-c05-r03-v1")
ENVIRONMENT = os.environ.get("PC_MODAL_ENVIRONMENT", os.environ.get("MODAL_ENVIRONMENT", "main"))
app = modal.App(NAME)
jobs = modal.Volume.from_name(f"{NAME}-jobs", create_if_missing=True, environment_name=ENVIRONMENT)
cache = modal.Volume.from_name(f"{NAME}-models", create_if_missing=True, environment_name=ENVIRONMENT)
ledger = modal.Dict.from_name(f"{NAME}-attempts", create_if_missing=True, environment_name=ENVIRONMENT)
JOB_ROOT = Path("/c05-jobs")
CACHE = Path("/c05-models")
image = (modal.Image.debian_slim(python_version="3.13.16")
         .apt_install("libgl1", "libglib2.0-0")
         .pip_install("torch==2.11.0+cu130", "torchvision==0.26.0+cu130",
                      index_url="https://download.pytorch.org/whl/cu130")
         .run_commands(r"printf '%s\n' 'torch==2.11.0+cu130' 'torchvision==0.26.0+cu130' > /c05-constraints.txt")
         .pip_install("openpyxl==3.1.5", *(f"{name}=={version}" for name, version in PACKAGES.items()),
                      extra_options="--constraint /c05-constraints.txt")
         .run_commands("python -m pip check")
         .env({"HF_HOME": (CACHE / "hf").as_posix(), "CUDA_VISIBLE_DEVICES": "0",
               "PC_MODAL_APP": NAME, "PC_MODAL_ENVIRONMENT": ENVIRONMENT})
         .add_local_python_source("product_classifier", copy=True))

scope = modal.Secret.from_name(f"{NAME}-scope", environment_name=ENVIRONMENT)


@app.function(image=image, timeout=20, retries=0, max_containers=1, secrets=[scope])
def check_connection_scope(expected_sha256):
    """Read-only CPU check; return no Secret contents and mount no customer data."""
    try:
        cfg = ProductionConfig(**json.loads(os.environ["C05_MODAL_ADMIN_JSON"]))
        return (cfg.provider == "modal" and cfg.is_authorized()
                and (cfg.modal_app, cfg.modal_environment) == (NAME, ENVIRONMENT)
                and type(expected_sha256) is str and len(expected_sha256) == 64
                and compare_digest(scope_sha(cfg), expected_sha256))
    except (KeyError, TypeError, ValueError):
        return False


@app.function(image=image, gpu="T4", cpu=2.0, memory=8192, min_containers=0, max_containers=1,
              buffer_containers=0, scaledown_window=10, retries=0, timeout=EXECUTION_LIMIT,
              startup_timeout=STARTUP_LIMIT, volumes={JOB_ROOT.as_posix(): jobs, CACHE.as_posix(): cache},
              secrets=[scope])
def run_gpu(key):
    os.umask(0o077)
    if key in PREFLIGHT_KEYS:
        return validate_json_values(run_preflight(key, modal.current_function_call_id(), CACHE, cache, ledger))
    cache.reload()
    try:
        config = ProductionConfig(**json.loads(os.environ["C05_MODAL_ADMIN_JSON"]))
        if (config.modal_app, config.modal_environment) != (NAME, ENVIRONMENT):
            raise ValueError("Wrong deployment scope")
        return validate_json_values(execute(key, modal.current_function_call_id(), JOB_ROOT, jobs, CACHE, ledger, config))
    except Exception as exc:
        # Return only an exception type. Never log credential, private input or provider error bodies.
        return {"status": "FAILED", "error_type": type(exc).__name__}
    finally:
        cache.commit()
