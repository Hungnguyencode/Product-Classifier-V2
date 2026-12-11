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
import hashlib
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
from dataclasses import asdict, replace
from datetime import datetime, timedelta, timezone
from importlib.metadata import version
from pathlib import Path
from typing import Any, Callable

from .modal_backend import BACKGROUND_FUNCTION, FUNCTION, SCOPE_FUNCTION, SDK_VERSION, read_receipt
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
    lookup_failure_code,
    lookup_workspace,
    scope_sha,
    verify_scope_and_worker,
    deployment_config_matches,
    config_mismatch_error,
)
from .production import ProductionConfig, worker_bundle_sha256, worker_compatibility_sha256
from .production_media import approved_target
from .production_recovery import PUBLIC_HTTPS, is_public_https


logger = logging.getLogger(__name__)
PREFLIGHT_KEY = "preflight-hf04"
GUIDED_SCOPE_DAYS = 7
DEFAULT_APP = "pc-c05-v2"
# IANA-reserved non-routable hostname used as the initial workspace policy marker
# before a job derives concrete public HTTPS hostnames from an uploaded CSV/XLSX.
AUTO_POLICY_HOST = "policy.auto-https.internal"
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


_MODAL_DIAG_EXCEPTION_NAMES = frozenset({
    "InvalidError",
    "RemoteError",
    "AuthError",
    "NotFoundError",
    "ServiceError",
    "PermissionDeniedError",
    "DeprecationError",
    "ExecutionError",
    "AlreadyExistsError",
    "RequestSizeError",
    "TimeoutError",
    "GRPCError",
})


def _sanitize_modal_error_detail(exc: BaseException) -> str | None:
    """Return a short, secret-free diagnostic summary from a Modal/gRPC exception only."""
    if isinstance(exc, OSError):
        return None
    mod = getattr(type(exc), "__module__", "") or ""
    name = type(exc).__name__
    if not (mod.startswith(("modal", "grpclib")) or name in _MODAL_DIAG_EXCEPTION_NAMES):
        return None
    raw = str(exc or "").strip()
    if not raw:
        return None
    text = re.sub(r"\b(?:ak|as)-[A-Za-z0-9_-]{4,}\b", "[REDACTED]", raw)
    text = re.sub(r"(?i)bearer\s+\S+", "Bearer [REDACTED]", text)
    text = re.sub(r"(?i)\b(?:token|secret|password|apikey|api_key)\s*[:=]\s*\S+", "[REDACTED]", text)
    text = re.sub(r"https?://\S+", "[URL]", text)
    text = re.sub(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b", "[EMAIL]", text)
    text = re.sub(r"[A-Za-z]:\\[^\s'\"]+", "[PATH]", text)
    text = re.sub(r"/(?:Users|home)/[^\s'\"]+", "[PATH]", text)
    text = re.sub(r"\s+", " ", text).strip()
    if not text:
        return None
    return text[:240]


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
        # Approved through Thiết lập AI: jobs then also need their media hosts confirmed (MEDIA_SCOPE_REQUIRED).
        "guided": w_raw.startswith("audit-"),
        # The approval references stay valid after the 7-day scope ends; only both together allow AI use.
        "expired": profile.expires_at <= datetime.now(timezone.utc),
    }


def build_profile_scope(
    *,
    modal_app: str = "pc-c05-v2",
    modal_environment: str = "main",
    kaggle_owner: str = "company-ops",
    written_approval: str = "",
    data_approval: str = "",
    media_hosts: Any = (),
    max_seconds: int = 300,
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


def _role_and_identity(client, workspace):
    """Use the authenticated human identity and its actual workspace membership."""
    from google.protobuf.empty_pb2 import Empty
    from modal._utils.async_utils import synchronize_api
    from modal_proto import api_pb2

    async def lookup(bound):
        token = await bound._stub.TokenInfoGet(api_pb2.TokenInfoGetRequest(), retry=None, timeout=10)
        if token.workspace_name != workspace or not token.workspace_id or not token.HasField("user_identity"):
            return None
        user = token.user_identity.user_id
        if not user:
            return None
        members = await bound._stub.WorkspaceMembersList(Empty(), retry=None, timeout=10)
        matches = [item for item in members.members if item.user_id == user and not item.deleted_at]
        if len(matches) != 1 or matches[0].member_role not in (api_pb2.MEMBER_ROLE_MANAGER, api_pb2.MEMBER_ROLE_OWNER):
            return None
        return {"workspace_id": token.workspace_id, "actor_sha256": hashlib.sha256(user.encode()).hexdigest(),
                "role": "owner" if matches[0].member_role == api_pb2.MEMBER_ROLE_OWNER else "manager"}

    try:
        identity = synchronize_api(lookup)(client)
    except Exception:
        identity = None
    if not identity:
        raise ConnectionError("WORKSPACE_ADMIN_REQUIRED", stage="approval")
    return identity


def _listed_apps(client, environment):
    from modal._utils.async_utils import synchronize_api
    from modal_proto import api_pb2

    async def lookup(bound):
        result = await bound._stub.AppList(api_pb2.AppListRequest(environment_name=environment), retry=None, timeout=10)
        return {item.description for item in result.apps if item.state == api_pb2.APP_STATE_DEPLOYED}

    return synchronize_api(lookup)(client)


def discover_target(profile, credentials):
    """Retain a working explicit target; otherwise discover a unique compatible deployment."""
    cfg = profile.config
    sdk = _check_sdk_runtime()
    client = sdk.Client.from_credentials(*credentials)
    try:
        if lookup_workspace(client) != profile.workspace:
            raise ConnectionError("WORKSPACE_MISMATCH")

        def compatible(app, env):
            try:
                lookup_deployment(client, app, env)
                for function in (FUNCTION, SCOPE_FUNCTION):
                    sdk.Function.from_name(app, function, environment_name=env, client=client).hydrate()
                return True
            except Exception:
                return False

        if compatible(cfg.modal_app, cfg.modal_environment):
            return profile
        if (cfg.modal_app, cfg.modal_environment) != (DEFAULT_APP, "main"):
            return profile  # Advanced or existing explicit target, never silently replace it.
        envs = _list_environments(sdk, client) or [cfg.modal_environment]
        candidates = []
        for env in envs:
            try:
                apps = _listed_apps(client, env)
            except Exception:
                continue  # An explicit target can still be inspected without listing privileges.
            for app in sorted(apps):
                try:
                    target = replace(cfg, modal_app=app, modal_environment=env)
                except ValueError:
                    continue
                if compatible(app, env):
                    candidates.append(target)
        if len(candidates) > 1:
            raise ConnectionError("MULTIPLE_AI_DEPLOYMENTS")
        if candidates and not is_profile_approved_for_ai(profile):
            return replace(profile, config=replace(candidates[0], written_approval="", data_approval="",
                                                   provider_permitted=False, media_hosts=()))
        return profile
    finally:
        close_client(client)


def media_host_summary(rows):
    from collections import Counter
    from urllib.parse import urlsplit

    from .production import HOST

    hosts = Counter()
    blocked = 0
    for row in rows:
        for url in {u.strip() for u in row["designs"].split("|") + [row["thumbnail"]] if u.strip()}:
            try:
                host = urlsplit(url).hostname
                if not host or not re.fullmatch(HOST, host):
                    raise ValueError("Unsupported hostname")
                approved_target(url, (host,))
            except (ValueError, UnicodeError):
                blocked += 1
                continue
            hosts[host] += 1
    return {"hosts": [{"hostname": host, "references": count} for host, count in sorted(hosts.items())],
            "blocked_references": blocked}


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
        "approval_ready": approval_info["approved_for_ai"] and not expired,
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
        except Exception as exc:
            result["readiness_state"] = lookup_failure_code(exc)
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


def _scope_payload(profile):
    payload = {"C05_MODAL_ADMIN_JSON": json.dumps(asdict(profile.config), ensure_ascii=False)}
    if profile.config.written_approval.startswith("audit-"):
        payload["C05_MODAL_SCOPE_EXPIRES_AT"] = profile.expires_at.isoformat()
    return payload


def _deploy_packaged_app(client, app, environment):
    from modal import runner

    with _APP_DEPLOY_LOCK:
        overrides = {"PC_MODAL_APP": app, "PC_MODAL_ENVIRONMENT": environment}
        original = {key: os.environ.get(key) for key in overrides}
        os.environ.update(overrides)
        try:
            from . import modal_app_entry

            entry = importlib.reload(modal_app_entry)
            return runner.deploy_app(entry.app, name=app, environment_name=environment, client=client)
        finally:
            for key, value in original.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value


def _call_status(client, call_id):
    """What the provider says about one recorded function call: ``ended`` (returned, failed or timed out),
    ``running`` (still pending), ``not_found`` (the provider holds no record of it any more) or ``unknown``."""
    import re

    import modal
    from .modal_backend import BACKGROUND_INTERRUPTED

    if not isinstance(call_id, str):
        return "unknown"
    try:
        modal.FunctionCall.from_id(call_id, client=client).get(timeout=0)
        return "ended"
    except modal.exception.FunctionTimeoutError:
        return "ended"
    except (TimeoutError, modal.exception.TimeoutError):
        return "running"
    except modal.exception.NotFoundError:
        return "not_found"
    except modal.exception.InputCancellation:
        return "unknown"  # Cancelled is not proof that the worker stopped writing; the operator decides.
    except Exception as exc:
        return "ended" if (isinstance(exc, modal.exception.RemoteError) or (
            type(exc) is RuntimeError and re.fullmatch(
                re.escape(BACKGROUND_INTERRUPTED) + r" \([A-Za-z_][A-Za-z0-9_]{0,63}\)", str(exc)))) else "unknown"


def _call_ended(client, call_id):
    """True only when the provider reports this function call as finished or failed (not pending/unknown)."""
    return _call_status(client, call_id) == "ended"


UPDATE_CONTAINER_DRAIN_SECONDS = 60.0
UPDATE_CONTAINER_POLL_SECONDS = 3.0
_ATTEMPT_KEY = r"[0-9a-f]{16}/a[1-9][0-9]{0,3}"
_RECEIPT_FIELDS = ("key", "input_sha256", "call_id", "function_id")
_TERMINAL = ("OUTPUT_READY", "FAILED")
# Severity order of attempt verdicts. ``running`` and ``conflict`` can never be confirmed by the operator:
# the provider says the call is still going, or two worker records for one attempt disagree.
_HARD_VERDICTS = ("conflict", "running")


def _terminal_receipt(receipt, key):
    return (isinstance(receipt, dict) and receipt.get("key") == key and receipt.get("state") in _TERMINAL and
            (receipt["state"] != "OUTPUT_READY" or re.fullmatch(r"[0-9a-f]{64}", str(receipt.get("artifact_sha256")))))


def _evidence_sha256(evidence):
    return hashlib.sha256(json.dumps(evidence, sort_keys=True, separators=(",", ":"),
                                     default=str).encode("utf-8")).hexdigest()


def _classify_attempt(client, jobs, key, receipt, claim):
    """Decide one attempt from what the provider holds. Returns (verdict, terminal receipt or None, reason, evidence).

    ``verified``: the submit claim and a terminal (or provider-ended) worker receipt agree, as before RC.28.
    ``reconciled``: the submit claim expired (Modal Dict entries expire after 7 days without access), but two
    worker-written terminal records (ledger and Volume) agree, or the provider reports the recorded call ended.
    ``running``: the provider reports the call is still pending. ``conflict``: worker records disagree with each
    other or with the claim. ``unverified``: not enough left to decide (no record, call no longer known)."""
    stored = started = {}
    if jobs is not None and (not isinstance(receipt, dict) or receipt.get("state") == "RUNNING" or not claim):
        try:
            stored = read_receipt(jobs, f"/{key}/receipt.json")
            if stored or not isinstance(receipt, dict):
                started = read_receipt(jobs, f"/{key}/started.json")
        except Exception:
            raise ConnectionError("UPDATE_ACTIVITY_UNKNOWN", stage="update_guard", error_type="volume_unreadable",
                                  detail=f"Không đọc được biên nhận của attempt {key} trên Modal Volume.") from None
    ledger = receipt if isinstance(receipt, dict) else None
    evidence = {"key": key, "claim": claim if isinstance(claim, str) else None, "ledger": ledger,
                "volume_receipt": stored or None, "volume_started": started or None}
    if stored:
        origin = ledger or started
        if (not origin or not all(origin.get(field) and origin[field] == stored.get(field) for field in _RECEIPT_FIELDS)
                or not _terminal_receipt(stored, key)):
            return "conflict", None, "worker_records_disagree", evidence
        receipt = stored
    elif ledger is None and started:
        receipt = started  # The worker started this attempt; only the provider can say whether it ended.
    if isinstance(receipt, dict) and receipt.get("key") != key:
        return "conflict", None, "receipt_for_other_attempt", evidence
    if isinstance(receipt, dict) and claim and receipt.get("input_sha256") != claim:
        return "conflict", None, "receipt_input_differs_from_claim", evidence
    if not isinstance(receipt, dict):
        return "unverified", None, "no_worker_record", evidence
    if receipt.get("state") in _TERMINAL:
        if claim:
            return "verified", receipt, None, evidence  # Unchanged pre-RC.28 rule: claim and receipt agree.
        if not _terminal_receipt(receipt, key):
            return "conflict", None, "malformed_terminal_receipt", evidence
        # No claim left: a ledger receipt alone is one record; it needs the worker's Volume copy to agree.
        if stored:
            return "reconciled", receipt, "claim_expired_worker_receipts_agree", evidence
        status = _call_status(client, receipt.get("call_id"))
        evidence["call"] = status
        if status == "ended":
            return "reconciled", receipt, "claim_expired_provider_call_ended", evidence
        return ("running" if status == "running" else "unverified"), None, f"claim_expired_call_{status}", evidence
    if receipt.get("state") != "RUNNING":
        return "conflict", None, "unexpected_receipt_state", evidence
    # A worker that died or exhausted the provider's retries leaves RUNNING behind. Only a call the provider
    # reports as ended may be treated as finished.
    status = _call_status(client, receipt.get("call_id"))
    evidence["call"] = status
    if status == "ended":
        return ("verified" if claim else "reconciled"), None, (None if claim else "claim_expired_provider_call_ended"), evidence
    if status == "running":
        return "running", None, "provider_call_running", evidence
    return "unverified", None, f"call_{status}", evidence


# Auto-reconciliation of an ``unverified`` attempt (RC.28, PO 2026-12-11). Modal re-runs a failed background call
# at most this many times (``modal.Retries(max_retries=3, max_delay=30)`` in modal_app_entry, the same in every
# released worker since RC.26). Modal's API exposes the deployed timeout but not the retry policy, so this is the
# one value taken from the fingerprinted source (a test keeps them equal). The timeout is read from the deployment.
BACKGROUND_MAX_RETRIES = 3
BACKGROUND_RETRY_MAX_DELAY_SECONDS = 30
STALE_ATTEMPT_MARGIN_SECONDS = 3600.0
_LOCAL_ENDED = ("COMPLETED", "PARTIAL", "FAILED", "CANCELLED")


def _background_lifetime_seconds(client, app, environment, function_id):
    """Longest time one background call can still be alive: every provider retry running to the deployed timeout
    (plus startup and back-off). Read from the deployed function; None when it cannot be read exactly."""
    from modal._utils.async_utils import synchronize_api
    from modal_proto import api_pb2

    async def get(bound):
        return await bound._stub.FunctionGet(api_pb2.FunctionGetRequest(
            app_name=app, object_tag=BACKGROUND_FUNCTION, environment_name=environment), retry=None, timeout=10)

    try:
        response = synchronize_api(get)(client)
        data = response.function
        timeout, startup = data.timeout_secs, data.startup_timeout_secs
    except Exception:
        return None
    if (response.function_id != function_id or type(timeout) is not int or timeout <= 0
            or type(startup) is not int or startup < 0):
        return None
    runs = BACKGROUND_MAX_RETRIES + 1
    return float(runs * (timeout + startup) + BACKGROUND_MAX_RETRIES * BACKGROUND_RETRY_MAX_DELAY_SECONDS)


def _last_activity(jobs, key):
    """Newest Volume write of this attempt (its folder, and the job's uploaded input, which precedes every spawn),
    in provider time. A later write only makes the attempt look younger. None when nothing can be listed."""
    job_id = key.rpartition("/a")[0]
    newest = None
    try:
        for folder in (f"/{key}", f"/{job_id}/background"):
            for entry in jobs.listdir(folder, recursive=True):
                mtime = getattr(entry, "mtime", None)
                if type(mtime) in (int, float) and (newest is None or mtime > newest):
                    newest = mtime
    except Exception:
        return None
    return newest


def _stale_attempt(item, *, jobs, lifetime, local_session, now):
    """Whether an ``unverified`` attempt may be reconciled without asking: older than the longest a call can live,
    ended on this machine or unknown to the provider, and (checked before, by the caller) nothing running on the
    app. Returns (reason, what was seen), or (None, None): the operator is asked, as before, and the evidence the
    operator confirms stays exactly the former one (no time-varying value in its digest)."""
    if lifetime is None:
        return None, None
    last = _last_activity(jobs, item["key"]) if jobs is not None else None
    local = None
    if local_session is not None:
        try:
            local = local_session(item["job_id"])
        except Exception:
            local = None
    local = ({"attempt": local.get("attempt"), "state": local.get("state")} if isinstance(local, dict) else None)
    call_not_found = str(item.get("reason") or "").endswith("call_not_found")
    local_ended = bool(local and type(local["attempt"]) is int and (
        local["attempt"] > item["attempt"] or local["attempt"] == item["attempt"] and local["state"] in _LOCAL_ENDED))
    age = None if last is None else round(now - last, 3)
    if age is None or age <= lifetime + STALE_ATTEMPT_MARGIN_SECONDS or not (local_ended or call_not_found):
        return None, None
    seen = {"lifetime_seconds": lifetime, "margin_seconds": STALE_ATTEMPT_MARGIN_SECONDS, "last_activity": last,
            "age_seconds": age, "local": local,
            "provider_idle": True}  # The caller returned from the idle check (no container, queue or input) just before.
    return "stale_" + ("call_not_found" if call_not_found else "local_ended"), seen


def _blocked_attempts_error(blocked):
    hard = [item for item in blocked if item["verdict"] in _HARD_VERDICTS]
    shown = hard or blocked
    first = shown[0]
    names = ", ".join(item["key"] for item in shown[:5]) + (f" (+{len(shown) - 5})" if len(shown) > 5 else "")
    if hard:
        error_type = "attempt_running" if first["verdict"] == "running" else "attempt_conflict"
        detail = (f"Attempt {names} vẫn đang chạy trên Modal." if first["verdict"] == "running" else
                  f"Attempt {names} có biên nhận không nhất quán trên Modal.")
        return ConnectionError("JOB_ACTIVE_OR_UNKNOWN", stage="update_guard", error_type=error_type, detail=detail,
                               attempts=shown)
    return ConnectionError("ATTEMPT_UNVERIFIED", stage="update_guard", error_type="attempt_unverified",
                           detail=f"Không xác định được attempt {names} đã dừng hay chưa.", attempts=shown)


def _assert_update_idle(client, ledger, app_id, environment, *, jobs=None, functions=(), abandoned=None,
                        confirmed=None, lifetime=None, local_session=None, now=None):
    """Block the update unless nothing on the provider can still be running. Returns the audit records of the
    attempts that passed by reconciliation or by explicit operator confirmation (nothing is written here).

    ``abandoned`` maps job_id -> (attempt, input_sha256) for paused jobs the operator explicitly abandoned. Such a
    job stops blocking only when the provider's own record agrees: the *latest* attempt is exactly the abandoned
    one, it ended as a verified terminal PARTIAL receipt, and it was claimed for the same input. Anything else
    (a newer attempt, another input, a missing or running receipt) keeps blocking, as before.

    ``confirmed`` maps attempt key -> evidence_sha256 the operator confirmed as stopped. It lets an ``unverified``
    attempt pass only while the provider's evidence is exactly what the operator saw; ``running`` and ``conflict``
    attempts, queued work and running containers are never confirmable.

    ``lifetime`` (seconds, from the deployed function; None disables this) lets an ``unverified`` attempt pass
    without asking when, at the same time, its last Volume write is older than ``lifetime`` plus a safety margin,
    ``local_session(job_id)`` shows it ended on this machine or the provider no longer knows its call, and the app
    has no running container, queued work or running input (checked first, as always). It is recorded as
    ``reconciled`` with what was seen. ``running`` and ``conflict`` attempts are never reconciled this way."""
    abandoned = abandoned or {}
    confirmed = confirmed or {}
    from modal._utils.async_utils import synchronize_api
    from modal_proto import api_pb2

    async def list_apps(bound):
        return await bound._stub.AppList(api_pb2.AppListRequest(environment_name=environment), retry=None, timeout=10)

    def snapshot():
        found = [app for app in synchronize_api(list_apps)(client).apps if app.app_id == app_id]
        if len(found) != 1 or found[0].state != api_pb2.APP_STATE_DEPLOYED:
            raise ConnectionError("UPDATE_ACTIVITY_UNKNOWN", stage="update_guard", error_type="app_state_unknown")
        return found[0].n_running_tasks, [function.get_current_stats() for function in functions]

    try:
        entries = {key: value for key, value in ledger.items() if isinstance(key, str) and
                   key.startswith(("submit:", "run:"))}
        # Our own single-use CPU scope probe stays in AppList while it shuts down, and the provider's runner
        # count does not include it. Queued work or running inputs block at once; a bare container count is
        # given a bounded time to drain, and still blocks the update if it never does.
        deadline = time.monotonic() + UPDATE_CONTAINER_DRAIN_SECONDS
        while True:
            tasks, stats = snapshot()
            if any(s.backlog or s.num_running_inputs for s in stats):
                raise ConnectionError("JOB_ACTIVE_OR_UNKNOWN", stage="update_guard", error_type="queue_active",
                                      detail="Modal reports queued work or running inputs.")
            if not tasks:
                break
            if time.monotonic() >= deadline:
                raise ConnectionError("JOB_ACTIVE_OR_UNKNOWN", stage="update_guard", error_type="container_active",
                                      detail=f"Modal still reports {tasks} running container(s) with no queued work.")
            time.sleep(UPDATE_CONTAINER_POLL_SECONDS)
    except ConnectionError:
        raise
    except Exception:
        raise ConnectionError("UPDATE_ACTIVITY_UNKNOWN", stage="update_guard", error_type="provider_unreadable") from None
    keys = {key.split(":", 1)[1] for key in entries}
    latest, blocked, records = {}, [], []
    for key in sorted(keys):
        if not re.fullmatch(_ATTEMPT_KEY, key):
            raise ConnectionError("JOB_ACTIVE_OR_UNKNOWN", stage="update_guard", error_type="attempt_conflict",
                                  detail="The attempt ledger holds a key that is not an attempt.")
        claim = entries.get(f"submit:{key}")
        verdict, receipt, reason, evidence = _classify_attempt(client, jobs, key, entries.get(f"run:{key}"), claim)
        job_id, _, attempt = key.rpartition("/a")
        if verdict == "unverified":
            stale, seen = _stale_attempt({"key": key, "job_id": job_id, "attempt": int(attempt), "reason": reason},
                                         jobs=jobs, lifetime=lifetime, local_session=local_session,
                                         now=time.time() if now is None else now)
            if stale is not None:
                verdict, reason = "reconciled", stale
                evidence["stale_check"] = seen
        digest = _evidence_sha256(evidence)
        item = {"key": key, "job_id": job_id, "attempt": int(attempt), "verdict": verdict, "reason": reason,
                "evidence_sha256": digest}
        if verdict == "unverified" and confirmed.get(key) == digest:
            records.append(dict(item, source="operator_confirmed", evidence=evidence))
            if int(attempt) > latest.get(job_id, (0, None, None))[0]:
                latest[job_id] = (int(attempt), None, None)  # Superseded earlier attempts; outcome unknown.
            continue
        if verdict not in ("verified", "reconciled"):
            blocked.append(item)
            continue
        if verdict == "reconciled":
            records.append(dict(item, source="reconciled", evidence=evidence))
            if receipt is None and int(attempt) > latest.get(job_id, (0, None, None))[0]:
                latest[job_id] = (int(attempt), None, None)  # Stale and stopped; outcome unknown (as confirmed).
        if receipt is not None and int(attempt) > latest.get(job_id, (0, None, None))[0]:
            latest[job_id] = (int(attempt), receipt.get("outcome"), claim or receipt.get("input_sha256"))
    if blocked:
        raise _blocked_attempts_error(blocked)
    for job_id, (attempt, outcome, claim) in latest.items():
        if outcome == "PARTIAL":
            if tuple(abandoned.get(job_id) or ()) == (attempt, claim):
                continue
            raise ConnectionError("JOB_ACTIVE_OR_UNKNOWN", stage="update_guard", error_type="attempt_paused",
                                  detail=f"Attempt {job_id}/a{attempt} has a resumable checkpoint. "
                                         "Tiếp tục phiên để hoàn tất, hoặc Bỏ phiên (kết quả đã lưu được giữ lại).",
                                  attempts=[{"key": f"{job_id}/a{attempt}", "job_id": job_id, "attempt": attempt,
                                             "verdict": "paused", "reason": "resumable_checkpoint"}])
    return records


def switch_to_public_https(client, sdk, profile, directory, identity, *, via):
    """Move a list scope to the public HTTPS media policy (PO 2026-12-11), keeping approval and its end.

    Called only once the deployed worker is this Desktop's own (it knows the policy), never for a paused job's
    scope. Writes an audit record first (previous hosts and both scope hashes), then the Secret, then the local
    profile; a failure leaves the list scope in force on both sides or is reported, never silent."""
    cfg = profile.config
    new_cfg = replace(cfg, media_hosts=(PUBLIC_HTTPS,))
    switched = replace(profile, config=new_cfg)
    now = datetime.now(timezone.utc)
    audit_id = "audit-" + uuid.uuid4().hex
    audit = {"id": audit_id, "kind": "media_policy", "media_policy": "public_https", "via": via,
             "confirmed_at": now.isoformat(), "workspace": profile.workspace, "profile_id": profile.id,
             "app": cfg.modal_app, "environment": cfg.modal_environment, "approval": cfg.written_approval,
             "expires_at": profile.expires_at.isoformat(), "media_hosts": [PUBLIC_HTTPS],
             "previous_media_hosts": list(cfg.media_hosts), "previous_scope_sha256": scope_sha(cfg),
             "scope_sha256": scope_sha(new_cfg), **(identity or {})}
    _atomic_write_text(Path(directory) / "modal-scope-audit" / f"{audit_id}.json", json.dumps(audit, indent=2))
    try:
        secret = sdk.Secret.from_name(f"{cfg.modal_app}-scope", environment_name=cfg.modal_environment, client=client)
        secret.update(_scope_payload(switched))
    except Exception as exc:
        raise ConnectionError("SCOPE_SECRET_SETUP_FAILED", stage="scope_secret", error_type=_safe_exc_name(exc),
                              detail=_sanitize_modal_error_detail(exc)) from None
    logger.info("Media policy: public HTTPS (scope %s -> %s, audit %s)", audit["previous_scope_sha256"][:12],
                audit["scope_sha256"][:12], audit_id)
    return save_profile_entry(directory, profile_id=profile.id, workspace=profile.workspace, scope=new_cfg,
                              expires_at=profile.expires_at.isoformat(), replace=True)


def update_existing_worker(profile, credentials, *, expected_deployment, on_verified=None, abandoned=None,
                           confirmed=None, on_guard_records=None, local_session=None, directory=None):
    """Upgrade code only, using the pre-existing scope and storage without bootstrapping GPU.

    ``on_guard_records`` receives the attempts the guard let through by reconciliation or operator confirmation,
    before anything is written to Modal; if it raises (e.g. the audit log cannot be written), nothing is deployed.

    ``directory`` (the Desktop's profile folder): once the new worker is deployed and verified on the old scope, a
    list scope moves to the public HTTPS media policy (``switch_to_public_https``), and ``on_verified`` then
    receives the switched profile as a third argument."""
    from .modal_connection import connect

    _require_workspace_setup_approval(profile)
    sdk = _check_sdk_runtime()
    cfg = profile.config
    app, env = cfg.modal_app, cfg.modal_environment
    expected_worker = worker_compatibility_sha256()
    expected_bundle = worker_bundle_sha256()
    client = sdk.Client.from_credentials(*credentials)
    try:
        person = _role_and_identity(client, profile.workspace)
        identity = lookup_deployment(client, app, env)
        if identity != expected_deployment:
            raise ConnectionError("DEPLOYMENT_CHANGED")
        ledger = sdk.Dict.from_name(f"{app}-attempts", environment_name=env, client=client)
        jobs = sdk.Volume.from_name(f"{app}-jobs", environment_name=env, client=client)
        cache = sdk.Volume.from_name(f"{app}-models", environment_name=env, client=client)
        probe = sdk.Function.from_name(app, SCOPE_FUNCTION, environment_name=env, client=client)
        for resource in (ledger, jobs, cache, probe):
            resource.hydrate()
        from . import deploy_config

        expected_config = deploy_config.expected_sha256(os.environ)  # None: the Desktop expresses no configuration.
        deploy_config.log_desktop_configuration(os.environ, logger, "Update AI")
        try:
            verify_scope_and_worker(probe, scope_sha(cfg), expected_worker)
            if expected_config is None or deployment_config_matches(probe, scope_sha(cfg), expected_worker,
                                                                    expected_config):
                logger.info("Update AI: worker and configuration already current; nothing to deploy")
                raise ConnectionError("UPDATE_NOT_REQUIRED")
            # Same code, different baked environment (e.g. PC_RECOVERY_POLICY): deploy so the image carries it.
            logger.info("Update AI: same worker code, deployed configuration differs from the Desktop's; deploying")
        except ConnectionError as exc:
            if exc.code != "WORKER_VERSION_MISMATCH":
                raise
        functions = [probe, sdk.Function.from_name(app, FUNCTION, environment_name=env, client=client)]
        verified_background = sdk.Function.from_name(app, BACKGROUND_FUNCTION, environment_name=env, client=client)
        try:
            verified_background.hydrate()
        except sdk.exception.NotFoundError:
            pass  # Deployments predating background execution have no such function.
        else:
            functions.append(verified_background)
        lifetime = None
        if functions[-1] is verified_background:
            lifetime = _background_lifetime_seconds(client, app, env, verified_background.object_id)
            if lifetime is None:
                logger.warning("Update AI guard: deployed background timeout unreadable; stale attempts are asked")
        records = _assert_update_idle(client, ledger, identity[0], env, jobs=jobs, functions=functions,
                                      abandoned=abandoned, confirmed=confirmed, lifetime=lifetime,
                                      local_session=local_session)
        if records and on_guard_records is not None:
            on_guard_records(records)
        if lookup_deployment(client, app, env) != identity:
            raise ConnectionError("DEPLOYMENT_CHANGED")
        _require_workspace_setup_approval(profile)
        _deploy_packaged_app(client, app, env)
        current = lookup_deployment(client, app, env)
        if current[0] != identity[0] or current[1] <= identity[1]:
            raise ConnectionError("DEPLOYMENT_CHANGED")
        handles = (sdk.Dict.from_name(f"{app}-attempts", environment_name=env, client=client),
                   sdk.Volume.from_name(f"{app}-jobs", environment_name=env, client=client),
                   sdk.Volume.from_name(f"{app}-models", environment_name=env, client=client))
        for before, after in zip((ledger, jobs, cache), handles):
            after.hydrate()
            if before.object_id != after.object_id:
                raise ConnectionError("DEPLOYMENT_CHANGED")
        new_probe = sdk.Function.from_name(app, SCOPE_FUNCTION, environment_name=env, client=client)
        verify_scope_and_worker(new_probe, scope_sha(cfg), expected_worker, expected_bundle_sha256=expected_bundle)
        if expected_config is not None and not deployment_config_matches(new_probe, scope_sha(cfg), expected_worker,
                                                                         expected_config):
            raise config_mismatch_error()  # The deployment did not take the requested configuration.
        active = profile
        # Only a Desktop-managed scope (Thiết lập AI, audit-…) moves; an externally approved scope keeps its list.
        if directory is not None and cfg.written_approval.startswith("audit-") and not is_public_https(cfg.media_hosts):
            active = switch_to_public_https(client, sdk, profile, directory, person, via="update_ai")
            verify_scope_and_worker(new_probe, scope_sha(active.config), expected_worker,
                                    expected_bundle_sha256=expected_bundle)
        transport = connect(active, credentials, sdk=sdk, expected_worker_sha256=expected_worker)
        try:
            if ((transport.binding["app_id"], transport.binding["deployment_version"]) != current
                    or transport.binding["scope_function_id"] != new_probe.object_id):
                raise ConnectionError("DEPLOYMENT_CHANGED")
            if transport.worker_sha256 != expected_worker or transport.worker_bundle_sha256 != expected_bundle:
                raise ConnectionError("WORKER_BUNDLE_MISMATCH", stage="scope_probe")
            inspection = inspect_workspace(active, credentials, sdk=sdk)
            if on_verified is not None:
                if active is profile:
                    on_verified(transport, inspection)
                else:
                    on_verified(transport, inspection, active)
                transport = None  # The adapter owns the newly verified client now.
        finally:
            if transport is not None:
                close_client(transport.client)
        return {"inspection": inspection, "deployment_version": current[1], "guard_records": len(records or ()),
                "compatibility_sha256": expected_worker, "bundle_sha256": expected_bundle,
                "media_policy": "public_https" if is_public_https(active.config.media_hosts) else "host_list"}
    finally:
        close_client(client)


def guided_setup(profile, credentials, *, directory, action, hosts=(), upload_sha256=None, keep_deployment=False):
    """Convert an explicit confirmation and a verified role into a bounded provider operation.

    ``keep_deployment``: a paused job must still continue after this renewal. The deployed worker keeps the job's
    binding (deployment ids and scope hash) and refuses any other, so the renewal keeps the scope itself: the same
    approval reference and the same media hosts, with only the end moved 7 days on. A new audit record (``renews``
    names the original) records who renewed. Anything that would change the scope, deploy, rebuild or bootstrap is
    refused before any approval is written.
    """
    from .modal_connection import connect
    from .production import worker_compatibility_candidates

    sdk = _check_sdk_runtime()
    current = inspect_workspace(profile, credentials, sdk=sdk)
    if not current["workspace_matches"]:
        raise ConnectionError("WORKSPACE_MISMATCH")
    cfg = profile.config
    dep = current["deployment"]
    compatible = dep["exists"] and dep["run_gpu_ready"] and dep["scope_fn_ready"]
    if dep["exists"] and not compatible:
        raise ConnectionError("INCOMPATIBLE_DEPLOYMENT")
    if action == "enable_scope" and not current["infrastructure_ready"]:
        raise ConnectionError("SETUP_REQUIRED")
    if keep_deployment:
        storage = current.get("storage") or {}
        if (not compatible or not storage.get("all_ready") or current["model_cache"]["status"] != "ready"
                or not cfg.written_approval.startswith("audit-") or not is_profile_approved_for_ai(profile)
                or tuple(sorted(set(hosts))) != tuple(sorted(cfg.media_hosts))):
            raise ConnectionError("RESUMABLE_JOB_SCOPE_LOCKED", stage="update_guard")

    if keep_deployment or action != "setup_ai":
        effective_hosts = tuple(sorted(set(hosts))) if hosts else (AUTO_POLICY_HOST,)
    else:
        # Thiết lập AI always ends on this Desktop's worker (verified below, deployed when older), which fetches from
        # every public HTTPS host: no host list is asked or kept (PO 2026-12-11).
        effective_hosts = (PUBLIC_HTTPS,)

    client = sdk.Client.from_credentials(*credentials)
    try:
        identity = _role_and_identity(client, profile.workspace)
        if not compatible:
            try:
                if cfg.modal_app in _listed_apps(client, cfg.modal_environment):
                    raise ConnectionError("INCOMPATIBLE_DEPLOYMENT")
            except ConnectionError:
                raise
            except Exception:
                if current["environment"]["exists"] or not current["environment"]["available"]:
                    raise ConnectionError("DEPLOYMENT_UNAVAILABLE") from None
                # The authenticated environment list can establish that a new target does not exist yet.

        now = datetime.now(timezone.utc)
        audit_id = "audit-" + uuid.uuid4().hex
        if keep_deployment:
            approved = replace(profile, expires_at=now + timedelta(days=GUIDED_SCOPE_DAYS))
        else:
            approved = replace(profile, expires_at=now + timedelta(days=GUIDED_SCOPE_DAYS),
                               config=replace(cfg, provider_permitted=True, media_hosts=effective_hosts,
                                              written_approval=audit_id, data_approval=audit_id))
        audit = {"id": audit_id, **({"renews": cfg.written_approval} if keep_deployment else {}),
                 "confirmed_at": now.isoformat(), "expires_at": approved.expires_at.isoformat(),
                 "workspace": profile.workspace, "profile_id": profile.id, "app": cfg.modal_app,
                 "environment": cfg.modal_environment, "action": action, "media_hosts": list(effective_hosts),
                 "media_policy": "public_https" if PUBLIC_HTTPS in effective_hosts else "host_list",
                 "input_sha256": upload_sha256, "max_seconds": cfg.max_seconds,
                 "confirmed_compute_authority": True,
                 "confirmed_data_authority": bool(set(effective_hosts) - {AUTO_POLICY_HOST}),
                 "scope_sha256": scope_sha(approved.config), **identity}
        _atomic_write_text(directory / "modal-scope-audit" / f"{audit_id}.json", json.dumps(audit, indent=2))

        storage = current.get("storage") or {}
        volumes_ready = bool(storage.get("all_ready") or (storage.get("jobs_volume") and storage.get("models_volume")))
        deployed = False
        if not compatible or not volumes_ready:
            deploy_workspace_infrastructure(approved, credentials, sdk=sdk, audited_setup=True)
            deployed = True
        elif not storage.get("all_ready") and not storage.get("attempts_dict"):
            try:
                sdk.Dict.from_name(
                    f"{cfg.modal_app}-attempts",
                    create_if_missing=True,
                    environment_name=cfg.modal_environment,
                    client=client,
                ).hydrate()
            except Exception:
                deploy_workspace_infrastructure(approved, credentials, sdk=sdk, audited_setup=True)
                deployed = True

        # An explicitly authorized scope change uses update(), not create(allow_existing=True).
        _require_workspace_setup_approval(approved, audited_setup=True)
        secret_name = f"{cfg.modal_app}-scope"
        try:
            sdk.Secret.objects.create(secret_name, _scope_payload(approved), allow_existing=True,
                                      environment_name=cfg.modal_environment, client=client)
            secret = sdk.Secret.from_name(secret_name, environment_name=cfg.modal_environment, client=client)
            secret.update(_scope_payload(approved))
        except Exception as exc:
            exc_type = _safe_exc_name(exc)
            detail = _sanitize_modal_error_detail(exc)
            logger.error(
                "Modal guided setup failed at stage=scope_secret error_type=%s workspace=%s app=%s env=%s detail=%s",
                exc_type,
                profile.workspace,
                cfg.modal_app,
                cfg.modal_environment,
                detail or "-",
            )
            raise ConnectionError("SCOPE_SECRET_SETUP_FAILED", stage="scope_secret", error_type=exc_type, detail=detail) from None

        if action == "setup_ai" and not deployed and hasattr(sdk, "Function"):
            try:
                probe = sdk.Function.from_name(
                    cfg.modal_app,
                    SCOPE_FUNCTION,
                    environment_name=cfg.modal_environment,
                    client=client,
                )
                # A paused job runs on the worker it started on, which may be an earlier released one.
                verify_scope_and_worker(probe, scope_sha(approved.config), worker_compatibility_candidates()
                                        if keep_deployment else worker_compatibility_sha256())
            except ConnectionError as exc:
                if exc.code == "WORKER_VERSION_MISMATCH" and not keep_deployment:
                    deploy_workspace_infrastructure(approved, credentials, sdk=sdk, audited_setup=True)
                    deployed = True
                else:
                    raise

        if action == "setup_ai" and current["model_cache"]["status"] != "ready":
            cache = bootstrap_workspace_model_cache(approved, credentials, sdk=sdk, audited_setup=True)
            if cache["inspection"]["model_cache"]["status"] != "ready":
                raise ConnectionError("PREFLIGHT_FAILED", stage="preflight")

        expected_worker = ((worker_compatibility_candidates() if keep_deployment else worker_compatibility_sha256())
                           if hasattr(sdk, "Function") else None)
        transport = connect(approved, credentials, sdk=sdk, expected_worker_sha256=expected_worker)
        close_client(transport.client)
        saved = save_profile_entry(directory, profile_id=profile.id, workspace=profile.workspace,
                                   scope=approved.config, expires_at=approved.expires_at.isoformat(), replace=True)
        return {"audit_id": audit_id, "inspection": inspect_workspace(saved, credentials, sdk=sdk)}
    finally:
        close_client(client)


def _require_workspace_setup_approval(profile: Profile, *, audited_setup=False) -> None:
    cfg = profile.config
    locked_setup = (audited_setup and not cfg.provider_permitted and not cfg.media_hosts
                    and cfg.written_approval == cfg.data_approval and cfg.written_approval.startswith("audit-"))
    if not locked_setup and not is_profile_approved_for_ai(profile):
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
    audited_setup: bool = False,
) -> dict[str, Any]:
    """Explicit admin-confirmed deployment of <app>-scope Secret and Modal App (CPU build only)."""
    _require_workspace_setup_approval(profile, audited_setup=audited_setup)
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

        _require_workspace_setup_approval(profile, audited_setup=audited_setup)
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
        _require_workspace_setup_approval(profile, audited_setup=audited_setup)
        scope_payload = _scope_payload(profile)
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
                sec_handle = sdk.Secret.from_name(f"{app_name}-scope", environment_name=env_name, client=client)
                if hasattr(sec_handle, "update"):
                    sec_handle.update(scope_payload)
        except Exception as exc:
            exc_type = _safe_exc_name(exc)
            detail = _sanitize_modal_error_detail(exc)
            logger.error(
                "Modal setup failed at stage=scope_secret error_type=%s workspace=%s app=%s env=%s detail=%s",
                exc_type,
                profile.workspace,
                app_name,
                env_name,
                detail or "-",
            )
            raise ConnectionError("SCOPE_SECRET_SETUP_FAILED", stage="scope_secret", error_type=exc_type, detail=detail) from None

        # 3. Deploy the exact packaged modal_app_entry reusing C05 modal_worker (CPU build only)
        _require_workspace_setup_approval(profile, audited_setup=audited_setup)
        try:
            if deploy_fn is not None:
                deploy_result = deploy_fn(app_name=app_name, environment_name=env_name, client=client)
            else:
                deploy_result = _deploy_packaged_app(client, app_name, env_name)
                # Ensure <app>-attempts Dict exists so storage['all_ready'] is True for partial-setup resume.
                try:
                    sdk.Dict.from_name(
                        f"{app_name}-attempts",
                        create_if_missing=True,
                        environment_name=env_name,
                        client=client,
                    ).hydrate()
                except Exception:
                    pass
        except ConnectionError:
            raise
        except Exception as exc:
            exc_type = _safe_exc_name(exc)
            detail = _sanitize_modal_error_detail(exc)
            logger.error(
                "Modal setup failed at stage=deploy_app error_type=%s workspace=%s app=%s env=%s detail=%s",
                exc_type,
                profile.workspace,
                app_name,
                env_name,
                detail or "-",
            )
            raise ConnectionError("DEPLOY_FAILED", stage="deploy_app", error_type=exc_type, detail=detail) from None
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
    audited_setup: bool = False,
) -> dict[str, Any]:
    """Explicit admin-confirmed one-time GPU T4 preflight-hf04 model cache bootstrap."""
    _require_workspace_setup_approval(profile, audited_setup=audited_setup)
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
            _require_workspace_setup_approval(profile, audited_setup=audited_setup)
            call = fn.spawn(PREFLIGHT_KEY)
            call_id = getattr(call, "object_id", None)
            outcome = call.get(timeout=timeout_seconds)
        except ConnectionError:
            raise
        except Exception as exc:
            exc_type = _safe_exc_name(exc)
            detail = _sanitize_modal_error_detail(exc)
            logger.error(
                "Modal preflight failed at stage=preflight error_type=%s workspace=%s app=%s env=%s detail=%s",
                exc_type,
                profile.workspace,
                app_name,
                env_name,
                detail or "-",
            )
            raise ConnectionError("PREFLIGHT_FAILED", stage="preflight", error_type=exc_type, detail=detail) from None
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
        """Link an account without granting compute or data access."""
        if request_meta.keys() - {"profile_id", "modal_app", "modal_environment"}:
            raise ConnectionError("INVALID_PROFILE_CONFIG")
        desired_profile_id = str(request_meta.get("profile_id") or "").strip().lower()
        if desired_profile_id and not PROFILE_ID.fullmatch(desired_profile_id):
            raise ConnectionError("INVALID_PROFILE_CONFIG")
        modal_app = str(request_meta.get("modal_app") or "pc-c05-v2").strip().lower()
        modal_env = str(request_meta.get("modal_environment") or "main").strip()
        try:
            scope = build_profile_scope(modal_app=modal_app, modal_environment=modal_env)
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
                if not desired_profile_id:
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
                    expires_at=_default_expires_at(90),
                    replace=False,
                )
                write_credentials_atomic(self.config_dir, profile_id, tid, tsec)
                if sdk_override is None:
                    try:
                        discovered = discover_target(saved, (tid, tsec))
                        if discovered != saved:
                            saved = save_profile_entry(
                                self.config_dir,
                                profile_id=profile_id,
                                workspace=discovered.workspace,
                                scope=discovered.config,
                                expires_at=discovered.expires_at.isoformat(),
                                replace=True,
                            )
                    except ConnectionError:
                        pass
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
        guided_runner: Callable[..., dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        actions = ("setup_ai", "enable_scope", "update_ai") if guided_runner else ("deploy_app_and_scope", "bootstrap_model_cache")
        if action not in actions:
            raise ConnectionError("INVALID_SETUP_REQUEST")
        if acknowledge_cost_and_permissions is not True or confirm_workspace != profile.workspace:
            raise ConnectionError("ADMIN_CONFIRMATION_REQUIRED")

        if guided_runner is None:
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
                "error_detail": None,
                "error_attempts": None,
                "started_at": datetime.now(timezone.utc).isoformat(),
                "finished_at": None,
            }
            self._jobs[setup_id] = job
            self._active_job_id = setup_id

        def _worker():
            try:
                runner = guided_runner or (self._deploy_runner if action == "deploy_app_and_scope" else self._cache_runner)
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
                    job["error_detail"] = exc.detail
                    job["error_attempts"] = exc.attempts
                    job["finished_at"] = datetime.now(timezone.utc).isoformat()
            except Exception as exc:
                exc_type = _safe_exc_name(exc)
                detail = _sanitize_modal_error_detail(exc)
                stage = "deploy_app" if action in ("deploy_app_and_scope", "setup_ai", "update_ai") else "preflight"
                logger.error("Modal setup manager failed at stage=%s error_type=%s workspace=%s detail=%s", stage, exc_type, profile.workspace, detail or "-")
                with self._lock:
                    job["state"] = "FAILED"
                    job["error"] = "DEPLOY_FAILED" if stage == "deploy_app" else "PREFLIGHT_FAILED"
                    job["error_stage"] = stage
                    job["error_type"] = exc_type
                    job["error_detail"] = detail
                    job["finished_at"] = datetime.now(timezone.utc).isoformat()
            finally:
                with self._lock:
                    if self._active_job_id == setup_id:
                        self._active_job_id = None

        threading.Thread(target=_worker, daemon=True, name=f"modal-setup-{setup_id}").start()
        return self.status(setup_id)

    def busy(self) -> bool:
        with self._lock:
            return self._active_job_id is not None

    def status(self, setup_id: str) -> dict[str, Any]:
        with self._lock:
            job = self._jobs.get(setup_id)
            if job is None:
                raise ConnectionError("UNKNOWN_SETUP_JOB")
            return dict(job)
