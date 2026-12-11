"""Named deployment profiles for the Desktop: a release configuration without PowerShell variables.

Desktop-only (section 20). The worker image never reads a profile: a profile is nothing but a complete, validated set
of the variables that ``deploy_config`` bakes, materialised into the Desktop's own environment once at start-up,
before anything reads it, so every existing rule applies unchanged (digest, "Cập nhật AI" bake, connection check,
desktop.log audit line). Kept out of ``deploy_config`` (which is part of the worker fingerprint) so that choosing or
renaming a profile never changes the worker fingerprint or forces an update of a correctly configured worker.

Precedence:
  1. any deployment variable already set (PowerShell, as in sections 10-18): the environment wins and no profile is
     applied (``env``), so every documented manual command keeps its exact meaning;
  2. ``--deploy-profile NAME`` on the Desktop command line;
  3. ``<data>/config/deploy-profile.json`` = ``{"profile": "NAME"}``;
  4. ``RELEASE_PROFILE``.
An unreadable or unknown selection applies nothing (logged): the Desktop then expresses no configuration and never
redeploys over a running worker on a guess.
"""

import json
import os
from pathlib import Path

from .deploy_config import CHOICES, NUMERIC, expected_sha256

V18 = {
    "PC_ENGINE": "fast", "PC_FAST_BATCH": "12", "PC_FAST_EARLY_FEATURES": "1", "PC_FAST_HOST_LIMIT": "4",
    "PC_FAST_KERNELS": "fla", "PC_FAST_MEDIA_WORKERS": "12", "PC_FAST_PRECISION": "bf16", "PC_FAST_REUSE_MB": "256",
    "PC_FAST_THREADS": "24", "PC_FAST_TRITON_CACHE": "1", "PC_FAST_VERIFY_READERS": "8", "PC_MODAL_GPU": "L4",
    "PC_RECOVERY_POLICY": "adaptive",
}
V19 = {**V18, "PC_FAST_HOST_DISPATCH": "1", "PC_FAST_LENGTH_PRECHECK": "1"}
# RC.28 release default. V19 + parallel scope check: about -4 s of worker time (phase 2). Measured on L4 (RC.28
# research section 22): R21 cold elapsed 44-47 s, per-row results identical to RC.27 (l4-v19). Prewarm and 4 CPU stay
# off: phase 2 measured no benefit.
V20 = {**V19, "PC_FAST_PARALLEL_SCOPE": "1"}
# Opt-in (profile file or --deploy-profile): warm reuse (fast_v2/warm.py). A container stays 120 s after a job and the
# next job reuses its verified models: R21 spawn->COMPLETED 30-36 s instead of 68-109 s, identical rows, one model
# load, flat VRAM (section 22). Up to 120 s of idle GPU time (about $0.03) is billed after every job.
V20_WARM = {**V20, "PC_FAST_WARM_REUSE": "1", "PC_MODAL_WARM_SECONDS": "120"}
PROFILES = {
    # Release default from RC.28 (see V20).
    "l4-v20": V20,
    # Opt-in warm reuse for sessions of consecutive jobs (see V20_WARM).
    "l4-v20-warm": V20_WARM,
    # The same variables under their RC.28 benchmark names, kept so research commands and profile files still work.
    "l4-v20-candidate": V20,
    "l4-v20-warm-candidate": V20_WARM,
    # RC.26/RC.27 release default. Deployment v19 (digest 06498cf1...), MEASURED: rows 600-620 41.2 s, R21 47.8 s,
    # 100 rows 115 s, 816 rows 9m12s; labels identical to v18 on all 958 compared rows (section 20).
    "l4-v19": V19,
    # The same variables under the section-19 benchmark name, kept so existing commands and profile files still work.
    "l4-v19-candidate": V19,
    # Previous production baseline (deployment v18, digest e06fb567...): R21 50.0 s, 100 rows 114 s, 816 rows 12m34s.
    "l4-v18": V18,
    # Rollback: Fast v13 on T4 NF4 (sections 10-13).
    "t4-v13": {"PC_ENGINE": "fast", "PC_FAST_BATCH": "12"},
    # No profile: the process environment decides (no variables = the frozen Original V2 behaviour).
    "env": {},
}
RELEASE_PROFILE = "l4-v20"
PROFILE_FILE = "deploy-profile.json"
MAX_PROFILE_FILE = 4096


def manual_variables(environ):
    """Deployment variables already set in ``environ`` (non-empty), sorted."""
    return sorted(name for name in ("PC_ENGINE", *NUMERIC, *CHOICES) if str(environ.get(name, "")).strip())


def _profile_from_file(path):
    """``(name, None)`` or ``(None, reason)``. Only ``{"profile": "<name>"}`` is accepted."""
    try:
        with open(path, "rb") as stream:
            raw = stream.read(MAX_PROFILE_FILE + 1)
    except FileNotFoundError:
        return None, "missing"
    except OSError as exc:
        return None, f"unreadable ({type(exc).__name__})"
    if len(raw) > MAX_PROFILE_FILE:
        return None, "file too large"
    try:
        data = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, ValueError):
        return None, "not JSON"
    if not isinstance(data, dict) or set(data) != {"profile"} or not isinstance(data["profile"], str):
        return None, 'expected {"profile": "<name>"}'
    return data["profile"].strip(), None


def resolve_profile(environ, *, requested=None, config_dir=None, default=RELEASE_PROFILE):
    """Which profile the Desktop applies: ``{"profile", "source", "variables", "error"}`` (pure apart from reading
    the optional profile file). ``profile`` None means nothing is applied."""
    manual = manual_variables(environ)
    if manual:
        return {"profile": "env", "source": "environment", "variables": manual, "error": None}
    if requested is not None:
        name, source, error = str(requested).strip(), "argument", None
    else:
        name, source, error = None, "file", None
        if config_dir is not None:
            name, error = _profile_from_file(Path(config_dir) / PROFILE_FILE)
            if error == "missing":
                name, error = None, None
        if name is None and error is None:
            name, source = default, "default"
    if error is None and name not in PROFILES:
        error = "unknown profile (choose " + "/".join(PROFILES) + ")"
    if error is not None:
        return {"profile": None, "source": source, "variables": [], "error": error}
    return {"profile": name, "source": source, "variables": sorted(PROFILES[name]), "error": None}


def apply_profile(environ, resolution):
    """Write the resolved profile into ``environ`` (never overwriting a set variable). Returns what was written."""
    name = resolution.get("profile")
    if name is None or name == "env":
        return {}
    written = {}
    for variable, value in PROFILES[name].items():
        if not str(environ.get(variable, "")).strip():
            environ[variable] = value
            written[variable] = value
    return written


def apply_desktop_profile(environ=None, *, requested=None, config_dir=None, logger=None):
    """Desktop start-up hook: resolve, apply and log one line. Returns the resolution with the resulting digest."""
    environ = os.environ if environ is None else environ
    resolution = resolve_profile(environ, requested=requested, config_dir=config_dir)
    apply_profile(environ, resolution)
    resolution = dict(resolution, sha256=expected_sha256(environ))
    if logger is not None:
        if resolution["error"] is not None:
            logger.error("Deploy profile not applied (%s: %s); no deployment configuration is expressed",
                         resolution["source"], resolution["error"])
        else:
            logger.info("Deploy profile: %s (source=%s) deploy_config=%s", resolution["profile"],
                        resolution["source"], resolution["sha256"] or "none")
    return resolution
