"""Deployment configuration of the Modal worker image and its fingerprint (PERFORMANCE_OPTIMIZATION.md section 18).

The worker's behaviour depends on environment variables that are baked into the Modal image when "Cập nhật AI"
deploys it (``modal_app_entry``). The worker *code* fingerprint (``worker_compatibility_sha256``) hashes sources
only, so changing a variable such as ``PC_RECOVERY_POLICY`` without changing code left the fingerprints equal:
Update AI answered ``UPDATE_NOT_REQUIRED`` and the old image kept running (job 797cff41ef1541be ran ``full`` while
``adaptive`` was intended).

This module is the single definition of "which variables are baked and with which values". It is pure (no Modal
SDK, no I/O) so the Desktop client and the deployed image compute the same digest from the same rules:

* ``image_environment(environ)``  the variables that ``modal_app_entry`` puts in the image (unchanged semantics);
* ``config_sha256(image_env)``    digest of exactly that mapping; baked into the image as ``PC_DEPLOY_CONFIG_SHA256``;
* ``describe(environ)``           what is applied, and which set variables are ignored and why.

Only a Desktop that asks for the fast engine (``PC_ENGINE=fast``) expresses a deployment configuration; without it
nothing is baked, nothing is compared, and every released behaviour stays exactly as before.
"""

import hashlib
import json

CONFIG_ENV = "PC_DEPLOY_CONFIG_SHA256"

CHOICES = {
    "PC_MODAL_GPU": ("T4", "L4"), "PC_FAST_PRECISION": ("nf4", "fp16", "bf16"), "PC_FAST_KERNELS": ("fla",),
    "PC_FAST_TRITON_CACHE": ("1",), "PC_FAST_CARRY": ("0", "1"),
    "PC_FAST_LARGE_DOWNLOADS": tuple(str(n) for n in range(9)),
    "PC_RECOVERY_POLICY": ("full", "adaptive"), "PC_FAST_REUSE_MB": ("0", "64", "128", "256", "512"),
    # Section 17 (L4 latency): staged setup, parallel weight-hash reads, bounded warm reuse, CPU count.
    "PC_FAST_EARLY_FEATURES": ("0", "1"), "PC_FAST_VERIFY_READERS": ("0", *(str(n) for n in range(2, 17))),
    "PC_FAST_WARM_REUSE": ("0", "1"), "PC_MODAL_WARM_SECONDS": ("10", "30", "60", "120", "180", "300"),
    "PC_MODAL_CPU": ("2", "4", "8"),
    # Section 19: host-aware media dispatch in the normal phase and the declared Content-Length precheck of the
    # first-pass byte limit (validated on deployment v19, section 20). Named profiles: deploy_profiles.py.
    "PC_FAST_HOST_DISPATCH": ("0", "1"), "PC_FAST_LENGTH_PRECHECK": ("0", "1"),
    # RC.28 research: first remote scope check overlapped with the model load (modal_background.Run.start_early).
    "PC_FAST_PARALLEL_SCOPE": ("0", "1"),
    "PC_FAST_PREWARM": ("0", "1"),
    # RC.28: torch/OpenCV CPU threads = the CPUs the container can use (cgroup quota, affinity). Opt-in, research.
    "PC_FAST_CPU_THREADS": ("auto",),
}
NUMERIC = ("PC_FAST_BATCH", "PC_FAST_HOST_LIMIT", "PC_FAST_MEDIA_WORKERS", "PC_FAST_THREADS")
NUMERIC_ALLOWED = frozenset(str(n) for n in range(1, 33))


def wants_fast(environ):
    return str(environ.get("PC_ENGINE", "")).strip() == "fast"


def choices(environ):
    """Validated choice variables (ignored unless the fast engine is requested), as ``modal_app_entry._FAST_ENV``."""
    if not wants_fast(environ):
        return {}
    return {name: str(environ[name]).strip() for name, allowed in CHOICES.items()
            if str(environ.get(name, "")).strip() in allowed}


def image_environment(environ):
    """Exactly the extra image variables (``modal_app_entry.FAST_IMAGE_ENV``); ``{}`` for a default deployment."""
    if not wants_fast(environ):
        return {}
    return {"PC_ENGINE": "fast",
            **{name: str(environ[name]).strip() for name in NUMERIC
               if str(environ.get(name, "")).strip() in NUMERIC_ALLOWED},
            **choices(environ)}


def config_sha256(image_env):
    """Digest of the baked mapping (sorted, canonical). None when nothing is baked (default deployment)."""
    if not image_env:
        return None
    return hashlib.sha256(json.dumps(dict(image_env), sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def expected_sha256(environ):
    """The digest the Desktop expects the deployed image to carry, or None when it expresses no configuration."""
    return config_sha256(image_environment(environ))


def describe(environ):
    """``applied`` (what will be baked) and ``ignored`` (set but without effect, with the reason)."""
    applied, ignored = image_environment(environ), {}
    known = (*CHOICES, *NUMERIC)
    for name in known:
        value = str(environ.get(name, "")).strip()
        if not value or name in applied:
            continue
        if not wants_fast(environ):
            ignored[name] = "PC_ENGINE=fast is not set"
        elif name in CHOICES:
            ignored[name] = "value is not one of " + "/".join(CHOICES[name])
        else:
            ignored[name] = "value must be 1-32"
    return {"applied": applied, "ignored": ignored, "sha256": config_sha256(applied)}


def log_desktop_configuration(environ, logger, event):
    """One INFO line (desktop.log) with the validated configuration this Desktop expects. Names and values of the
    known knobs only: the Desktop environment at launch was not recorded before (section 18), so an incident like
    job 797cff41ef1541be could not be audited afterwards."""
    report = describe(environ)
    logger.info("%s: deploy_config=%s applied=%s ignored=%s", event, report["sha256"] or "none",
                json.dumps(report["applied"], sort_keys=True), json.dumps(report["ignored"], sort_keys=True))
    return report


def worker_state(environ):
    """What a running worker can report about itself: the knobs that change behaviour, from its own environment."""
    names = ("PC_ENGINE", *NUMERIC, *CHOICES)
    return {name: str(environ[name]).strip() for name in names if str(environ.get(name, "")).strip()}
