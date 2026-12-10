"""Packaged Modal App entrypoint reusing the exact C05 T4 worker runtime.

This module mirrors ``verification/r03/modal_app.py`` at module global scope so
that Modal deploys non-serialized functions imported cleanly as
``product_classifier.modal_app_entry`` inside the remote Python 3.13 container,
even when deployed from a frozen Windows PyInstaller executable (Python 3.12).
"""

import json
import os
import sys
import time
from datetime import datetime, timezone

_IMPORTED_AT = time.time()  # Container telemetry (PC_CONTAINER): when this process reached the app module.
_CALLS = [0]
from hmac import compare_digest
from pathlib import Path

import modal

from product_classifier import deploy_config
from product_classifier.modal_backend import BACKGROUND_INTERRUPTED, EXECUTION_LIMIT, STARTUP_LIMIT
from product_classifier.modal_background import CALL_SECONDS, JOB_SECONDS, execute_background
from product_classifier.modal_connection import scope_sha
from product_classifier.modal_response import validate_json_values
from product_classifier.modal_worker import PREFLIGHT_KEYS, execute, run_preflight
from product_classifier.production import ProductionConfig, worker_bundle_sha256, worker_compatibility_sha256
from product_classifier.production_worker import PACKAGES


def resolve_package_source_dir() -> Path:
    """Locate real ``product_classifier`` .py sources (source tree or frozen _MEIPASS)."""
    override = os.environ.get("PC_MODAL_SOURCE_DIR", "").strip()
    if override and not getattr(sys, "frozen", False):
        candidate = Path(override)
        if (candidate / "modal_worker.py").is_file() and (candidate / "modal_app_entry.py").is_file():
            return candidate
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        candidate = Path(sys._MEIPASS) / "product_classifier"
        if (candidate / "modal_worker.py").is_file() and (candidate / "modal_app_entry.py").is_file():
            return candidate
    candidate = Path(__file__).resolve().parent
    if (candidate / "modal_worker.py").is_file() and (candidate / "modal_app_entry.py").is_file():
        return candidate
    raise RuntimeError("Packaged product_classifier worker source files were not found.")


NAME = os.environ.get("PC_MODAL_APP", "pc-c05-r03-v1")
ENVIRONMENT = os.environ.get("PC_MODAL_ENVIRONMENT", os.environ.get("MODAL_ENVIRONMENT", "main"))
JOB_ROOT = Path("/c05-jobs")
CACHE = Path("/c05-models")

app = modal.App(NAME)
jobs = modal.Volume.from_name(f"{NAME}-jobs", create_if_missing=True, environment_name=ENVIRONMENT)
cache = modal.Volume.from_name(f"{NAME}-models", create_if_missing=True, environment_name=ENVIRONMENT)
ledger = modal.Dict.from_name(f"{NAME}-attempts", create_if_missing=True, environment_name=ENVIRONMENT)

_SOURCE_DIR = resolve_package_source_dir()
# Opt-in fast-engine deployment choices (read at "Cập nhật AI" time; validated, ignored unless PC_ENGINE=fast).
# The rules live in deploy_config.py so the Desktop computes the same digest of what is baked into the image.
_FAST = deploy_config.wants_fast(os.environ)
_FAST_CHOICES = deploy_config.CHOICES
_FAST_ENV = deploy_config.choices(os.environ)
GPU = _FAST_ENV.get("PC_MODAL_GPU", "T4")
# Background worker only. Defaults are the released values (2 CPU, 10 s scaledown); a longer window is billed idle
# GPU time, bounded by the chosen value, and only useful together with PC_FAST_WARM_REUSE=1.
BACKGROUND_CPU = float(_FAST_ENV.get("PC_MODAL_CPU", "2"))
BACKGROUND_SCALEDOWN = int(_FAST_ENV.get("PC_MODAL_WARM_SECONDS", "10"))
if _FAST_ENV.get("PC_FAST_PRECISION") == "bf16" and GPU != "L4":
    raise RuntimeError("PC_FAST_PRECISION=bf16 requires PC_MODAL_GPU=L4 (T4 has no bf16 support)")
if _FAST_ENV.get("PC_FAST_TRITON_CACHE") == "1" and _FAST_ENV.get("PC_FAST_KERNELS") != "fla":
    raise RuntimeError("PC_FAST_TRITON_CACHE=1 requires PC_FAST_KERNELS=fla (it only caches the fla Triton kernels)")
# flash-linear-attention: MIT, pinned and hash-checked wheels (pure Python + Triton, no CUDA build).
FLA_REQUIREMENTS = (
    "flash-linear-attention==0.6.1 --hash=sha256:9857672d954e3ac6e496b23c310a23bb9485eafecdcd66300962085a2dcc6633",
    "fla-core==0.6.1 --hash=sha256:e8834fdee5f7886e9bc71923916d0e6c3bb2a3ff8ce4538dcc16d1f4190f2dd7",
    "einops==0.8.1 --hash=sha256:919387eb55330f5757c6bea9165c5ff5cfe63a642682ea788a6d472576d81737",
)
_packages = (
    modal.Image.debian_slim(python_version="3.13.16")
    .apt_install("libgl1", "libglib2.0-0")
    .pip_install(
        "torch==2.11.0+cu130",
        "torchvision==0.26.0+cu130",
        index_url="https://download.pytorch.org/whl/cu130",
    )
    .run_commands(r"printf '%s\n' 'torch==2.11.0+cu130' 'torchvision==0.26.0+cu130' > /c05-constraints.txt")
    .pip_install(
        "openpyxl==3.1.5",
        *(f"{name}=={version}" for name, version in PACKAGES.items()),
        extra_options="--constraint /c05-constraints.txt",
    )
    .run_commands("python -m pip check")
)
if _FAST_ENV.get("PC_FAST_KERNELS") == "fla":  # Default images keep exactly the layers above.
    _packages = _packages.run_commands(
        r"printf '%s\n' " + " ".join(f"'{line}'" for line in FLA_REQUIREMENTS) + " > /c05-fla.txt",
        "python -m pip install --no-deps --require-hashes -r /c05-fla.txt",
        "python -m pip check",
    )
# Opt-in at deploy time (PC_ENGINE=fast). Unset leaves the image environment unchanged (frozen V2).
FAST_IMAGE_ENV = deploy_config.image_environment(os.environ)
# Digest of FAST_IMAGE_ENV, so the Desktop can tell whether the deployed image carries the configuration it expects
# (the code fingerprint alone cannot). Default deployments bake nothing and keep exactly their former image.
_DEPLOY_CONFIG = deploy_config.config_sha256(FAST_IMAGE_ENV)
CONFIG_IMAGE_ENV = {deploy_config.CONFIG_ENV: _DEPLOY_CONFIG} if _DEPLOY_CONFIG else {}
image = (
    _packages
    .env(
        {
            "HF_HOME": (CACHE / "hf").as_posix(),
            "CUDA_VISIBLE_DEVICES": "0",
            "PC_MODAL_APP": NAME,
            "PC_MODAL_ENVIRONMENT": ENVIRONMENT,
            **FAST_IMAGE_ENV,
            **CONFIG_IMAGE_ENV,
        }
    )
    .add_local_dir(
        _SOURCE_DIR,
        "/root/product_classifier",
        copy=True,
        ignore=[
            "__pycache__",
            "*.pyc",
            "*.pyo",
            "ui_assets",
            "local_ui.py",
            "ui_backend.py",
            "modal_onboarding.py",
        ],
    )
)

scope = modal.Secret.from_name(f"{NAME}-scope", environment_name=ENVIRONMENT)


def process_started_at(proc=Path("/proc")):
    """Epoch at which this container process started (Linux /proc), or None. Telemetry only."""
    try:
        boot = next(float(line.split()[1]) for line in (proc / "stat").read_text().splitlines()
                    if line.startswith("btime "))
        # Field 22 of /proc/self/stat (after the parenthesised command name) is the start time in clock ticks.
        ticks = float((proc / "self" / "stat").read_text().rsplit(")", 1)[1].split()[19])
        return round(boot + ticks / os.sysconf("SC_CLK_TCK"), 3)
    except (OSError, ValueError, IndexError, StopIteration, AttributeError):
        return None


def container_timing(call_index, now=None):
    """When the process started, imported the app and began this call: separates provider queueing (spawn ->
    process start, measured against the Desktop's own spawn time) from Python start-up and from the call itself.
    Timestamps and a counter only: no input, scope or credential."""
    return {"call_index": call_index, "process_started_at": process_started_at(),
            "imported_at": round(_IMPORTED_AT, 3), "call_started_at": round(time.time() if now is None else now, 3)}


def _scope_is_current(config):
    if not config.written_approval.startswith("audit-"):
        return True  # Existing externally approved worker scopes retain their contract.
    expiry = datetime.fromisoformat(os.environ["C05_MODAL_SCOPE_EXPIRES_AT"])
    return expiry.tzinfo is not None and expiry > datetime.now(timezone.utc)


@app.function(image=image, timeout=20, retries=0, max_containers=1, single_use_containers=True,
              secrets=[scope], include_source=False)
def check_connection_scope(expected_sha256, expected_worker_sha256=None, expected_bundle_sha256=None,
                           expected_config_sha256=None):
    """Read-only CPU check; return no Secret contents and mount no customer data."""
    try:
        cfg = ProductionConfig(**json.loads(os.environ["C05_MODAL_ADMIN_JSON"]))
        scope_ok = (
            cfg.provider == "modal"
            and cfg.is_authorized()
            and _scope_is_current(cfg)
            and (cfg.modal_app, cfg.modal_environment) == (NAME, ENVIRONMENT)
            and type(expected_sha256) is str
            and len(expected_sha256) == 64
            and compare_digest(scope_sha(cfg), expected_sha256)
        )
        if not scope_ok:
            return False
        if expected_worker_sha256 is None:
            return expected_bundle_sha256 is None and expected_config_sha256 is None
        return (
            type(expected_worker_sha256) is str
            and len(expected_worker_sha256) == 64
            and compare_digest(worker_compatibility_sha256(), expected_worker_sha256)
            and (expected_bundle_sha256 is None or type(expected_bundle_sha256) is str
                 and compare_digest(worker_bundle_sha256(), expected_bundle_sha256))
            # The image's baked configuration (None-valued on a default image): only checked when asked for.
            and (expected_config_sha256 is None or type(expected_config_sha256) is str
                 and compare_digest(os.environ.get(deploy_config.CONFIG_ENV, ""), expected_config_sha256))
        )
    except (KeyError, TypeError, ValueError):
        return False


@app.function(
    image=image,
    gpu="T4",
    cpu=2.0,
    memory=8192,
    min_containers=0,
    max_containers=1,
    buffer_containers=0,
    scaledown_window=10,
    retries=0,
    timeout=EXECUTION_LIMIT,
    startup_timeout=STARTUP_LIMIT,
    volumes={JOB_ROOT.as_posix(): jobs, CACHE.as_posix(): cache},
    secrets=[scope],
    include_source=False,
)
def run_gpu(key):
    os.umask(0o077)
    if key in PREFLIGHT_KEYS:
        return validate_json_values(run_preflight(key, modal.current_function_call_id(), CACHE, cache, ledger))
    cache.reload()
    try:
        config = ProductionConfig(**json.loads(os.environ["C05_MODAL_ADMIN_JSON"]))
        if (config.modal_app, config.modal_environment) != (NAME, ENVIRONMENT) or not _scope_is_current(config):
            raise ValueError("Wrong deployment scope")
        return validate_json_values(
            execute(key, modal.current_function_call_id(), JOB_ROOT, jobs, CACHE, ledger, config)
        )
    except Exception as exc:
        # Return only an exception type. Never log credential, private input or provider error bodies.
        return {"status": "FAILED", "error_type": type(exc).__name__}
    finally:
        cache.commit()


@app.function(
    image=image, gpu=GPU, cpu=BACKGROUND_CPU, memory=8192, min_containers=0, max_containers=1,
    buffer_containers=0, scaledown_window=BACKGROUND_SCALEDOWN, retries=modal.Retries(max_retries=3, max_delay=30),
    timeout=CALL_SECONDS, startup_timeout=STARTUP_LIMIT, include_source=False,
    volumes={JOB_ROOT.as_posix(): jobs, CACHE.as_posix(): cache}, secrets=[scope],
)
def run_background(key):
    os.umask(0o077)
    _CALLS[0] += 1
    print("PC_CONTAINER", json.dumps(container_timing(_CALLS[0])), flush=True)
    config = ProductionConfig(**json.loads(os.environ["C05_MODAL_ADMIN_JSON"]))
    expected = scope_sha(config)

    def verify_current(expected_scope):
        return expected_scope == expected and check_connection_scope.remote(expected_scope, worker_compatibility_sha256())

    try:
        return validate_json_values(execute_background(
            key, modal.current_function_call_id(), JOB_ROOT, jobs, CACHE, cache, ledger, config, verify_current,
            max_seconds=int(os.environ.get("C05_MODAL_BACKGROUND_MAX_SECONDS", JOB_SECONDS)),
        ))
    except Exception as exc:
        # The provider can replace the container and retry. Keep arbitrary exception details off the wire.
        raise RuntimeError(f"{BACKGROUND_INTERRUPTED} ({type(exc).__name__})") from None
