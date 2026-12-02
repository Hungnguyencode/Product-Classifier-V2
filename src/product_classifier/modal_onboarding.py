"""Modal Account Onboarding, read-only workspace inspection, and explicit admin setup.

Security invariants preserved from RC.4:
- Never fall back to inherited ~/.modal.toml, MODAL_TOKEN_*, or default profiles.
- Never transmit raw token_id/token_secret via browser HTTP API, logs, or Git.
- Never auto-deploy, download models, or call GPU when linking an account.
- Never copy credentials, cache, or personal data across workspaces.
- Separate Disconnect, Delete Local Profile, Revoke Modal Token, and Stop Cloud Resources.
"""

from __future__ import annotations

import asyncio
import importlib
import json
import logging
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from dataclasses import asdict
from datetime import datetime, timedelta, timezone
from importlib.metadata import version
from pathlib import Path
from typing import Any, Callable

from .modal_backend import FUNCTION, SCOPE_FUNCTION, SDK_VERSION
from .modal_connection import (
    OFFICIAL_API,
    PROFILE_ID,
    ConnectionError,
    ModalProfiles,
    Profile,
    close_client,
    is_profile_approved_for_ai,
    is_real_approval,
    lookup_deployment,
    lookup_workspace,
    scope_sha,
)
from .production import ProductionConfig


logger = logging.getLogger(__name__)
PREFLIGHT_KEY = "preflight-hf04"
EXPECTED_HF_MODEL_DIRS = (
    ("qwen", "models--Qwen--Qwen3.5-4B"),
    ("clip", "models--openai--clip-vit-base-patch32"),
    ("yunet", "models--opencv--opencv_zoo"),
)
EXPECTED_RAPIDOCR_FILES = (
    "ch_PP-OCRv4_det_infer.onnx",
    "ch_PP-OCRv4_rec_infer.onnx",
    "ch_ppocr_mobile_v2.0_cls_infer.onnx",
)

_APP_DEPLOY_LOCK = threading.Lock()


def _sanitize_slug(raw: str, fallback: str = "modal-profile") -> str:
    slug = re.sub(r"[^a-z0-9-]+", "-", (raw or "").strip().lower()).strip("-")
    slug = re.sub(r"-{2,}", "-", slug)[:40].strip("-")
    if slug and PROFILE_ID.fullmatch(slug):
        return slug
    return fallback


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
    except BaseException:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def _protect_secret_file(path: Path) -> None:
    """Apply restrictive per-user ACL on Windows (icacls) or mode 0600 on POSIX."""
    if os.name == "nt":
        user = os.environ.get("USERNAME", "").strip()
        domain = os.environ.get("USERDOMAIN", "").strip()
        principal = f"{domain}\\{user}" if domain and user else user
        if not principal:
            return
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        proc = subprocess.run(
            ["icacls", str(path), "/inheritance:r", "/grant:r", f"{principal}:(F)"],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
            creationflags=creationflags,
        )
        if proc.returncode != 0:
            raise OSError("Could not apply restrictive ACL to credential file")
    else:
        os.chmod(path, 0o600)


def _check_sdk_runtime(sdk=None):
    if sdk is not None:
        return sdk
    import modal as real_sdk
    from modal.config import config as sdk_config

    if version("modal") != SDK_VERSION or sdk_config["server_url"] != OFFICIAL_API:
        raise ConnectionError("UNSUPPORTED_SDK_CONFIG")
    return real_sdk


def _validate_credentials_pair(token_id: str, token_secret: str) -> tuple[str, str]:
    if (
        type(token_id) is not str
        or type(token_secret) is not str
        or not token_id
        or not token_secret
        or any(c.isspace() for c in token_id)
        or any(c.isspace() for c in token_secret)
    ):
        raise ConnectionError("INVALID_CREDENTIALS")
    return token_id, token_secret


def has_credentials_file(config_dir: Path, profile_id: str) -> bool:
    if not PROFILE_ID.fullmatch(profile_id or ""):
        return False
    return (Path(config_dir) / "modal-credentials" / f"{profile_id}.json").is_file()


def write_credentials_atomic(config_dir: Path, profile_id: str, token_id: str, token_secret: str) -> Path:
    if not PROFILE_ID.fullmatch(profile_id or ""):
        raise ConnectionError("INVALID_PROFILE_CONFIG")
    tid, tsec = _validate_credentials_pair(token_id, token_secret)
    cred_path = Path(config_dir) / "modal-credentials" / f"{profile_id}.json"
    payload = json.dumps({"token_id": tid, "token_secret": tsec}, ensure_ascii=False, indent=2) + "\n"
    _atomic_write_text(cred_path, payload)
    _protect_secret_file(cred_path)
    return cred_path


def _safe_exc_name(exc: BaseException) -> str:
    kind = type(exc).__name__
    return kind if re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,63}", kind) else "Exception"


def _parse_media_hosts(raw: Any, *, allow_empty: bool = False) -> tuple[str, ...]:
    if raw is None or raw == "" or raw == []:
        if allow_empty:
            return ()
        raise ValueError("At least one approved HTTPS media host is required")
    if isinstance(raw, str):
        items = [part.strip().lower() for part in re.split(r"[\s,;]+", raw) if part.strip()]
    elif isinstance(raw, (list, tuple)):
        items = [str(part).strip().lower() for part in raw if str(part).strip()]
    else:
        raise ValueError("Invalid media_hosts")
    deduped = tuple(dict.fromkeys(items))
    if not deduped and not allow_empty:
        raise ValueError("At least one approved HTTPS media host is required")
    return deduped


def _default_expires_at(days: int = 90) -> str:
    local_tz = datetime.now().astimezone().tzinfo or timezone.utc
    target = (datetime.now(local_tz) + timedelta(days=days)).replace(microsecond=0)
    return target.isoformat()


def profile_approval_summary(profile: Profile) -> dict[str, Any]:
    """Return safe boolean approval flags without exposing raw approval references."""
    cfg = profile.config
    w_raw = (cfg.written_approval or "").strip()
    d_raw = (cfg.data_approval or "").strip()
    w_valid = is_real_approval(w_raw)
    d_valid = is_real_approval(d_raw)
    has_placeholder = (bool(w_raw) and not w_valid) or (bool(d_raw) and not d_valid)
    return {
        "approved_for_ai": is_profile_approved_for_ai(profile),
        "provider_permitted": cfg.provider_permitted is True,
        "written_approval_valid": w_valid,
        "data_approval_valid": d_valid,
        "has_placeholder_approval": has_placeholder,
        "media_hosts_configured": bool(cfg.media_hosts),
    }


def build_profile_scope(
    *,
    modal_app: str = "pc-c05-v2",
    modal_environment: str = "main",
    kaggle_owner: str = "company-ops",
    written_approval: str = "",
    data_approval: str = "",
    media_hosts: Any = (),
    max_seconds: int = 120,
    provider_permitted: bool = False,
    require_approval: bool = False,
) -> ProductionConfig:
    """Build a Modal ProductionConfig without ever fabricating approval references.

    Account linking leaves ``provider_permitted=False`` and empty approvals/hosts.
    Enabling AI execution or deploying an authorized scope strictly requires real
    (non-placeholder) written_approval, data_approval, and approved media_hosts.
    """
    w_app = str(written_approval or "").strip()
    d_app = str(data_approval or "").strip()
    permitted = bool(provider_permitted)
    hosts = _parse_media_hosts(media_hosts, allow_empty=not (permitted or require_approval))
    if permitted or require_approval:
        if not is_real_approval(w_app) or not is_real_approval(d_app) or not hosts:
            raise ConnectionError("APPROVAL_REQUIRED")
    else:
        # Never allow placeholder approval strings to be saved even when unapproved.
        if (w_app and not is_real_approval(w_app)) or (d_app and not is_real_approval(d_app)):
            raise ConnectionError("APPROVAL_REQUIRED")

    cfg = ProductionConfig(
        kaggle_owner=str(kaggle_owner or "").strip() or "company-ops",
        written_approval=w_app,
        provider_permitted=permitted,
        data_approval=d_app,
        media_hosts=hosts,
        qwen_devices=(0,),
        max_seconds=int(max_seconds),
        provider="modal",
        modal_app=str(modal_app or "pc-c05-v2").strip().lower(),
        modal_environment=str(modal_environment or "main").strip() or "main",
    )
    if (permitted or require_approval) and not cfg.is_authorized():
        raise ConnectionError("APPROVAL_REQUIRED")
    return cfg


def save_profile_entry(
    config_dir: Path,
    *,
    profile_id: str,
    workspace: str,
    scope: ProductionConfig,
    expires_at: str,
    replace: bool = False,
) -> Profile:
    if not PROFILE_ID.fullmatch(profile_id or "") or not PROFILE_ID.fullmatch(workspace or ""):
        raise ConnectionError("INVALID_PROFILE_CONFIG")
    try:
        parsed_exp = datetime.fromisoformat(expires_at)
    except ValueError as exc:
        raise ConnectionError("INVALID_PROFILE_CONFIG") from exc
    if parsed_exp.tzinfo is None or scope.provider != "modal":
        raise ConnectionError("INVALID_PROFILE_CONFIG")

    config_root = Path(config_dir)
    profiles_path = config_root / "modal-profiles.json"
    existing: dict[str, Any] = {}
    if profiles_path.exists():
        # Validate existing entries through ModalProfiles so we never silently corrupt valid config.
        loaded = ModalProfiles(config_root).profiles()
        for key, prof in loaded.items():
            existing[key] = {
                "workspace": prof.workspace,
                "expires_at": prof.expires_at.isoformat(),
                "scope": asdict(prof.config),
            }
    if profile_id in existing and not replace:
        raise ConnectionError("PROFILE_ALREADY_EXISTS")

    existing[profile_id] = {
        "workspace": workspace,
        "expires_at": parsed_exp.isoformat(),
        "scope": asdict(scope),
    }
    _atomic_write_text(profiles_path, json.dumps(existing, ensure_ascii=False, indent=2) + "\n")
    return Profile(profile_id, workspace, parsed_exp, scope)


def delete_profile_local(config_dir: Path, profile_id: str) -> dict[str, Any]:
    """Delete a profile entry and its local credential file without touching job history."""
    if not PROFILE_ID.fullmatch(profile_id or ""):
        raise ConnectionError("UNKNOWN_PROFILE")
    config_root = Path(config_dir)
    profiles_path = config_root / "modal-profiles.json"
    loaded = ModalProfiles(config_root).profiles()
    if profile_id not in loaded:
        raise ConnectionError("UNKNOWN_PROFILE")

    remaining = {
        key: {
            "workspace": prof.workspace,
            "expires_at": prof.expires_at.isoformat(),
            "scope": asdict(prof.config),
        }
        for key, prof in loaded.items()
        if key != profile_id
    }
    _atomic_write_text(profiles_path, json.dumps(remaining, ensure_ascii=False, indent=2) + "\n")

    cred_path = config_root / "modal-credentials" / f"{profile_id}.json"
    credential_deleted = False
    if cred_path.exists():
        cred_path.unlink()
        credential_deleted = True

    return {
        "deleted_profile_id": profile_id,
        "credential_deleted": credential_deleted,
        "history_preserved": True,
        "remote_token_revoked": False,
        "cloud_resources_stopped": False,
    }


def parse_it_json_file(path: Path) -> dict[str, Any]:
    """Parse an IT-provided credential JSON or combined profile+credential JSON locally."""
    raw = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    if not isinstance(raw, dict):
        raise ConnectionError("INVALID_CREDENTIALS")
    if set(raw.keys()) == {"token_id", "token_secret"}:
        tid, tsec = _validate_credentials_pair(raw["token_id"], raw["token_secret"])
        return {"credentials": (tid, tsec), "profile": None}
    creds = raw.get("credentials")
    if isinstance(creds, dict) and set(creds.keys()) == {"token_id", "token_secret"}:
        tid, tsec = _validate_credentials_pair(creds["token_id"], creds["token_secret"])
        return {
            "credentials": (tid, tsec),
            "profile": {
                "profile_id": raw.get("profile_id"),
                "workspace": raw.get("workspace"),
                "expires_at": raw.get("expires_at"),
                "scope": raw.get("scope"),
            },
        }
    raise ConnectionError("INVALID_CREDENTIALS")


def verify_credentials_identity(
    token_id: str,
    token_secret: str,
    *,
    sdk=None,
    workspace_lookup: Callable[[Any], str] = lookup_workspace,
) -> str:
    """Verify explicit Modal credentials against Modal server and return real workspace name."""
    tid, tsec = _validate_credentials_pair(token_id, token_secret)
    sdk = _check_sdk_runtime(sdk)
    client = None
    try:
        client = sdk.Client.from_credentials(tid, tsec)
        workspace = workspace_lookup(client)
        if not isinstance(workspace, str) or not PROFILE_ID.fullmatch(workspace):
            raise ValueError("Invalid workspace returned by Modal")
        return workspace
    except ConnectionError:
        raise
    except Exception:
        raise ConnectionError("AUTHENTICATION_FAILED") from None
    finally:
        if client is not None:
            close_client(client)


def setup_cost_and_permissions_summary(profile: Profile) -> dict[str, Any]:
    """Transparent permissions and estimated cost disclosures shown before admin confirmation."""
    app = profile.config.modal_app
    env = profile.config.modal_environment
    return {
        "deploy_step": {
            "title": "Bước 1: Tạo Secret phạm vi & Triển khai ứng dụng AI",
            "permissions_required": [
                f"Tạo/cập nhật Secret '{app}-scope' trong environment '{env}'",
                f"Triển khai App '{app}' (gồm check_connection_scope và run_gpu) trong environment '{env}'",
                f"Tạo Volume '{app}-jobs', '{app}-models' và Dict '{app}-attempts' nếu chưa có",
            ],
            "estimated_cost": "Chỉ dựng image trên CPU Modal (~2–5 phút lần đầu, ước tính ~$0.02–$0.08 CPU; thường nằm trong hạn mức miễn phí hàng tháng của Modal Starter). Không gọi GPU và không tải model ở bước này.",
            "isolation_note": f"Tạo hạ tầng mới riêng trong workspace '{profile.workspace}'. Không sao chép credential, dữ liệu hay model cache từ workspace cá nhân.",
        },
        "cache_step": {
            "title": "Bước 2: Khởi tạo bộ nhớ đệm 4 mô hình AI (Preflight GPU T4)",
            "permissions_required": [
                f"Gọi hàm 'run_gpu' (khóa chống trùng '{PREFLIGHT_KEY}') trên App '{app}'",
                f"Ghi dữ liệu vào Volume '{app}-models' và khóa claim trên Dict '{app}-attempts'",
            ],
            "estimated_cost": "Chạy 1 lượt GPU NVIDIA T4 (~3–6 phút, ước tính ~$0.05–$0.12 một lần) để tải 4 mô hình đã ghim (Qwen3.5-4B, CLIP, YuNet, RapidOCR) và lưu ~10–12 GB vào Volume.",
            "isolation_note": "Tải trực tiếp từ nguồn gốc theo revision/hash đã ghim vào workspace đích; bảo vệ chống chạy trùng bằng khóa claim bền vững.",
        },
        "security_distinctions": {
            "disconnect": "Chỉ kết thúc phiên kết nối trong ứng dụng hiện tại; giữ nguyên hồ sơ cục bộ và lịch sử job.",
            "delete_local": "Chỉ xóa hồ sơ và tệp chứng thực trên máy này; giữ nguyên 100% lịch sử job cục bộ.",
            "revoke_modal_token": "Không tự thu hồi token trên Modal. Quản trị viên thu hồi tại Modal Dashboard (Settings → API Tokens) nếu cần.",
            "stop_cloud_resources": "Không tự xóa App, Volume, Dict hay Secret trên Modal. Quản trị viên quản lý riêng trên Modal Dashboard.",
        },
    }


def _list_environments(sdk, client) -> list[str] | None:
    try:
        env_cls = getattr(sdk, "Environment", None)
        if env_cls is None:
            from modal.environments import Environment as env_cls
        items = env_cls.objects.list(client=client)
        return sorted(str(item.name) for item in items if getattr(item, "name", None))
    except Exception:
        return None


def _inspect_model_cache(models_vol) -> dict[str, Any]:
    """Read-only inspection of the 4 pinned model families inside <app>-models Volume."""
    details = {"qwen": False, "clip": False, "yunet": False, "rapidocr": False}
    try:
        hf_names = {Path(str(entry.path)).name for entry in models_vol.listdir("/hf/hub", recursive=False)}
    except Exception:
        hf_names = set()
    for key, dirname in EXPECTED_HF_MODEL_DIRS:
        details[key] = dirname in hf_names

    try:
        helper_names = {Path(str(entry.path)).name for entry in models_vol.listdir("/helpers", recursive=False)}
    except Exception:
        helper_names = set()
    details["rapidocr"] = all(fname in helper_names for fname in EXPECTED_RAPIDOCR_FILES)

    present_count = sum(1 for ok in details.values() if ok)
    status = "ready" if present_count == 4 else ("partial" if present_count > 0 else "empty")
    return {
        "status": status,
        "present_count": present_count,
        "expected_count": 4,
        "models": details,
    }


def inspect_workspace(
    profile: Profile,
    credentials: tuple[str, str],
    *,
    sdk=None,
    workspace_lookup: Callable[[Any], str] = lookup_workspace,
    deployment_lookup: Callable[[Any, str, str], tuple[str, int]] = lookup_deployment,
    environments_lookup: Callable[[Any, Any], list[str] | None] = _list_environments,
) -> dict[str, Any]:
    """Strictly read-only workspace & infrastructure inspection (ZERO deploy, ZERO GPU)."""
    tid, tsec = _validate_credentials_pair(*credentials)
    sdk = _check_sdk_runtime(sdk)
    cfg = profile.config
    app_name = cfg.modal_app
    env_name = cfg.modal_environment
    expired = profile.expires_at <= datetime.now(timezone.utc)

    approval_info = profile_approval_summary(profile)
    result: dict[str, Any] = {
        "profile_id": profile.id,
        "expected_workspace": profile.workspace,
        "actual_workspace": None,
        "account_verified": False,
        "workspace_matches": False,
        "approval_expired": expired,
        "approval": approval_info,
        "approval_ready": approval_info["approved_for_ai"],
        "has_placeholder_approval": approval_info["has_placeholder_approval"],
        "environment": {
            "target": env_name,
            "exists": False,
            "available": [],
        },
        "deployment": {
            "app": app_name,
            "exists": False,
            "app_id": None,
            "deployment_version": None,
            "run_gpu_ready": False,
            "scope_fn_ready": False,
        },
        "storage": {
            "jobs_volume": False,
            "models_volume": False,
            "attempts_dict": False,
            "all_ready": False,
        },
        "model_cache": {
            "status": "missing_volume",
            "present_count": 0,
            "expected_count": 4,
            "models": {"qwen": False, "clip": False, "yunet": False, "rapidocr": False},
        },
        "scope_secret": {
            "name": f"{app_name}-scope",
            "exists": False,
            "scope_verified": False,
        },
        "infrastructure_ready": False,
        "scope_verified": False,
        "readiness_state": "AUTHENTICATION_FAILED",
        "ready_for_ai": False,
        "missing_components": [],
        "disclosures": setup_cost_and_permissions_summary(profile),
        "checked_at": datetime.now(timezone.utc).isoformat(),
    }

    client = None
    try:
        try:
            client = sdk.Client.from_credentials(tid, tsec)
            actual_ws = workspace_lookup(client)
        except Exception:
            result["readiness_state"] = "AUTHENTICATION_FAILED"
            return result

        result["actual_workspace"] = actual_ws
        result["account_verified"] = True
        result["workspace_matches"] = actual_ws == profile.workspace
        if not result["workspace_matches"]:
            result["readiness_state"] = "WORKSPACE_MISMATCH"
            return result

        # 1. Environment check (read-only)
        envs = environments_lookup(sdk, client)
        if envs is not None:
            result["environment"]["available"] = envs
            result["environment"]["exists"] = env_name in envs
        else:
            # Fallback if environment list RPC is restricted for minimal service-user role:
            # infer environment presence from deployment/storage checks below.
            result["environment"]["available"] = []

        # 2. Deployment & functions check (read-only, Starter-compatible without version=)
        try:
            app_id, dep_ver = deployment_lookup(client, app_name, env_name)
            result["deployment"]["exists"] = True
            result["deployment"]["app_id"] = app_id
            result["deployment"]["deployment_version"] = dep_ver
            result["environment"]["exists"] = True
            for fn_name, field in ((FUNCTION, "run_gpu_ready"), (SCOPE_FUNCTION, "scope_fn_ready")):
                try:
                    fn = sdk.Function.from_name(app_name, fn_name, environment_name=env_name, client=client)
                    fn.hydrate()
                    result["deployment"][field] = bool(fn.object_id)
                except Exception:
                    result["deployment"][field] = False
        except Exception:
            pass

        # 3. Storage check (read-only, create_if_missing=False)
        models_vol = None
        for suffix, key in (("-jobs", "jobs_volume"), ("-models", "models_volume")):
            try:
                vol = sdk.Volume.from_name(f"{app_name}{suffix}", environment_name=env_name, client=client)
                vol.hydrate()
                result["storage"][key] = bool(vol.object_id)
                result["environment"]["exists"] = True
                if key == "models_volume":
                    models_vol = vol
            except Exception:
                result["storage"][key] = False

        try:
            dct = sdk.Dict.from_name(f"{app_name}-attempts", environment_name=env_name, client=client)
            dct.hydrate()
            result["storage"]["attempts_dict"] = bool(dct.object_id)
            result["environment"]["exists"] = True
        except Exception:
            result["storage"]["attempts_dict"] = False

        result["storage"]["all_ready"] = (
            result["storage"]["jobs_volume"]
            and result["storage"]["models_volume"]
            and result["storage"]["attempts_dict"]
        )

        # 4. Model cache check (read-only Volume.listdir, zero compute)
        if models_vol is not None:
            result["model_cache"] = _inspect_model_cache(models_vol)

        # 5. Scope secret existence check (read-only, never reads secret values)
        try:
            sec = sdk.Secret.from_name(f"{app_name}-scope", environment_name=env_name, client=client)
            sec.hydrate()
            result["scope_secret"]["exists"] = bool(sec.object_id)
        except Exception:
            result["scope_secret"]["exists"] = False

        missing = []
        if not result["environment"]["exists"]:
            missing.append("environment")
        if not (result["deployment"]["exists"] and result["deployment"]["run_gpu_ready"] and result["deployment"]["scope_fn_ready"]):
            missing.append("deployment")
        if not result["storage"]["all_ready"]:
            missing.append("storage")
        if not result["scope_secret"]["exists"]:
            missing.append("scope_secret")
        if result["model_cache"]["status"] != "ready":
            missing.append("model_cache")
        result["missing_components"] = missing
        result["infrastructure_ready"] = len(missing) == 0
        # Passive read-only inspection NEVER executes check_connection_scope and NEVER asserts ready_for_ai.
        result["scope_verified"] = False
        result["ready_for_ai"] = False

        if expired:
            result["readiness_state"] = "APPROVAL_EXPIRED"
        elif not approval_info["approved_for_ai"]:
            result["readiness_state"] = "APPROVAL_REQUIRED"
        elif any(item in missing for item in ("environment", "deployment", "storage", "scope_secret")):
            result["readiness_state"] = "NEEDS_DEPLOY"
        elif "model_cache" in missing:
            result["readiness_state"] = "NEEDS_MODEL_CACHE"
        else:
            result["readiness_state"] = "INFRASTRUCTURE_PRESENT"

        return result
    finally:
        if client is not None:
            close_client(client)


def _require_workspace_setup_approval(profile: Profile) -> None:
    if not is_profile_approved_for_ai(profile):
        raise ConnectionError("APPROVAL_REQUIRED", stage="approval")
    if profile.expires_at <= datetime.now(timezone.utc):
        raise ConnectionError("APPROVAL_EXPIRED", stage="approval")


def deploy_workspace_infrastructure(
    profile: Profile,
    credentials: tuple[str, str],
    *,
    sdk=None,
    workspace_lookup: Callable[[Any], str] = lookup_workspace,
    deploy_fn: Callable[..., Any] | None = None,
    environment_create_fn: Callable[..., Any] | None = None,
    secret_create_fn: Callable[..., Any] | None = None,
    inspect_fn: Callable[..., dict[str, Any]] = inspect_workspace,
) -> dict[str, Any]:
    """Explicit admin-confirmed deployment of <app>-scope Secret and Modal App (CPU build only)."""
    _require_workspace_setup_approval(profile)
    tid, tsec = _validate_credentials_pair(*credentials)
    sdk = _check_sdk_runtime(sdk)
    cfg = profile.config
    app_name = cfg.modal_app
    env_name = cfg.modal_environment

    client = None
    try:
        try:
            client = sdk.Client.from_credentials(tid, tsec)
            actual_ws = workspace_lookup(client)
        except Exception as exc:
            exc_type = _safe_exc_name(exc)
            logger.error("Modal setup failed at stage=auth error_type=%s workspace=%s", exc_type, profile.workspace)
            raise ConnectionError("AUTHENTICATION_FAILED", stage="auth", error_type=exc_type) from None

        if actual_ws != profile.workspace:
            logger.error("Modal setup rejected at stage=auth error_type=WorkspaceMismatch workspace=%s", profile.workspace)
            raise ConnectionError("WORKSPACE_MISMATCH", stage="auth", error_type="WorkspaceMismatch")

        _require_workspace_setup_approval(profile)
        # 1. Ensure environment exists (Starter workspaces only support 'main'; surface clearly)
        envs = _list_environments(sdk, client)
        if envs is not None and env_name not in envs:
            try:
                if environment_create_fn is not None:
                    environment_create_fn(env_name, client=client)
                else:
                    env_cls = getattr(sdk, "Environment", None)
                    if env_cls is None:
                        from modal.environments import Environment as env_cls
                    env_cls.objects.create(env_name, client=client)
            except Exception as exc:
                exc_type = _safe_exc_name(exc)
                logger.error(
                    "Modal setup failed at stage=environment error_type=%s workspace=%s env=%s",
                    exc_type,
                    profile.workspace,
                    env_name,
                )
                raise ConnectionError("ENVIRONMENT_CREATE_UNSUPPORTED", stage="environment", error_type=exc_type) from None

        # 2. Create/update <app>-scope Secret in the target environment (never includes tokens)
        _require_workspace_setup_approval(profile)
        scope_payload = {"C05_MODAL_ADMIN_JSON": json.dumps(asdict(cfg), ensure_ascii=False)}
        try:
            if secret_create_fn is not None:
                secret_create_fn(
                    f"{app_name}-scope",
                    scope_payload,
                    allow_existing=True,
                    environment_name=env_name,
                    client=client,
                )
            else:
                sdk.Secret.objects.create(
                    f"{app_name}-scope",
                    scope_payload,
                    allow_existing=True,
                    environment_name=env_name,
                    client=client,
                )
        except Exception as exc:
            exc_type = _safe_exc_name(exc)
            logger.error(
                "Modal setup failed at stage=scope_secret error_type=%s workspace=%s app=%s env=%s",
                exc_type,
                profile.workspace,
                app_name,
                env_name,
            )
            raise ConnectionError("SCOPE_SECRET_SETUP_FAILED", stage="scope_secret", error_type=exc_type) from None

        # 3. Deploy the exact packaged modal_app_entry reusing C05 modal_worker (CPU build only)
        _require_workspace_setup_approval(profile)
        try:
            if deploy_fn is not None:
                deploy_result = deploy_fn(app_name=app_name, environment_name=env_name, client=client)
            else:
                from modal import runner as modal_runner

                with _APP_DEPLOY_LOCK:
                    prev_app = os.environ.get("PC_MODAL_APP")
                    prev_env = os.environ.get("PC_MODAL_ENVIRONMENT")
                    os.environ["PC_MODAL_APP"] = app_name
                    os.environ["PC_MODAL_ENVIRONMENT"] = env_name
                    try:
                        from . import modal_app_entry

                        entry = importlib.reload(modal_app_entry)
                        deploy_result = modal_runner.deploy_app(
                            entry.app,
                            name=app_name,
                            environment_name=env_name,
                            client=client,
                        )
                    finally:
                        if prev_app is None:
                            os.environ.pop("PC_MODAL_APP", None)
                        else:
                            os.environ["PC_MODAL_APP"] = prev_app
                        if prev_env is None:
                            os.environ.pop("PC_MODAL_ENVIRONMENT", None)
                        else:
                            os.environ["PC_MODAL_ENVIRONMENT"] = prev_env
        except ConnectionError:
            raise
        except Exception as exc:
            exc_type = _safe_exc_name(exc)
            logger.error(
                "Modal setup failed at stage=deploy_app error_type=%s workspace=%s app=%s env=%s",
                exc_type,
                profile.workspace,
                app_name,
                env_name,
            )
            raise ConnectionError("DEPLOY_FAILED", stage="deploy_app", error_type=exc_type) from None
    finally:
        if client is not None:
            close_client(client)

    inspection = inspect_fn(profile, (tid, tsec), sdk=sdk, workspace_lookup=workspace_lookup)
    return {
        "action": "deploy_app_and_scope",
        "status": "COMPLETED",
        "workspace": profile.workspace,
        "app": app_name,
        "environment": env_name,
        "app_id": getattr(deploy_result, "app_id", None) or inspection["deployment"].get("app_id"),
        "inspection": inspection,
    }


def bootstrap_workspace_model_cache(
    profile: Profile,
    credentials: tuple[str, str],
    *,
    sdk=None,
    workspace_lookup: Callable[[Any], str] = lookup_workspace,
    inspect_fn: Callable[..., dict[str, Any]] = inspect_workspace,
    timeout_seconds: int = 1000,
) -> dict[str, Any]:
    """Explicit admin-confirmed one-time GPU T4 preflight-hf04 model cache bootstrap."""
    _require_workspace_setup_approval(profile)
    tid, tsec = _validate_credentials_pair(*credentials)
    sdk = _check_sdk_runtime(sdk)
    cfg = profile.config
    app_name = cfg.modal_app
    env_name = cfg.modal_environment

    client = None
    try:
        try:
            client = sdk.Client.from_credentials(tid, tsec)
            actual_ws = workspace_lookup(client)
        except Exception as exc:
            exc_type = _safe_exc_name(exc)
            logger.error("Modal preflight failed at stage=auth error_type=%s workspace=%s", exc_type, profile.workspace)
            raise ConnectionError("AUTHENTICATION_FAILED", stage="auth", error_type=exc_type) from None
        if actual_ws != profile.workspace:
            raise ConnectionError("WORKSPACE_MISMATCH", stage="auth", error_type="WorkspaceMismatch")

        try:
            fn = sdk.Function.from_name(app_name, FUNCTION, environment_name=env_name, client=client)
            fn.hydrate()
            _require_workspace_setup_approval(profile)
            call = fn.spawn(PREFLIGHT_KEY)
            call_id = getattr(call, "object_id", None)
            outcome = call.get(timeout=timeout_seconds)
        except ConnectionError:
            raise
        except Exception as exc:
            exc_type = _safe_exc_name(exc)
            logger.error(
                "Modal preflight failed at stage=preflight error_type=%s workspace=%s app=%s env=%s",
                exc_type,
                profile.workspace,
                app_name,
                env_name,
            )
            raise ConnectionError("PREFLIGHT_FAILED", stage="preflight", error_type=exc_type) from None
    finally:
        if client is not None:
            close_client(client)

    status_val = outcome.get("status") if isinstance(outcome, dict) else "UNKNOWN"
    if status_val not in ("PASS", "duplicate_blocked"):
        logger.error(
            "Modal preflight returned non-pass status at stage=preflight workspace=%s app=%s env=%s",
            profile.workspace,
            app_name,
            env_name,
        )
        raise ConnectionError("PREFLIGHT_FAILED", stage="preflight", error_type="PreflightStatusError")

    inspection = inspect_fn(profile, (tid, tsec), sdk=sdk, workspace_lookup=workspace_lookup)
    return {
        "action": "bootstrap_model_cache",
        "status": "COMPLETED",
        "preflight_status": status_val,
        "call_id": call_id,
        "workspace": profile.workspace,
        "app": app_name,
        "environment": env_name,
        "inspection": inspection,
    }


class BrowserAuthManager:
    """Manages Modal official browser TokenFlow sessions without exposing tokens to HTTP."""

    def __init__(
        self,
        config_dir: Path,
        *,
        token_flow_runner: Callable[..., dict[str, Any]] | None = None,
        inspect_fn: Callable[..., dict[str, Any]] = inspect_workspace,
        workspace_lookup: Callable[[Any], str] = lookup_workspace,
        max_wait_seconds: int = 300,
    ) -> None:
        self.config_dir = Path(config_dir)
        self._token_flow_runner = token_flow_runner
        self._inspect_fn = inspect_fn
        self._workspace_lookup = workspace_lookup
        self._max_wait_seconds = max_wait_seconds
        self._lock = threading.Lock()
        self._flows: dict[str, dict[str, Any]] = {}
        self._cancel_events: dict[str, threading.Event] = {}

    def start(self, request_meta: dict[str, Any]) -> dict[str, Any]:
        """Validate non-secret profile parameters and launch a background Modal TokenFlow.

        Linking an account requires zero compute/data approvals — defaults to
        ``provider_permitted=False`` and empty approval strings unless explicit
        real approvals are supplied.
        """
        desired_profile_id = str(request_meta.get("profile_id") or "").strip().lower()
        if desired_profile_id and not PROFILE_ID.fullmatch(desired_profile_id):
            raise ConnectionError("INVALID_PROFILE_CONFIG")
        modal_app = str(request_meta.get("modal_app") or "pc-c05-v2").strip().lower()
        modal_env = str(request_meta.get("modal_environment") or "main").strip()
        kaggle_owner = str(request_meta.get("kaggle_owner") or "company-ops").strip()
        written_approval = str(request_meta.get("written_approval") or "").strip()
        data_approval = str(request_meta.get("data_approval") or "").strip()
        media_hosts = request_meta.get("media_hosts") or ()
        expires_at = str(request_meta.get("expires_at") or "").strip() or _default_expires_at(90)
        max_seconds = int(request_meta.get("max_seconds") or 120)
        provider_permitted = bool(request_meta.get("provider_permitted", False))
        replace = bool(request_meta.get("replace", False))

        # Validate non-secret scope BEFORE opening any network auth flow.
        try:
            scope = build_profile_scope(
                modal_app=modal_app,
                modal_environment=modal_env,
                kaggle_owner=kaggle_owner,
                written_approval=written_approval,
                data_approval=data_approval,
                media_hosts=media_hosts,
                max_seconds=max_seconds,
                provider_permitted=provider_permitted,
                require_approval=provider_permitted,
            )
            parsed_exp = datetime.fromisoformat(expires_at)
            if parsed_exp.tzinfo is None:
                raise ValueError("expires_at must include timezone offset")
        except ConnectionError:
            raise
        except Exception as exc:
            raise ConnectionError("INVALID_PROFILE_CONFIG") from exc

        flow_id = uuid.uuid4().hex[:16]
        cancel_ev = threading.Event()
        ready_ev = threading.Event()
        state: dict[str, Any] = {
            "flow_id": flow_id,
            "state": "STARTING",
            "web_url": None,
            "code": None,
            "profile_id": None,
            "workspace": None,
            "inspection": None,
            "error": None,
            "started_at": datetime.now(timezone.utc).isoformat(),
        }
        with self._lock:
            self._flows[flow_id] = state
            self._cancel_events[flow_id] = cancel_ev

        def _update(**kwargs):
            with self._lock:
                state.update(kwargs)

        def _worker():
            try:
                if self._token_flow_runner is not None:
                    token_result = self._token_flow_runner(
                        on_ready=lambda web_url, code: (
                            _update(state="WAITING", web_url=web_url, code=code),
                            ready_ev.set(),
                        ),
                        cancel_event=cancel_ev,
                    )
                else:
                    token_result = self._run_real_token_flow(
                        on_ready=lambda web_url, code: (
                            _update(state="WAITING", web_url=web_url, code=code),
                            ready_ev.set(),
                        ),
                        cancel_event=cancel_ev,
                    )

                if cancel_ev.is_set() or token_result is None:
                    _update(state="CANCELLED", error="AUTH_CANCELLED")
                    return

                tid, tsec = _validate_credentials_pair(token_result["token_id"], token_result["token_secret"])
                sdk_override = token_result.get("sdk")
                actual_ws = verify_credentials_identity(
                    tid,
                    tsec,
                    sdk=sdk_override,
                    workspace_lookup=self._workspace_lookup,
                )
                profile_id = desired_profile_id or _sanitize_slug(actual_ws, "modal-account")
                # Avoid accidental overwrite when auto-derived from workspace name.
                if not desired_profile_id and not replace:
                    existing = {}
                    try:
                        existing = ModalProfiles(self.config_dir).profiles()
                    except ConnectionError:
                        existing = {}
                    base = profile_id
                    idx = 2
                    while profile_id in existing and idx < 100:
                        profile_id = _sanitize_slug(f"{base}-{idx}", f"modal-{idx}")
                        idx += 1

                saved = save_profile_entry(
                    self.config_dir,
                    profile_id=profile_id,
                    workspace=actual_ws,
                    scope=scope,
                    expires_at=parsed_exp.isoformat(),
                    replace=replace,
                )
                write_credentials_atomic(self.config_dir, profile_id, tid, tsec)
                inspection = self._inspect_fn(
                    saved,
                    (tid, tsec),
                    sdk=sdk_override,
                    workspace_lookup=self._workspace_lookup,
                )
                _update(
                    state="COMPLETED",
                    profile_id=profile_id,
                    workspace=actual_ws,
                    inspection=inspection,
                    error=None,
                )
            except ConnectionError as exc:
                _update(state="FAILED", error=exc.code)
            except Exception:
                _update(state="FAILED", error="BROWSER_AUTH_FAILED")
            finally:
                ready_ev.set()

        threading.Thread(target=_worker, daemon=True, name=f"modal-token-flow-{flow_id}").start()
        ready_ev.wait(timeout=15.0)
        return self.status(flow_id)

    def _run_real_token_flow(self, *, on_ready, cancel_event: threading.Event) -> dict[str, Any] | None:
        _check_sdk_runtime(None)
        from modal.client import _Client
        from modal.token_flow import _TokenFlow

        async def _flow():
            deadline = time.monotonic() + self._max_wait_seconds
            async with _Client.anonymous(OFFICIAL_API) as client:
                tf = _TokenFlow(client)
                async with tf.start(utm_source="product-classifier-v2") as (_, web_url, code):
                    on_ready(web_url, code or None)
                    while not cancel_event.is_set() and time.monotonic() < deadline:
                        resp = await tf.finish(timeout=12.0, grpc_extra_timeout=5.0)
                        if resp is not None:
                            return {
                                "token_id": resp.token_id,
                                "token_secret": resp.token_secret,
                                "workspace_username": resp.workspace_username,
                            }
            return None

        loop = asyncio.new_event_loop()
        try:
            asyncio.set_event_loop(loop)
            return loop.run_until_complete(_flow())
        finally:
            try:
                loop.close()
            except Exception:
                pass

    def status(self, flow_id: str) -> dict[str, Any]:
        with self._lock:
            entry = self._flows.get(flow_id)
            if entry is None:
                raise ConnectionError("UNKNOWN_AUTH_FLOW")
            # Explicitly return ONLY non-secret public fields.
            return {
                "flow_id": entry["flow_id"],
                "state": entry["state"],
                "web_url": entry["web_url"],
                "code": entry["code"],
                "profile_id": entry["profile_id"],
                "workspace": entry["workspace"],
                "inspection": entry["inspection"],
                "error": entry["error"],
                "started_at": entry["started_at"],
            }

    def cancel(self, flow_id: str) -> dict[str, Any]:
        with self._lock:
            ev = self._cancel_events.get(flow_id)
            entry = self._flows.get(flow_id)
            if ev is None or entry is None:
                raise ConnectionError("UNKNOWN_AUTH_FLOW")
            ev.set()
            if entry["state"] in ("STARTING", "WAITING"):
                entry["state"] = "CANCELLED"
                entry["error"] = "AUTH_CANCELLED"
        return self.status(flow_id)


class WorkspaceSetupManager:
    """Runs explicit, admin-confirmed first-time workspace setup jobs in background."""

    def __init__(
        self,
        *,
        deploy_runner: Callable[..., dict[str, Any]] = deploy_workspace_infrastructure,
        cache_runner: Callable[..., dict[str, Any]] = bootstrap_workspace_model_cache,
    ) -> None:
        self._deploy_runner = deploy_runner
        self._cache_runner = cache_runner
        self._lock = threading.Lock()
        self._jobs: dict[str, dict[str, Any]] = {}
        self._active_job_id: str | None = None

    def start(
        self,
        *,
        action: str,
        profile: Profile,
        credentials: tuple[str, str],
        confirm_workspace: str,
        acknowledge_cost_and_permissions: bool,
    ) -> dict[str, Any]:
        if action not in ("deploy_app_and_scope", "bootstrap_model_cache"):
            raise ConnectionError("INVALID_SETUP_REQUEST")
        if acknowledge_cost_and_permissions is not True or confirm_workspace != profile.workspace:
            raise ConnectionError("ADMIN_CONFIRMATION_REQUIRED")

        _require_workspace_setup_approval(profile)
        with self._lock:
            if self._active_job_id is not None:
                active = self._jobs.get(self._active_job_id)
                if active and active["state"] in ("STARTING", "RUNNING"):
                    raise ConnectionError("SETUP_BUSY")
            setup_id = uuid.uuid4().hex[:16]
            job = {
                "setup_id": setup_id,
                "action": action,
                "profile_id": profile.id,
                "workspace": profile.workspace,
                "app": profile.config.modal_app,
                "environment": profile.config.modal_environment,
                "state": "RUNNING",
                "result": None,
                "error": None,
                "error_stage": None,
                "error_type": None,
                "started_at": datetime.now(timezone.utc).isoformat(),
                "finished_at": None,
            }
            self._jobs[setup_id] = job
            self._active_job_id = setup_id

        def _worker():
            try:
                runner = self._deploy_runner if action == "deploy_app_and_scope" else self._cache_runner
                res = runner(profile, credentials)
                with self._lock:
                    job["state"] = "COMPLETED"
                    job["result"] = res
                    job["finished_at"] = datetime.now(timezone.utc).isoformat()
            except ConnectionError as exc:
                with self._lock:
                    job["state"] = "FAILED"
                    job["error"] = exc.code
                    job["error_stage"] = exc.stage
                    job["error_type"] = exc.error_type
                    job["finished_at"] = datetime.now(timezone.utc).isoformat()
            except Exception as exc:
                exc_type = _safe_exc_name(exc)
                stage = "deploy_app" if action == "deploy_app_and_scope" else "preflight"
                logger.error("Modal setup manager failed at stage=%s error_type=%s workspace=%s", stage, exc_type, profile.workspace)
                with self._lock:
                    job["state"] = "FAILED"
                    job["error"] = "DEPLOY_FAILED" if action == "deploy_app_and_scope" else "PREFLIGHT_FAILED"
                    job["error_stage"] = stage
                    job["error_type"] = exc_type
                    job["finished_at"] = datetime.now(timezone.utc).isoformat()
            finally:
                with self._lock:
                    if self._active_job_id == setup_id:
                        self._active_job_id = None

        threading.Thread(target=_worker, daemon=True, name=f"modal-setup-{setup_id}").start()
        return self.status(setup_id)

    def status(self, setup_id: str) -> dict[str, Any]:
        with self._lock:
            job = self._jobs.get(setup_id)
            if job is None:
                raise ConnectionError("UNKNOWN_SETUP_JOB")
            return dict(job)
