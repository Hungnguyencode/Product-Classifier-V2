"""Minimal admin configuration and injectable C03/C04/C05 backend adapters for Local UI.

- Strictly follows `docs/engineering/C03_CONTRACT.md`, `C04_CONTRACT.md`, and `C05_CONTRACT.md`.
- Supports disk-backed job recovery across application restarts by reusing C05 persisted
  job directories (`job.json`, `input.json`, verified `result-a*.zip`, `exports/`).
- Prevents duplicate remote submissions when a previous attempt is active or UNKNOWN.
- Provisional default GPU configuration: single GPU `[0]`; dual GPU `[0, 1]` is opt-in
  via administrator configuration only.
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import os
import re
import threading
import time
import uuid
import zipfile
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Protocol

from . import user_messages
from .engine_v2 import _lease

# One INFO line per observed state change of a Cloud job (desktop.log): separates provider queueing, worker run,
# artifact download and local sync. Job id, states, durations and exception type names only.
timeline = logging.getLogger("product_classifier.timeline")
logger = logging.getLogger(__name__)
from .io import ExportSummary, export_results
from .production import ProductionBackend, ProductionConfig
from .remote import RemoteError, kaggle_cli

ACTIVE_OR_UNKNOWN_REMOTE_STATES = frozenset(
    {"SUBMITTING", "QUEUED", "RUNNING", "UNKNOWN", "OUTPUT_READY"}
)


def job_timing(snap):
    """Submit -> Hoàn tất for the current attempt and where it went (seconds, from this machine's clock and the
    worker's own result). Each part is None when unknown; nothing is estimated."""
    def number(value):
        return value if type(value) in (int, float) and math.isfinite(value) else None

    result = snap.get("result") if isinstance(snap.get("result"), dict) else {}
    submit, spawn = number(snap.get("submit_requested_at")), number(snap.get("modal_spawn_started_at"))
    ready = number(snap.get("results_ready_at"))
    worker_start, wall = number(result.get("worker_started_at")), number(result.get("worker_wall_seconds"))
    elapsed, setup = number(result.get("elapsed_seconds")), number(result.get("setup_seconds"))
    if submit is None:
        return None

    def span(start, end):
        return round(end - start, 1) if start is not None and end is not None and end >= start else None

    single = snap.get("attempt") == 1 and snap.get("resume_from") is None  # Cumulative values = this attempt.
    worker_end = worker_start + wall if worker_start is not None and wall is not None and single else None
    return {"submit_to_completed_seconds": span(submit, ready),
            "submit_seconds": span(submit, spawn),
            "queue_and_container_seconds": span(spawn, worker_start),
            "setup_seconds": round(setup, 1) if setup is not None and single else None,
            "inference_seconds": round(elapsed - setup, 1) if elapsed is not None and setup is not None and single
            else None,
            "worker_seconds": round(wall, 1) if wall is not None and single else None,
            "sync_seconds": span(worker_end, ready)}


RESTORE_WAIT_SECONDS = 180  # Longest a submission waits for the saved connection's background verification.


def _profile_digest(profile):
    """Public fingerprint of a saved profile (workspace, scope, approval and its end); no credential."""
    from dataclasses import asdict

    return hashlib.sha256(json.dumps({"id": profile.id, "workspace": profile.workspace,
                                      "config": asdict(profile.config),
                                      "expires_at": profile.expires_at.isoformat()},
                                     sort_keys=True, default=str).encode("utf-8")).hexdigest()


def _public_binding(binding):
    if not isinstance(binding, dict):
        return None
    fields = ("workspace", "environment", "app", "app_id", "deployment_version", "function_id")
    return {key: binding[key] for key in fields if key in binding}


def humanize_error_vi(error_text: str | None) -> str:
    """Translate technical backend/auth/quota errors into clear Vietnamese guidance for employees."""
    if not error_text:
        return ""
    if user_messages.is_user_facing(error_text):
        return error_text.strip()  # Already an actionable Vietnamese instruction authored by this client.
    low = error_text.lower()
    if any(tok in low for tok in ("modal", "deployment", "function", "sdk")):
        if any(tok in low for tok in ("could not be confirmed", "monitor this existing attempt", "unknown")):
            return (
                "Không thể xác nhận phản hồi từ Modal. "
                "Không gửi lại phiên mới; vui lòng nhấn Theo dõi để kiểm tra trạng thái phiên hiện có."
            )
        if any(tok in low for tok in ("artifact unavailable", "hash mismatch")):
            return (
                "Chưa tải hoặc xác minh được gói kết quả từ Modal. "
                "Vui lòng nhấn Theo dõi để thử tải lại kết quả đã lưu."
            )
        if any(tok in low for tok in ("sdk", "install")):
            return (
                "Môi trường cục bộ thiếu phiên bản Modal SDK yêu cầu. "
                "Vui lòng liên hệ quản trị viên kiểm tra cài đặt Modal."
            )
    if any(tok in low for tok in ("401", "403", "unauthorized", "account access", "kaggle cli", "credential", "token", "auth")):
        return (
            "Xác thực Kaggle đã hết hạn hoặc chưa được cấu hình. "
            "Vui lòng liên hệ quản trị viên kiểm tra tệp kaggle.json và trạng thái tài khoản Kaggle."
        )
    if any(tok in low for tok in ("quota", "gpu", "rate limit", "429", "limit exceeded", "accelerator")):
        return (
            "Hạn mức GPU Kaggle hiện không khả dụng hoặc đã hết quota tuần. "
            "Vui lòng thử lại sau hoặc báo quản trị viên kiểm tra hạn mức tài khoản."
        )
    if any(tok in low for tok in ("not authorized", "not connected", "provider_permitted", "data_approval", "provider and data authorization")):
        return (
            "Hệ thống AI thật chưa hoàn tất cấu hình quản trị viên (chủ sở hữu Kaggle, phê duyệt nhà cung cấp, "
            "phê duyệt dữ liệu hoặc danh sách tên miền ảnh). Vui lòng liên hệ quản trị viên."
        )
    if "unapproved media url" in low:
        return (
            "Tệp sản phẩm chứa đường dẫn ảnh không thuộc danh sách tên miền HTTPS đã được phê duyệt. "
            "Vui lòng kiểm tra lại cột designs/thumbnail hoặc liên hệ quản trị viên."
        )
    if "duplicate submission blocked" in low:
        return (
            "Đang có một phiên phân loại chưa kết thúc hoặc chưa rõ trạng thái. "
            "Vui lòng theo dõi phiên hiện có thay vì gửi trùng."
        )
    if "unknown" in low and "do not resubmit" in low:
        return (
            "Tạm mất kết nối khi kiểm tra trạng thái từ xa (UNKNOWN). "
            "Không gửi lại phiên mới; vui lòng nhấn Theo dõi để kiểm tra lại phiên cũ."
        )
    return "Đã xảy ra lỗi kỹ thuật khi xử lý phiên. Vui lòng mở mục Quản trị viên để xem chi tiết chẩn đoán."

_ROOT_LOCKS_GUARD = threading.Lock()
_ROOT_LOCKS: dict[Path, threading.Lock] = {}


def _get_root_lock(jobs_root: Path) -> threading.Lock:
    resolved = Path(jobs_root).resolve()
    with _ROOT_LOCKS_GUARD:
        lock = _ROOT_LOCKS.get(resolved)
        if lock is None:
            lock = threading.Lock()
            _ROOT_LOCKS[resolved] = lock
        return lock


@contextmanager
def _submission_lock(jobs_root: Path):
    """Atomically serialize check-and-submit across threads and separate local app instances."""
    resolved = Path(jobs_root).resolve()
    resolved.mkdir(parents=True, exist_ok=True)
    thread_lock = _get_root_lock(resolved)
    if not thread_lock.acquire(blocking=False):
        raise RuntimeError(
            "Duplicate submission blocked: another submission or resume is already in progress."
        )
    lease_handle = None
    try:
        lease_handle = _lease(resolved / ".submit.lock")
        if lease_handle is None:
            raise RuntimeError(
                "Duplicate submission blocked: another local application instance is submitting a job."
            )
        yield
    finally:
        if lease_handle is not None:
            lease_handle.close()
        thread_lock.release()


class RemoteBackendProtocol(Protocol):
    """Exact subset of `product_classifier.remote.KaggleBackend` (C03_CONTRACT.md)."""

    def status(self) -> dict[str, Any]: ...
    def submit(
        self,
        *,
        approval: str,
        provider_permitted: bool,
        max_rows: int | None = None,
        max_seconds: int = 1800,
    ) -> dict[str, Any]: ...
    def poll(self) -> dict[str, Any]: ...
    def fetch_results(self) -> dict[str, Any]: ...
    def resume(
        self,
        *,
        approval: str,
        provider_permitted: bool,
        max_rows: int | None = None,
        max_seconds: int = 1800,
    ) -> dict[str, Any]: ...


class ClassificationEngineProtocol(Protocol):
    """Exact interface of `product_classifier.engine_v2.ClassificationEngine` (C04_CONTRACT.md)."""

    def start(self, rows: list[dict[str, str]], *, max_rows: int | None = None) -> str: ...
    def status(self, job_id: str) -> dict[str, Any]: ...
    def results(self, job_id: str) -> list[dict[str, Any]]: ...
    def resume(self, job_id: str, *, max_rows: int | None = None) -> str: ...


PrepareSyntheticFn = Callable[[Path, str], dict[str, Any]]
BackendFactoryFn = Callable[[Path], RemoteBackendProtocol]


@dataclass(frozen=True)
class AdminRemoteConfig:
    """One-time administrator authorization config for remote jobs.

    Provisional default: single GPU `(0,)`. Dual GPU `(0, 1)` is an admin option.
    Never stores or exposes API tokens (Kaggle CLI auth is managed externally).
    Never fabricates `provider_permitted`, `written_approval`, or `data_approval`.
    """

    kaggle_owner: str = ""
    written_approval: str = ""
    provider_permitted: bool = False
    data_approval: str = ""
    media_hosts: tuple[str, ...] = ()
    qwen_devices: tuple[int, ...] = (0,)
    poll_interval_seconds: float = 30.0
    max_seconds: int = 1800
    auto_resume: bool = True
    provider: str = "kaggle"
    modal_app: str = ""
    modal_environment: str = ""

    def is_authorized(self) -> bool:
        return bool(
            self.provider == "kaggle"
            and self.kaggle_owner.strip()
            and self.written_approval.strip()
            and self.provider_permitted is True
        )

    def to_production_config(self) -> ProductionConfig | None:
        """Build a verified C05 `ProductionConfig` if all C05 admin fields are valid & authorized."""
        if not self.kaggle_owner.strip():
            return None
        try:
            cfg = ProductionConfig(
                kaggle_owner=self.kaggle_owner.strip(),
                written_approval=self.written_approval.strip(),
                provider_permitted=self.provider_permitted is True,
                data_approval=self.data_approval.strip(),
                media_hosts=self.media_hosts,
                qwen_devices=self.qwen_devices,
                max_seconds=self.max_seconds,
                provider=self.provider,
                modal_app=self.modal_app,
                modal_environment=self.modal_environment,
            )
        except ValueError:
            return None
        return cfg if cfg.is_authorized() else None

    def public_summary(self, *, engine_available: bool = False) -> dict[str, Any]:
        """Return safe non-secret readiness flags for the UI (no tokens or approval strings)."""
        prod_cfg = self.to_production_config()
        modal_cfg = prod_cfg if prod_cfg is not None and prod_cfg.provider == "modal" else None
        return {
            "engine_available": engine_available,
            "production_authorized": prod_cfg is not None,
            "remote_configured": self.is_authorized(),
            "provider": self.provider if self.provider in ("modal", "kaggle") else "",
            "modal_configured": modal_cfg is not None,
            "modal_app": modal_cfg.modal_app if modal_cfg is not None else "",
            "modal_environment": modal_cfg.modal_environment if modal_cfg is not None else "",
            "owner_configured": bool(self.kaggle_owner.strip()),
            "approval_configured": bool(self.written_approval.strip()),
            "data_approval_configured": bool(self.data_approval.strip()),
            "provider_permitted": self.provider_permitted is True,
            "media_hosts_count": len(self.media_hosts),
            "media_hosts": list(prod_cfg.media_hosts) if prod_cfg is not None else [],
            "gpu_mode": "dual" if len(self.qwen_devices) > 1 else "single",
            "auto_resume": self.auto_resume,
            "poll_interval_seconds": self.poll_interval_seconds,
            "max_seconds": self.max_seconds,
            "supported_scope": (
                "C05 general V2 classification"
                if engine_available
                else "C03 synthetic verification (24 frozen rows)"
            ),
        }

    @classmethod
    def load(cls, config_path: Path | None = None) -> "AdminRemoteConfig":
        """Load admin config from JSON file (if present), with optional env overrides."""
        data: dict[str, Any] = {}
        if config_path is not None and Path(config_path).is_file():
            raw = json.loads(Path(config_path).read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                raise ValueError("Administrator configuration must be a JSON object")
            data = raw

        provider = data.get("provider", "kaggle")
        # Modal must have its own approval. Kaggle environment overrides must not authorize it.
        overrides = os.environ if provider == "kaggle" else {}
        owner = overrides.get("PC_ADMIN_KAGGLE_OWNER", data.get("kaggle_owner", ""))
        approval = overrides.get("PC_ADMIN_WRITTEN_APPROVAL", data.get("written_approval", ""))
        data_approval = overrides.get("PC_ADMIN_DATA_APPROVAL", data.get("data_approval", ""))
        if not all(isinstance(value, str) for value in (owner, approval, data_approval)):
            raise ValueError("Administrator identity and approval references must be strings")

        env_perm = overrides.get("PC_ADMIN_PROVIDER_PERMITTED")
        if env_perm is not None:
            permitted = env_perm.strip().lower() in ("1", "true", "yes")
        else:
            permitted = data.get("provider_permitted") is True

        raw_hosts = data.get("media_hosts", ())
        media_hosts = (
            tuple(str(h).strip() for h in raw_hosts if str(h).strip())
            if isinstance(raw_hosts, (list, tuple))
            else ()
        )

        # Provisional default: single GPU (0,); dual GPU (0, 1) opt-in by admin
        raw_devices = data.get("qwen_devices", (0,))
        qwen_devices = (
            tuple(int(d) for d in raw_devices)
            if isinstance(raw_devices, (list, tuple)) and raw_devices
            else (0,)
        )

        poll_sec = float(data.get("poll_interval_seconds", 30.0))
        poll_sec = max(0.01, min(300.0, poll_sec))
        max_sec = int(data.get("max_seconds", 1800))
        max_sec = max(1, min(3600, max_sec))
        auto_resume = bool(data.get("auto_resume", True))

        return cls(
            kaggle_owner=owner.strip(),
            written_approval=approval.strip(),
            provider_permitted=permitted,
            data_approval=data_approval.strip(),
            media_hosts=media_hosts,
            qwen_devices=qwen_devices,
            poll_interval_seconds=poll_sec,
            max_seconds=max_sec,
            auto_resume=auto_resume and provider != "modal",
            provider=provider,
            modal_app=data.get("modal_app", ""),
            modal_environment=data.get("modal_environment", ""),
        )


def _format_c05_status(
    job_id: str,
    snap: dict[str, Any],
    *,
    backend: ProductionBackend,
    devices: list[int],
    elapsed_seconds: float,
) -> dict[str, Any]:
    remote_state = str(snap.get("state", "UNKNOWN"))
    last_known = snap.get("last_known_state")
    abandoned = backend.abandonment() if hasattr(backend, "abandonment") else None

    if remote_state == "PREPARED" and snap.get("modal_connection") is not None and snap.get("attempt") == 0:
        # Managed Modal verifies scope before reserving an attempt. An abandoned
        # local draft is neither an active call nor a resumable checkpoint.
        ui_state = "FAILED"
    elif remote_state in ("PREPARED", "SUBMITTING", "QUEUED"):
        ui_state = "STARTING"
    elif remote_state in ("RUNNING", "OUTPUT_READY"):
        ui_state = "RUNNING"
    elif remote_state == "UNKNOWN":
        ui_state = "UNKNOWN"
    elif remote_state == "PARTIAL":
        ui_state = "INTERRUPTED"
    elif remote_state == "COMPLETED":
        ui_state = "COMPLETED"
    else:
        ui_state = "FAILED"

    result = snap.get("result")
    has_result = isinstance(result, dict)
    progress = snap.get("background_progress") if not has_result else result
    if not isinstance(progress, dict):
        progress = {}
    artifact_elapsed = result.get("elapsed_seconds") if has_result else None
    attempt_elapsed = None
    if type(artifact_elapsed) in (int, float) and math.isfinite(artifact_elapsed) and artifact_elapsed >= 0:
        parent = snap.get("resume_from")
        if parent is None and snap.get("attempt") == 1:
            attempt_elapsed = artifact_elapsed
        elif parent is not None:
            try:
                with zipfile.ZipFile(backend._parent_archive(parent)) as archive:
                    prior_elapsed = json.loads(archive.read("summary.json"))["elapsed_seconds"]
                if (type(prior_elapsed) in (int, float) and math.isfinite(prior_elapsed)
                        and 0 <= prior_elapsed <= artifact_elapsed):
                    attempt_elapsed = artifact_elapsed - prior_elapsed
            except (OSError, ValueError, KeyError, zipfile.BadZipFile):
                pass  # Without a verified parent, only the published cumulative duration is known.
    counts = (
        progress.get("counts")
        if isinstance(progress.get("counts"), dict)
        else {"PER": None, "FIX": None, "failed": None}
    )

    error_msg = None
    if ui_state == "FAILED" and remote_state == "PREPARED":
        error_msg = "No Modal attempt was submitted for this job."
    if remote_state == "UNKNOWN":
        error_msg = (
            f"Remote status is UNKNOWN (last known: {last_known or 'unknown'}). "
            "Do not resubmit; retry monitoring to verify existing attempt."
        )
    elif remote_state in ("FAILED", "CANCELLED"):
        error_msg = f"Remote C05 attempt ended with state {remote_state}."

    return {
        "job_id": job_id,
        "state": ui_state,
        "remote_state": remote_state,
        "last_known_state": last_known,
        "can_resume_verified_parent": bool(snap.get("provider") == "modal" and abandoned is None and
                                            remote_state in ("FAILED", "CANCELLED") and snap.get("resume_from")),
        "abandoned": abandoned is not None,
        "abandoned_at": abandoned.get("abandoned_at") if abandoned else None,
        "provider": snap.get("provider") or "kaggle",
        "modal_connection": _public_binding(snap.get("modal_connection")),
        "attempt": snap.get("attempt", 0),
        "remote_ref": snap.get("remote_ref") or snap.get("modal_call_id"),
        "row_count": snap.get("row_count"),
        "processed": progress.get("processed"),
        "pending": (snap["row_count"] - progress["processed"]
                    if type(snap.get("row_count")) is int and type(progress.get("processed")) is int else None),
        "counts": counts,
        "remote_background": snap.get("modal_background") == 1,
        "recovery_active": progress.get("phase") == "retry" or progress.get("recovery_pending") is True,
        "recovered": progress.get("recovered"),
        "stop_reason": progress.get("stop_reason"),
        "devices": snap.get("qwen_devices") or devices,
        "setup_seconds": result.get("setup_seconds") if has_result else None,
        "timing": job_timing(snap),
        "artifact_elapsed_seconds": artifact_elapsed,
        "attempt_elapsed_seconds": attempt_elapsed,
        "elapsed_seconds": elapsed_seconds,
        "error": error_msg,
        "created_at": snap.get("created_at"),
    }


class C05ProductionEngineAdapter:
    """Disk-backed thin adapter connecting `ProductionBackend` (C05) to `ClassificationEngineProtocol`.

    Reuses C05 persisted job directories directly across application restarts.
    Prevents duplicate remote submissions while any previous attempt is active or UNKNOWN.
    """

    def __init__(
        self,
        jobs_root: Path,
        production_config: ProductionConfig,
        *,
        cli: Callable[..., str] = kaggle_cli,
        profiles=None,
    ) -> None:
        self.jobs_root = Path(jobs_root).resolve()
        self.jobs_root.mkdir(parents=True, exist_ok=True)
        self.production_config = production_config
        self._cli = cli
        self.profiles = profiles
        self._connection = None
        self._connection_error = None
        self._restoring = False
        self._restore_thread = None
        self._restored = threading.Event()
        self._restored.set()
        self._provisional = None  # Saved connection shown as usable while it is verified again (restore only).
        self._restore_failure = None  # Why the automatic reconnect at start did not connect, for the UI.
        self._inspections: dict[str, dict[str, Any]] = {}
        self._browser_auth = None
        self._setup_manager = None
        self._native_credential_opener: Callable[[dict[str, Any]], None] | None = None
        self._backends: dict[str, ProductionBackend] = {}
        self._job_dirs: dict[str, Path] = {}
        self._started_at: dict[str, float] = {}
        self._last_observed_remote_state: dict[str, str] = {}
        self._scan_persisted_jobs()

    def set_native_credential_opener(self, opener: Callable[[dict[str, Any]], None] | None) -> None:
        """Attach an OS-native credential dialog callback from the Windows desktop host."""
        self._native_credential_opener = opener

    def _get_browser_auth(self):
        if self._browser_auth is None:
            from .modal_onboarding import BrowserAuthManager

            self._browser_auth = BrowserAuthManager(self.profiles.directory)
        return self._browser_auth

    def _get_setup_manager(self):
        if self._setup_manager is None:
            from .modal_onboarding import WorkspaceSetupManager

            self._setup_manager = WorkspaceSetupManager()
        return self._setup_manager

    def connection_status(self):
        from .modal_connection import ConnectionError
        from .modal_onboarding import has_credentials_file, profile_approval_summary

        try:
            loaded = self.profiles.profiles()
            profiles = []
            stopped = self._stopped_jobs()
            for profile in loaded.values():
                pub = profile.public()
                pub["has_credentials"] = has_credentials_file(self.profiles.directory, profile.id)
                pub["media_hosts"] = list(profile.config.media_hosts)
                pub["max_seconds"] = int(profile.config.max_seconds)
                pub["kaggle_owner"] = profile.config.kaggle_owner
                pub["approval"] = profile_approval_summary(profile)
                pub["last_inspection"] = self._inspections.get(profile.id)
                pub["paused_jobs"] = self._paused_jobs(profile, stopped)
                profiles.append(pub)
            error = None
        except ConnectionError as exc:
            profiles, error = [], exc.code
        session = self._connection
        error = error or self._connection_error
        approval_expired = bool(session and session[0].expires_at <= datetime.now(timezone.utc))
        observe_only = bool(session and getattr(session[1], "observe_expired", False))
        if approval_expired and not observe_only:
            error = "APPROVAL_EXPIRED"
        state = "INVALID" if session and error else "CONNECTED" if session else "DISCONNECTED"
        setup_busy = self._setup_busy()
        can_start = state == "CONNECTED" and not setup_busy and self._connection_can_submit(session[1])
        provisional = getattr(self, "_provisional", None) if self._restoring and not session else None
        profile_id = session[0].id if session else None
        binding = _public_binding(session[1].binding) if session else None
        if provisional is not None:
            # Verified at the last connect and unchanged since: usable now while it is verified again in the
            # background. A submission waits for that verification and then runs every check as before.
            state, profile_id, error = "CONNECTED", provisional["profile_id"], None
            binding = dict(provisional["binding"])
            can_start = not setup_busy
        return {"state": state, "profiles": profiles,
                "profile_id": profile_id,
                "binding": binding, "error": error,
                "reconcile_only": bool(session and getattr(session[1], "reconcile_only", False)),
                "can_start": can_start, "setup_busy": setup_busy,
                "restoring": bool(self._restoring and not session),
                "verifying": provisional is not None,
                "restore_failure": None if session or self._restoring else getattr(self, "_restore_failure", None),
                "worker_update_available": bool(session and getattr(session[1], "legacy_worker", False)
                                                and not observe_only),
                "observe_only": observe_only, "approval_expired": approval_expired,
                "native_credential_supported": self._native_credential_opener is not None}

    @staticmethod
    def _connection_can_submit(transport):
        from .production import worker_bundle_sha256

        bundle = getattr(transport, "worker_bundle_sha256", None)
        return not getattr(transport, "reconcile_only", False) and (bundle is None or bundle == worker_bundle_sha256())

    def inspect_profile(self, profile_id: str) -> dict[str, Any]:
        """Read-only workspace & infrastructure inspection for a saved profile (zero compute)."""
        from .modal_connection import ConnectionError
        from .modal_onboarding import discover_target, inspect_workspace, save_profile_entry

        self._reject_while_restoring()
        profile = self.profiles.profiles().get(profile_id)
        if profile is None:
            raise ConnectionError("UNKNOWN_PROFILE")
        credentials = self.profiles.credentials(profile)
        if (not self._connection or self._connection[0].id != profile_id) and not self._setup_busy() and not self.find_active_or_unknown_job():
            target = discover_target(profile, credentials)
            if target != profile:
                with _submission_lock(self.jobs_root):
                    if ((self._connection and self._connection[0].id == profile_id) or self._setup_busy() or self.find_active_or_unknown_job()
                            or self.profiles.profiles().get(profile_id) != profile):
                        raise ConnectionError("PROFILE_IN_USE")
                    profile = save_profile_entry(self.profiles.directory, profile_id=profile_id,
                                                 workspace=target.workspace, scope=target.config,
                                                 expires_at=target.expires_at.isoformat(), replace=True)
        result = inspect_workspace(profile, credentials)
        previous = self._inspections.get(profile_id) or {}
        if previous.get("readiness_state") == "WORKER_VERSION_MISMATCH":
            keys = ("app_id", "deployment_version")
            old, new = previous["deployment"], result["deployment"]
            if all(old.get(key) and old[key] == new.get(key) for key in keys):
                result = dict(result, infrastructure_ready=bool(previous.get("worker_update_available")
                                                                and result.get("infrastructure_ready")),
                              worker_compatible=False, readiness_state="WORKER_VERSION_MISMATCH",
                              worker_update_available=bool(previous.get("worker_update_available")))
        self._inspections[profile_id] = result
        return result

    def start_browser_auth(self, request_meta: dict[str, Any]) -> dict[str, Any]:
        from .modal_connection import ConnectionError

        if self.find_active_or_unknown_job() is not None:
            raise ConnectionError("JOB_ACTIVE_OR_UNKNOWN")
        return self._get_browser_auth().start(request_meta)

    def get_browser_auth(self, flow_id: str) -> dict[str, Any]:
        snap = self._get_browser_auth().status(flow_id)
        if snap.get("state") == "COMPLETED" and snap.get("profile_id") and isinstance(snap.get("inspection"), dict):
            self._inspections[snap["profile_id"]] = snap["inspection"]
        return snap

    def cancel_browser_auth(self, flow_id: str) -> dict[str, Any]:
        return self._get_browser_auth().cancel(flow_id)

    def trigger_native_credential_dialog(self, request_meta: dict[str, Any]) -> dict[str, Any]:
        from .modal_connection import ConnectionError

        if self.find_active_or_unknown_job() is not None:
            raise ConnectionError("JOB_ACTIVE_OR_UNKNOWN")
        if self._native_credential_opener is None:
            raise ConnectionError("NATIVE_DIALOG_UNAVAILABLE")
        self._native_credential_opener(dict(request_meta))
        return {"launched": True}

    def update_profile_settings(self, profile_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        from .modal_connection import ConnectionError
        from .modal_onboarding import build_profile_scope, save_profile_entry

        if payload.keys() - {"profile_id", "modal_app", "modal_environment", "max_seconds"}:
            raise ConnectionError("INVALID_PROFILE_CONFIG")

        with _submission_lock(self.jobs_root):
            if self._setup_busy() or self.find_active_or_unknown_job() is not None:
                raise ConnectionError("JOB_ACTIVE_OR_UNKNOWN")
            if self._connection is not None and self._connection[0].id == profile_id:
                raise ConnectionError("PROFILE_IN_USE")
            existing = self.profiles.profiles().get(profile_id)
            if existing is None:
                raise ConnectionError("UNKNOWN_PROFILE")
            cfg = existing.config
            try:
                new_scope = build_profile_scope(
                    modal_app=payload.get("modal_app", cfg.modal_app),
                    modal_environment=payload.get("modal_environment", cfg.modal_environment),
                    max_seconds=payload.get("max_seconds", cfg.max_seconds),
                )
            except ConnectionError:
                raise
            except Exception as exc:
                raise ConnectionError("INVALID_PROFILE_CONFIG") from exc
            if (new_scope.modal_app, new_scope.modal_environment, new_scope.max_seconds) == (
                    cfg.modal_app, cfg.modal_environment, cfg.max_seconds):
                return self.connection_status()
            save_profile_entry(
                self.profiles.directory,
                profile_id=profile_id,
                workspace=existing.workspace,
                scope=new_scope,
                expires_at=existing.expires_at.isoformat(),
                replace=True,
            )
            self._inspections.pop(profile_id, None)
        return self.connection_status()

    def delete_profile(self, profile_id: str, *, confirm_profile_id: str) -> dict[str, Any]:
        from .modal_connection import ConnectionError, close_client
        from .modal_onboarding import delete_profile_local

        if confirm_profile_id != profile_id:
            raise ConnectionError("DELETE_CONFIRMATION_REQUIRED")
        with _submission_lock(self.jobs_root):
            if self._setup_busy() or self.find_active_or_unknown_job() is not None:
                raise ConnectionError("JOB_ACTIVE_OR_UNKNOWN")
            previous = self._connection
            if previous is not None and previous[0].id == profile_id:
                self._connection = None
                self._connection_error = None
                close_client(previous[1].client)
            receipt = delete_profile_local(self.profiles.directory, profile_id)
            self._inspections.pop(profile_id, None)
        return {"deleted": receipt, "connection": self.connection_status()}

    def start_workspace_setup(
        self,
        profile_id: str,
        *,
        action: str,
        confirm_workspace: str,
        acknowledge_cost_and_permissions: bool,
        hosts: tuple[str, ...],
        upload_sha256: str | None,
        expected_app: str,
        expected_environment: str,
        confirm_attempts: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        from .modal_connection import ConnectionError, close_client
        from .modal_onboarding import guided_setup, update_existing_worker

        with _submission_lock(self.jobs_root):
            if self._setup_busy():
                raise ConnectionError("SETUP_BUSY")
            profile = self.profiles.profiles().get(profile_id)
            if profile is None:
                raise ConnectionError("UNKNOWN_PROFILE")
            if (profile.config.modal_app, profile.config.modal_environment) != (expected_app, expected_environment):
                raise ConnectionError("PROFILE_CHANGED")
            self._reconcile_update_jobs(profile, action)
            keep_deployment = False
            paused = self._paused_jobs(profile)
            if paused:
                kept = {tuple(sorted(job["media_hosts"])) for job in paused}
                if action != "setup_ai" or len(kept) != 1 or (hosts and tuple(sorted(set(hosts))) not in kept):
                    first = paused[0]["job_id"]
                    raise ConnectionError("RESUMABLE_JOB_SCOPE_LOCKED", stage="update_guard", detail=(
                        (user_messages.RENEWAL_KEEPS_PAUSED_SCOPE.format(job=first) if action == "setup_ai" else
                         f"Phiên {first} đang tạm dừng: Tiếp tục hoặc Bỏ phiên (giữ nguyên kết quả đã lưu).")
                        if re.fullmatch(r"[0-9a-f]{16}", first) else None))
                # Renewal with paused jobs keeps their scope (same approval reference, same hosts, same deployment)
                # and only extends its end, so their binding still matches and each continues from its checkpoint.
                hosts = kept.pop()
                keep_deployment = True
            credentials = self.profiles.credentials(profile)
            previous = self._connection
            release_connection = False
            if previous and previous[0].id == profile_id:
                if not (getattr(self._connection[1], "reconcile_only", False)
                        or getattr(self._connection[1], "legacy_worker", False)):
                    if action == "update_ai":
                        raise ConnectionError("PROFILE_IN_USE")
                    # Re-confirming the connected profile's approval or media scope: no job is active or paused
                    # (checked above), so the connection is released below as Disconnect would, and the UI reconnects
                    # through the normal verified Connect once the setup finishes.
                    release_connection = True
            inspection = self._inspections.get(profile_id) or {}
            worker_mismatch = inspection.get("readiness_state") == "WORKER_VERSION_MISMATCH"
            if action == "update_ai":
                deployment = inspection.get("deployment") or {}
                if (not worker_mismatch or not deployment.get("app_id") or
                        type(deployment.get("deployment_version")) is not int):
                    raise ConnectionError("UPDATE_NOT_REQUIRED")
                identity = deployment["app_id"], deployment["deployment_version"]
                def runner(saved, pair):
                    def adopt_transport(transport, inspection, switched=None):
                        nonlocal saved
                        saved = switched or saved  # The media policy moved to public HTTPS with the update.
                        digest = self._credential_digest(pair)
                        if (self.profiles.profiles().get(saved.id) != saved or
                                self._credential_digest(self.profiles.credentials(saved)) != digest):
                            raise ConnectionError("PROFILE_CHANGED")
                        self._connection = (saved, transport, digest)
                        self._connection_error = None
                        self._inspections[saved.id] = inspection
                        self._remember_profile(saved.id, transport.worker_sha256)
                        if previous is not None:
                            close_client(previous[1].client)
                    def audit(records):
                        self._write_guard_audit(saved, identity, records)
                    try:
                        return update_existing_worker(saved, pair, expected_deployment=identity,
                                                      on_verified=adopt_transport,
                                                      abandoned=self._abandoned_attempts(),
                                                      confirmed=dict(confirm_attempts or {}),
                                                      on_guard_records=audit, local_session=self._local_session,
                                                      directory=self.profiles.directory)
                    except ConnectionError as exc:
                        if exc.attempts:
                            self._name_blocking_sessions(exc)
                        if previous is not None:
                            try:
                                self._check_connection()
                            except ConnectionError:
                                pass
                        raise
                    except Exception:
                        # Keep the old client unless its deployment, profile or scope is no longer valid.
                        if previous is not None:
                            try:
                                self._check_connection()
                            except ConnectionError:
                                pass  # An invalid prior binding stays unavailable for submission.
                        raise
            elif confirm_attempts:
                raise ConnectionError("INVALID_SETUP_REQUEST")  # Confirming attempts only applies to Update AI.
            elif worker_mismatch:
                raise ConnectionError("WORKER_VERSION_MISMATCH")
            else:
                runner = lambda saved, pair: guided_setup(
                    saved, pair, directory=self.profiles.directory, action=action,
                    hosts=hosts, upload_sha256=upload_sha256, keep_deployment=keep_deployment)
            released = release_connection and self._connection is previous
            if released:
                # Released before the setup thread exists, so the setup never runs while still connected (a thread
                # scheduled at once used to see CONNECTED). A refused start gives the same connection back.
                self._connection = None
                self._connection_error = None
            try:
                started = self._get_setup_manager().start(
                    action=action,
                    profile=profile,
                    credentials=credentials,
                    confirm_workspace=confirm_workspace,
                    acknowledge_cost_and_permissions=acknowledge_cost_and_permissions,
                    guided_runner=runner,
                )
            except BaseException:
                if released and self._connection is None:
                    self._connection = previous
                raise
            if released:
                close_client(previous[1].client)
                started = dict(started, released_connection=True)
            return started

    def _local_session(self, job_id):
        """Public summary of the local session that owns a remote attempt (local files only, no network)."""
        if not re.fullmatch(r"[0-9a-f]{16}", str(job_id)):
            return None
        self._scan_persisted_jobs()
        backend, folder = self._backends.get(job_id), self._job_dirs.get(job_id)
        if backend is None:
            return None
        try:
            job = backend.status()
        except Exception:
            return {"folder": folder.name if folder else None, "state": "UNREADABLE"}
        return {"folder": folder.name if folder else None, "created_at": job.get("created_at"),
                "row_count": job.get("row_count"), "state": job.get("state"), "attempt": job.get("attempt")}

    def _name_blocking_sessions(self, exc):
        """Rewrite a guard refusal so it names the session each blocking attempt belongs to."""
        lines = []
        for item in exc.attempts:
            local = self._local_session(item.get("job_id"))
            item["local_session"] = local
            what = {"running": "đang chạy trên Modal", "conflict": "biên nhận không nhất quán",
                    "unverified": "không xác định được đã dừng", "paused": "còn checkpoint có thể Tiếp tục"
                    }.get(item.get("verdict"), "chưa xác minh")
            where = (f"phiên cục bộ {local.get('folder')}, tạo {str(local.get('created_at') or '?')[:16]}, "
                     f"{local.get('row_count')} dòng, trạng thái cục bộ {local.get('state')}"
                     if local else "không có phiên cục bộ tương ứng trên máy này")
            lines.append(f"Phiên {item['job_id']} lần chạy a{item['attempt']} ({where}): {what}"
                         f"{' – ' + item['reason'] if item.get('reason') else ''}.")
        exc.detail = " ".join(lines[:5]) + (f" (+{len(lines) - 5} lần chạy khác)" if len(lines) > 5 else "")

    def _write_guard_audit(self, profile, identity, records):
        """Append, before anything is deployed, why each attempt was let through. Never deletes or rewrites."""
        path = Path(self.profiles.directory) / "audit" / "update_guard.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        now = datetime.now(timezone.utc).isoformat()
        lines = [json.dumps({"recorded_at": now, "profile_id": profile.id, "workspace": profile.workspace,
                             "app": profile.config.modal_app, "environment": profile.config.modal_environment,
                             "app_id": identity[0], "deployment_version": identity[1],
                             "local_session": self._local_session(record["job_id"]), **record},
                            ensure_ascii=False, sort_keys=True) for record in records]
        with open(path, "a", encoding="utf-8") as handle:
            handle.write("".join(line + "\n" for line in lines))
            handle.flush()
            os.fsync(handle.fileno())
        for record in records:
            logger.warning("Update AI guard: attempt %s passed as %s (%s) evidence=%s", record["key"],
                           record["source"], record.get("reason") or "-", record["evidence_sha256"])

    def _reconcile_update_jobs(self, profile, action):
        from .modal_connection import ConnectionError

        active = self.find_active_or_unknown_job()
        if active is not None and action == "update_ai" and self._connection and self._connection[0] == profile:
            # Poll only existing jobs on this exact binding. Never Resume from the update path.
            seen = set()
            while active is not None and active[0] in self._backends and active[0] not in seen:
                jid = active[0]
                seen.add(jid)
                try:
                    self.require_remote_job(jid)
                    self._check_connection(remote=False)
                    self.status(jid)
                except (RuntimeError, OSError, ValueError):
                    break
                active = self.find_active_or_unknown_job()
        if active is not None:
            raise ConnectionError("JOB_ACTIVE_OR_UNKNOWN", stage="update_guard",
                                  detail=f"Local job {active[0]} remains {active[1]}."
                                  if re.fullmatch(r"[0-9a-f]{16}", active[0]) else None)

    @staticmethod
    def _log_transition(job_id, previous, snap, fetch_seconds):
        state = str(snap.get("state", "UNKNOWN"))
        if state == previous or not re.fullmatch(r"[0-9a-f]{16}", str(job_id)):
            return
        spawned = snap.get("modal_spawn_started_at")
        since = (round(time.time() - spawned, 1) if type(spawned) in (int, float) and math.isfinite(spawned)
                 else None)
        detail = {"attempt": snap.get("attempt"), "since_spawn_s": since}
        if fetch_seconds is not None:
            detail["fetch_s"] = fetch_seconds
        reason = snap.get("unknown_reason")
        if state == "UNKNOWN" and isinstance(reason, str) and re.fullmatch(r"[A-Za-z_]{1,64}", reason):
            detail["reason"] = reason
        progress = snap.get("background_progress")
        if isinstance(progress, dict) and type(progress.get("processed")) is int:
            detail["processed"] = progress["processed"]
        if state in ("COMPLETED", "PARTIAL"):
            timing = job_timing(snap)
            if timing:
                detail["timing"] = timing
        timeline.info("Job %s: %s -> %s %s", job_id, previous or "-", state, json.dumps(detail, sort_keys=True))

    def _stopped_jobs(self):
        """Stopped, resumable, not abandoned jobs (local files only, no network): (binding triple, public summary)."""
        found = []
        for backend in list(self._backends.values()):
            try:
                job = backend.status()
                binding = job.get("modal_connection") or {}
                if (job.get("state") in ("PARTIAL", "FAILED", "CANCELLED") and
                        (job.get("state") == "PARTIAL" or job.get("resume_from")) and backend.abandonment() is None):
                    found.append(((binding.get("workspace"), binding.get("app"), binding.get("environment")),
                                  {"job_id": str(job.get("job_id")), "media_hosts": list(job.get("media_hosts") or ())}))
            except Exception:
                continue
        return found

    def _paused_jobs(self, profile, stopped=None):
        target = (profile.workspace, profile.config.modal_app, profile.config.modal_environment)
        return [job for triple, job in (self._stopped_jobs() if stopped is None else stopped) if triple == target]

    def _abandoned_attempts(self):
        """{job_id: (attempt, input_sha256)} of paused jobs the operator explicitly abandoned. The remote update
        guard still checks each entry against the provider's own receipt before it lets the update proceed."""
        found = {}
        for backend in self._backends.values():
            record = backend.abandonment()
            if record is not None:
                found[record["job_id"]] = (record["attempt"], record["input_sha256"])
        return found

    def _setup_busy(self):
        return self._setup_manager is not None and self._setup_manager.busy()

    def get_workspace_setup(self, setup_id: str) -> dict[str, Any]:
        snap = self._get_setup_manager().status(setup_id)
        if snap.get("state") == "COMPLETED" and isinstance(snap.get("result"), dict):
            insp = snap["result"].get("inspection")
            profile_id = snap.get("profile_id")
            if isinstance(insp, dict) and profile_id:
                self._inspections[profile_id] = insp
        return snap

    def change_connection(self, operation, profile_id=None):
        from .modal_connection import (ConnectionError, close_client, connect, is_profile_approved_for_ai,
                                       lookup_failure_code)
        from .modal_onboarding import discover_target, inspect_workspace, save_profile_entry

        self._reject_while_restoring()
        with _submission_lock(self.jobs_root):
            if self._setup_busy():
                raise ConnectionError("SETUP_BUSY")
            previous = self._connection
            active = self.find_active_or_unknown_job()
            if operation == "check":
                if previous is None:
                    raise ConnectionError("DISCONNECTED")
                self._check_connection()
                return self.connection_status()
            ended = bool(previous and operation == "select" and previous[0].id == profile_id
                         and previous[0].expires_at <= datetime.now(timezone.utc))
            if active is not None:
                # A session whose approval ended may be replaced by the observe-only one for the same profile.
                if (operation == "disconnect" or (previous is not None and not ended)
                        or active[0] == "unreadable-local-job"):
                    raise ConnectionError("JOB_ACTIVE_OR_UNKNOWN")
            if operation == "disconnect":
                self._connection = None
            else:
                profile = self.profiles.profiles().get(profile_id)
                if profile is None:
                    raise ConnectionError("UNKNOWN_PROFILE")
                if active is not None:
                    snap = self._get_backend(active[0]).status()
                    binding = snap.get("modal_connection")
                    if (not isinstance(binding, dict) or binding.get("workspace") != profile.workspace
                            or binding.get("app") != profile.config.modal_app
                            or binding.get("environment") != profile.config.modal_environment):
                        raise ConnectionError("JOB_ACTIVE_OR_UNKNOWN")
                credentials = self.profiles.credentials(profile)
                is_external_approved = (
                    is_profile_approved_for_ai(profile)
                    and not profile.config.written_approval.startswith("audit-")
                    and profile.expires_at > datetime.now(timezone.utc)
                )
                transport = None
                if (active is not None and is_profile_approved_for_ai(profile)
                        and profile.expires_at <= datetime.now(timezone.utc)):
                    # The approval ended while a job it authorized is still unsynced: observe and download it only.
                    # Its binding must equal the job's own (checked below); nothing can be submitted or resumed.
                    transport = connect(profile, credentials, reconcile_only=True, observe_expired=True)
                elif is_external_approved or (
                    is_profile_approved_for_ai(profile) and profile.expires_at > datetime.now(timezone.utc)
                ):
                    try:
                        transport = connect(profile, credentials)
                    except ConnectionError as exc:
                        if exc.code == "WORKER_VERSION_MISMATCH":
                            inspection = inspect_workspace(profile, credentials)
                            self._inspections[profile_id] = dict(
                                inspection, infrastructure_ready=False, worker_compatible=False,
                                readiness_state="WORKER_VERSION_MISMATCH",
                            )
                            if active is None:
                                raise
                            # An attempt already exists on this deployment. Observe and download it with the same
                            # scope/workspace/deployment checks; the transport refuses any new attempt.
                            transport = connect(profile, credentials, reconcile_only=True)
                        elif (is_external_approved or active is not None
                              or exc.code not in ("SCOPE_MISMATCH", "DEPLOYMENT_UNAVAILABLE")):
                            raise
                        else:
                            pass
                if transport is None:
                    if active is not None:
                        transport = connect(profile, credentials)
                    else:
                        try:
                            target = discover_target(profile, credentials)
                        except Exception as exc:
                            # An unreachable Modal API is not a rejected token; say which one it is.
                            raise ConnectionError(lookup_failure_code(exc)) from None
                        if target != profile:
                            profile = save_profile_entry(
                                self.profiles.directory,
                                profile_id=profile_id,
                                workspace=target.workspace,
                                scope=target.config,
                                expires_at=target.expires_at.isoformat(),
                                replace=True,
                            )
                        inspection = inspect_workspace(profile, credentials)
                        self._inspections[profile_id] = inspection
                        if not inspection.get("account_verified"):
                            raise ConnectionError("NETWORK_UNAVAILABLE"
                                                  if inspection.get("readiness_state") == "NETWORK_UNAVAILABLE"
                                                  else "AUTHENTICATION_FAILED")
                        if not inspection.get("workspace_matches"):
                            raise ConnectionError("WORKSPACE_MISMATCH")
                        if not inspection.get("infrastructure_ready"):
                            raise ConnectionError("SETUP_REQUIRED")
                        # Connecting is a verification operation. Only the explicit setup
                        # confirmation may grant, renew or replace a server-side data scope.
                        if is_profile_approved_for_ai(profile) and profile.expires_at <= datetime.now(timezone.utc):
                            raise ConnectionError("APPROVAL_EXPIRED")
                        raise ConnectionError("APPROVAL_REQUIRED")
                if active is not None:
                    if binding != transport.binding:
                        close_client(transport.client)
                        raise ConnectionError("JOB_ACTIVE_OR_UNKNOWN")
                self._connection = (profile, transport, self._credential_digest(credentials))
            self._connection_error = None
            self._restore_failure = None
            if operation != "disconnect":
                transport = self._connection[1]
                verified = None
                if (self._connection_can_submit(transport) and not getattr(transport, "legacy_worker", False)
                        and not getattr(transport, "observe_expired", False)):
                    verified = {"profile_sha256": _profile_digest(profile),
                                "binding": _public_binding(transport.binding),
                                "verified_at": datetime.now(timezone.utc).isoformat()}
                self._remember_profile(profile.id, getattr(transport, "worker_sha256", None), verified)
                if getattr(self._connection[1], "legacy_worker", False) and active is None:
                    self._flag_worker_update(profile, credentials)
            if previous:
                close_client(previous[1].client)
        return self.connection_status()

    def _remember_profile(self, profile_id, worker_sha256=None, verified=None):
        """Remember only the last connected profile id, public fingerprints and when it was last verified."""
        try:
            path = Path(self.profiles.directory) / "last-profile.json"
            temporary = path.with_suffix(".tmp")
            record = {"profile_id": profile_id, "worker_sha256": worker_sha256}
            if verified is not None:
                record["verified"] = verified
            temporary.write_text(json.dumps(record), encoding="utf-8")
            temporary.replace(path)
        except OSError:
            pass

    def _flag_worker_update(self, profile, credentials):
        """Offer the optional worker update after a legacy-but-compatible connection, off the connect path."""
        from .modal_onboarding import inspect_workspace

        def work():
            try:
                inspection = inspect_workspace(profile, credentials)
                session = self._connection
                if session and session[0].id == profile.id and getattr(session[1], "legacy_worker", False):
                    self._inspections[profile.id] = dict(
                        inspection, worker_compatible=False, readiness_state="WORKER_VERSION_MISMATCH",
                        worker_update_available=True)
            except Exception:
                pass

        threading.Thread(target=work, daemon=True).start()

    def restore_connection(self):
        """Reconnect a valid saved profile after restart through the normal verified connection path.

        When the saved profile was verified at its last connect and nothing about it has changed since (same
        workspace, scope, approval and end, credentials present, approval not ended, a worker this Desktop accepts,
        no job to reconcile), it is shown as usable at once while this verification runs; a submission waits for
        it (``await_restore``). A failed verification ends that state and its reason is shown."""
        if self.profiles is None or self._connection is not None or self._setup_busy():
            return None
        started = time.monotonic()
        self._restore_thread = threading.get_ident()
        self._restore_failure = None
        if getattr(self, "_restored", None) is None:
            self._restored = threading.Event()
        self._restored.clear()
        self._restoring = True
        try:
            try:
                self._provisional = self._provisional_connection()
            except Exception:
                self._provisional = None
            if self._provisional is not None:
                logger.info("Saved Modal connection usable while verifying (%.2f s)", time.monotonic() - started)
            result = self._restore_connection()
            if self._connection is not None:
                logger.info("Saved Modal connection verified (%.2f s)", time.monotonic() - started)
            elif result is not None:
                self._restore_failure = str(result)
                logger.info("Saved Modal connection not restored: %s (%.2f s)", self._restore_failure,
                            time.monotonic() - started)
            return result
        finally:
            self._provisional = None
            self._restoring = False
            self._restore_thread = None
            self._restored.set()

    def await_restore(self, timeout=RESTORE_WAIT_SECONDS):
        """Let a submission wait for the automatic reconnect at start, so it runs on a verified connection."""
        thread = getattr(self, "_restore_thread", None)  # Test doubles may skip __init__.
        if thread is not None and thread != threading.get_ident():
            self._restored.wait(timeout)

    def _reject_while_restoring(self):
        from .modal_connection import ConnectionError

        if getattr(self, "_restoring", False) and getattr(self, "_restore_thread", None) != threading.get_ident():
            raise ConnectionError("RECONNECTING")

    def _read_last_profile(self):
        try:
            last = json.loads((Path(self.profiles.directory) / "last-profile.json").read_bytes())
        except (OSError, ValueError):
            return None
        return last if isinstance(last, dict) else None

    def _provisional_connection(self):
        from .modal_connection import is_profile_approved_for_ai
        from .modal_onboarding import has_credentials_file
        from .production import worker_compatibility_candidates

        if self.find_active_or_unknown_job() is not None:
            return None  # A job to reconcile is bound to its own connection: always verified first.
        last = self._read_last_profile() or {}
        verified = last.get("verified")
        profile = self.profiles.profiles().get(last.get("profile_id"))
        if profile is None or not isinstance(verified, dict):
            return None
        binding = verified.get("binding")
        if (not is_profile_approved_for_ai(profile) or profile.expires_at <= datetime.now(timezone.utc)
                or not has_credentials_file(self.profiles.directory, profile.id)
                or verified.get("profile_sha256") != _profile_digest(profile)
                or last.get("worker_sha256") not in worker_compatibility_candidates()
                or not isinstance(binding, dict)
                or (binding.get("workspace"), binding.get("app"), binding.get("environment"))
                != (profile.workspace, profile.config.modal_app, profile.config.modal_environment)):
            return None
        return {"profile_id": profile.id, "binding": binding}

    def _restore_connection(self):
        from .modal_connection import WORKER_HINTS, ConnectionError, is_profile_approved_for_ai
        from .modal_onboarding import has_credentials_file

        try:
            loaded = self.profiles.profiles()
        except ConnectionError:
            return None
        now = datetime.now(timezone.utc)
        approved = {pid: p for pid, p in loaded.items() if is_profile_approved_for_ai(p)
                    and has_credentials_file(self.profiles.directory, pid)}
        valid = {pid: p for pid, p in approved.items() if p.expires_at > now}
        order = []
        active = self.find_active_or_unknown_job()
        if active is not None and active[0] in self._backends:
            try:
                binding = self._backends[active[0]].status().get("modal_connection") or {}
            except Exception:
                binding = {}
            owners = [pid for pid, p in approved.items() if (binding.get("workspace"), binding.get("app"),
                      binding.get("environment")) == (p.workspace, p.config.modal_app, p.config.modal_environment)]
            order += [pid for pid in owners if pid in valid]
            # An ended approval still lets its own unsynced job be observed (change_connection connects observe-only).
            valid.update({pid: approved[pid] for pid in owners if pid not in valid})
            order += owners
        try:
            last = json.loads((Path(self.profiles.directory) / "last-profile.json").read_bytes())
            order.append(last["profile_id"])
            if last["profile_id"] in valid and isinstance(last.get("worker_sha256"), str):
                p = valid[last["profile_id"]]
                WORKER_HINTS[(p.workspace, p.config.modal_app, p.config.modal_environment)] = last["worker_sha256"]
        except (OSError, ValueError, KeyError, TypeError):
            pass
        if len(valid) == 1:
            order += list(valid)
        for pid in order:
            if pid in valid:
                try:
                    self.change_connection("select", pid)
                    return pid
                except (ConnectionError, RuntimeError, PermissionError, OSError, ValueError) as exc:
                    return getattr(exc, "code", None) or "RESTORE_FAILED"
        return None

    @staticmethod
    def _credential_digest(credentials):
        return hashlib.sha256(json.dumps(credentials).encode("utf-8")).digest()

    def _check_connection(self, *, remote=True):
        from .modal_connection import ConnectionError

        profile, transport, credential_digest = self._connection
        try:
            if (self.profiles.profiles().get(profile.id) != profile or
                    self._credential_digest(self.profiles.credentials(profile)) != credential_digest):
                raise ConnectionError("PROFILE_CHANGED")
            if remote:
                transport.check()
                self._connection_error = None
        except ConnectionError as exc:
            self._connection_error = exc.code
            raise

    def require_remote_job(self, job_id):
        if self.profiles is None:
            return self._get_backend(job_id)
        backend = self._get_backend(job_id)
        session = self._connection
        if session is None or backend.status().get("modal_connection") != session[1].binding:
            raise PermissionError("Job belongs to a different or unverified Modal connection")
        return ProductionBackend(backend.root, session[0].config, transport=session[1])

    def _devices(self):
        return list(self.production_config.qwen_devices) if self.production_config is not None else [0]

    def _scan_persisted_jobs(self) -> bool:
        """Discover persisted C05 job directories on disk without making network calls."""
        unreadable = False
        if not self.jobs_root.is_dir():
            return unreadable
        for child in sorted(self.jobs_root.iterdir()):
            job_json = child / "job.json"
            if not child.is_dir() or not job_json.is_file():
                continue
            try:
                raw = json.loads(job_json.read_text(encoding="utf-8"))
                if raw.get("scope") != "classification_v2":
                    continue
                jid = str(raw["job_id"])
            except (OSError, AttributeError, ValueError, KeyError, TypeError):
                if child.name.startswith("c05_"):
                    unreadable = True
                continue
            self._job_dirs[jid] = child
            if jid not in self._backends:
                self._backends[jid] = ProductionBackend(child, self.production_config, cli=self._cli)
        return unreadable

    def _get_backend(self, job_id: str) -> ProductionBackend:
        if job_id not in self._backends:
            self._scan_persisted_jobs()
        if job_id not in self._backends:
            raise KeyError(f"Unknown C05 job_id: {job_id}")
        return self._backends[job_id]

    def get_job_dir(self, job_id: str) -> Path:
        self._get_backend(job_id)
        return self._job_dirs[job_id]

    def load_input_rows(self, job_id: str) -> list[dict[str, str]]:
        return self.load_input_snapshot(job_id)["rows"]

    def load_input_snapshot(self, job_id: str) -> dict[str, Any]:
        backend = self._get_backend(job_id)
        return json.loads(backend._input(backend.status()))

    def load_ui_metadata(self, job_id: str) -> dict[str, Any]:
        meta_path = self.get_job_dir(job_id) / "ui_meta.json"
        if meta_path.is_file():
            try:
                data = json.loads(meta_path.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    return data
            except (OSError, ValueError):
                pass
        return {}

    def save_ui_metadata(self, job_id: str, *, filename: str) -> None:
        meta_path = self.get_job_dir(job_id) / "ui_meta.json"
        payload = {
            "filename": filename,
            "saved_at": datetime.now(timezone.utc).isoformat(),
        }
        meta_path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

    def find_active_or_unknown_job(self) -> tuple[str, str] | None:
        """Return (job_id, remote_state) if any persisted job is active or UNKNOWN."""
        if self._scan_persisted_jobs() and self.profiles is not None:
            return "unreadable-local-job", "UNKNOWN"
        for jid, backend in self._backends.items():
            try:
                snap = backend.status()
            except Exception:
                if self.profiles is not None:
                    return jid, "UNKNOWN"
                continue
            persisted_state = str(snap.get("state", "UNKNOWN"))
            observed_state = self._last_observed_remote_state.get(jid, persisted_state)
            if persisted_state in ACTIVE_OR_UNKNOWN_REMOTE_STATES:
                return jid, persisted_state
            if observed_state == "UNKNOWN":
                return jid, "UNKNOWN"
        return None

    def discover_jobs(self) -> list[dict[str, Any]]:
        """Return local-only status snapshots for all persisted C05 jobs (zero network)."""
        self._scan_persisted_jobs()
        discovered: list[dict[str, Any]] = []
        for jid, backend in self._backends.items():
            try:
                snap = backend.status()
            except Exception:
                continue
            status_dict = _format_c05_status(
                jid,
                snap,
                backend=backend,
                devices=self._devices(),
                elapsed_seconds=0.0,
            )
            meta = self.load_ui_metadata(jid)
            discovered.append(
                {
                    "job_id": jid,
                    "job_dir": self._job_dirs[jid],
                    "filename": meta.get("filename") or self._job_dirs[jid].name,
                    "status": status_dict,
                }
            )
        discovered.sort(key=lambda item: str(item["status"].get("created_at") or ""), reverse=True)
        return discovered

    def local_status(self, job_id: str) -> dict[str, Any]:
        """Read local persisted job status without contacting Kaggle."""
        backend = self._get_backend(job_id)
        snap = backend.status()
        elapsed = (
            round(max(0.0, time.monotonic() - self._started_at[job_id]), 2)
            if job_id in self._started_at
            else 0.0
        )
        return _format_c05_status(
            job_id,
            snap,
            backend=backend,
            devices=self._devices(),
            elapsed_seconds=elapsed,
        )

    def get_verified_artifact_fingerprint(self, job_id: str) -> dict[str, Any] | None:
        """Return identity fingerprint of the current verified artifact for export validation."""
        backend = self._get_backend(job_id)
        snap = backend.status()
        state = str(snap.get("state", ""))
        result = snap.get("result")
        if state not in ("PARTIAL", "COMPLETED") or not isinstance(result, dict):
            return None
        archive_str = result.get("archive")
        archive_sha = ""
        if archive_str:
            archive_path = Path(archive_str)
            if archive_path.is_file():
                archive_sha = hashlib.sha256(archive_path.read_bytes()).hexdigest()
        return {
            "job_id": job_id,
            "attempt": snap.get("attempt", 0),
            "remote_state": state,
            "processed": result.get("processed"),
            "pending": result.get("pending"),
            "archive_sha256": archive_sha,
        }

    def supports_background_jobs(self):
        self.await_restore()
        connection = getattr(self, "_connection", None)
        return bool(connection and getattr(connection[1], "supports_background", False))

    def start(
        self,
        rows: list[dict[str, str]],
        *,
        max_rows: int | None = None,
        filename: str = "",
        selection: dict[str, Any] | None = None,
        auto_resume: bool = True,
    ) -> str:
        self.await_restore()
        with _submission_lock(self.jobs_root):
            if self._setup_busy():
                raise RuntimeError("Modal setup is still running")
            active = self.find_active_or_unknown_job()
            if active is not None:
                active_id, active_state = active
                raise RuntimeError(
                    f"Duplicate submission blocked: existing job {active_id} is still {active_state}. "
                    "Reopen and monitor the existing job before starting a new submission."
                )

            job_dir = self.jobs_root / f"c05_{uuid.uuid4().hex[:12]}"
            allow_fallback = False
            if self.profiles is not None:
                if self._connection is None:
                    raise PermissionError("No authorized Modal connection")
                self._check_connection(remote=False)
                profile, transport, _ = self._connection
                if getattr(transport, "observe_expired", False):
                    raise RemoteError(user_messages.APPROVAL_EXPIRED_OBSERVE_ONLY)
                if not self._connection_can_submit(transport):
                    raise RemoteError("Worker Modal cần cập nhật trước khi gửi phiên mới. Chọn Cập nhật AI.")
                # PO 2026-12-11: a new media host never stops a submission or sends the user to Thiết lập AI. The
                # worker decides per URL (public HTTPS policy, or its host list on an older scope); a refused URL
                # leaves only its own row FAILED, with the reason.
                from .modal_onboarding import AUTO_POLICY_HOST
                from .production_recovery import is_public_https

                if profile.config.media_hosts == (AUTO_POLICY_HOST,):
                    # A scope set up before RC.29 without any source: every row would fail. Not a host question:
                    # the update moves it to the public HTTPS policy. Only a message; no dialog, no redirect.
                    raise RemoteError(user_messages.MEDIA_POLICY_UPDATE_REQUIRED)
                from .production import WORKERS_WITHOUT_PUBLIC_HTTPS

                if (is_public_https(profile.config.media_hosts)
                        and getattr(transport, "worker_sha256", None) in WORKERS_WITHOUT_PUBLIC_HTTPS):
                    raise RemoteError(user_messages.PUBLIC_POLICY_NEEDS_CURRENT_WORKER)
                allow_fallback = (profile.config.written_approval.startswith("audit-")
                                  or is_public_https(profile.config.media_hosts))
                backend = ProductionBackend(job_dir, profile.config, transport=transport)
            else:
                backend = ProductionBackend(job_dir, self.production_config, cli=self._cli)
            prepared = backend.prepare_rows(rows, selection=selection, allow_unapproved_row_fallback=allow_fallback)
            job_id = str(prepared["job_id"])
            self._backends[job_id] = (ProductionBackend(job_dir, None) if self.profiles is not None else backend)
            self._job_dirs[job_id] = job_dir
            if filename:
                self.save_ui_metadata(job_id, filename=filename)

            try:
                if getattr(backend.transport, "supports_background", False):
                    backend.submit(max_rows=max_rows, auto_resume=auto_resume)
                else:
                    backend.submit(max_rows=max_rows)
                self._connection_error = None
            except RuntimeError as exc:
                if self.profiles is not None and hasattr(exc, "code"):
                    self._connection_error = exc.code
                if not (self.profiles is not None and isinstance(exc, RemoteError)
                        and backend.status().get("state") == "SUBMITTING"):
                    raise
                # A claim may already exist. Give the coordinator the ID to poll it.
            self._started_at[job_id] = time.monotonic()
            self._last_observed_remote_state[job_id] = str(backend.status().get("state", "QUEUED"))
            return job_id

    def status(self, job_id: str) -> dict[str, Any]:
        backend = self._get_backend(job_id)
        snap = backend.status()
        if self.profiles is not None and snap.get("state") in ACTIVE_OR_UNKNOWN_REMOTE_STATES:
            backend = self.require_remote_job(job_id)

        if snap.get("state") in ("SUBMITTING", "QUEUED", "RUNNING", "UNKNOWN") or (
                self.profiles is None and snap.get("state") == "PREPARED"):
            snap = backend.poll()
        fetch_seconds = None
        if snap.get("state") == "OUTPUT_READY":
            tick = time.monotonic()
            try:
                snap = backend.fetch_results()
            except RemoteError:
                if snap.get("provider") != "modal":
                    raise
                snap = dict(snap, state="UNKNOWN", last_known_state="OUTPUT_READY", unknown_reason="ARTIFACT_FETCH")
            fetch_seconds = round(time.monotonic() - tick, 2)

        previous = self._last_observed_remote_state.get(job_id)
        self._log_transition(job_id, previous, snap, fetch_seconds)
        self._last_observed_remote_state[job_id] = str(snap.get("state", "UNKNOWN"))
        if job_id not in self._started_at:
            self._started_at[job_id] = time.monotonic()
        elapsed = round(max(0.0, time.monotonic() - self._started_at[job_id]), 2)
        return _format_c05_status(
            job_id,
            snap,
            backend=backend,
            devices=self._devices(),
            elapsed_seconds=elapsed,
        )

    def results(self, job_id: str) -> list[dict[str, Any]]:
        return self._get_backend(job_id).results()

    def pause(self, job_id: str) -> None:
        self.require_remote_job(job_id).pause()

    def abandon(self, job_id: str, *, confirm_job_id: str) -> dict[str, Any]:
        """Local, confirmed and non-destructive. Deliberately does not need a matching connection: an old job must
        stay abandonable after the deployment it was bound to has been replaced."""
        with _submission_lock(self.jobs_root):
            if self._setup_busy():
                raise RuntimeError("Modal setup is still running")
            self._get_backend(job_id).abandon(confirm_job_id)
            self._last_observed_remote_state.pop(job_id, None)
        return self.local_status(job_id)

    def reopen(self, job_id: str, *, confirm_job_id: str) -> dict[str, Any]:
        with _submission_lock(self.jobs_root):
            self._get_backend(job_id).reopen(confirm_job_id)
        return self.local_status(job_id)

    def resume(self, job_id: str, *, max_rows: int | None = None, auto_resume=None) -> str:
        with _submission_lock(self.jobs_root):
            if self._setup_busy():
                raise RuntimeError("Modal setup is still running")
            active = self.find_active_or_unknown_job()
            if active is not None:
                active_id, active_state = active
                raise RuntimeError(
                    f"Duplicate submission blocked: job {active_id} attempt is still {active_state}. "
                    "Monitor the existing attempt until it reaches PARTIAL/FAILED/CANCELLED before resuming."
                )

            if (self.profiles is not None and self._connection is not None
                    and getattr(self._connection[1], "observe_expired", False)):
                raise RemoteError(user_messages.APPROVAL_EXPIRED_OBSERVE_ONLY)
            backend = self.require_remote_job(job_id)
            if self.profiles is not None:
                self._check_connection(remote=False)
            try:
                if backend.status().get("modal_background") == 1:
                    backend.resume(max_rows=max_rows, auto_resume=auto_resume)
                else:
                    backend.resume(max_rows=max_rows)
                self._connection_error = None
            except RuntimeError as exc:
                if self.profiles is not None and hasattr(exc, "code"):
                    self._connection_error = exc.code
                raise
            self._started_at[job_id] = time.monotonic()
            self._last_observed_remote_state[job_id] = str(backend.status().get("state", "QUEUED"))
            return job_id


def build_c05_engine_if_authorized(
    admin_config: AdminRemoteConfig,
    work_dir: Path,
    *,
    cli: Callable[..., str] = kaggle_cli,
) -> C05ProductionEngineAdapter | None:
    """Initialize C05 production engine adapter ONLY when administrator authorization is complete."""
    prod_cfg = admin_config.to_production_config()
    if prod_cfg is None or prod_cfg.provider == "modal":
        return None
    return C05ProductionEngineAdapter(Path(work_dir) / "c05_jobs", prod_cfg, cli=cli)


def build_managed_modal_engine(work_dir, config_dir):
    from .modal_connection import ModalProfiles

    return C05ProductionEngineAdapter(Path(work_dir) / "c05_jobs", None, profiles=ModalProfiles(config_dir))


def default_prepare_synthetic(job_dir: Path, owner: str) -> dict[str, Any]:
    from .remote import prepare_synthetic

    return prepare_synthetic(job_dir, owner)


def default_backend_factory(job_dir: Path) -> RemoteBackendProtocol:
    from .remote import KaggleBackend

    return KaggleBackend(job_dir)


def export_c04_engine_results(
    input_rows: list[dict[str, str]],
    engine_results: list[dict[str, Any]],
    export_dir: Path,
    *,
    allow_partial: bool = False,
    selection: dict[str, Any] | None = None,
) -> ExportSummary:
    """Export C04/C05 public PER/FIX/failed results using `product_classifier.io.export_results`."""
    return export_results(input_rows, engine_results, export_dir, allow_partial=allow_partial, selection=selection)


def export_c03_synthetic_results(
    job_dir: Path,
    snapshot: dict[str, Any],
    export_dir: Path,
) -> ExportSummary | None:
    """Join verified C03 synthetic `rows.json` with local `input.json` and export safely."""
    result = snapshot.get("result")
    if not isinstance(result, dict):
        return None
    archive_str = result.get("archive")
    if not archive_str:
        return None
    archive_path = Path(archive_str)
    input_path = Path(job_dir) / "input.json"
    if not archive_path.is_file() or not input_path.is_file():
        return None

    input_payload = json.loads(input_path.read_text(encoding="utf-8"))
    input_rows = input_payload.get("rows", [])
    if not isinstance(input_rows, list) or not input_rows:
        return None

    with zipfile.ZipFile(archive_path, "r") as zf:
        if "rows.json" not in zf.namelist():
            return None
        remote_rows = json.loads(zf.read("rows.json").decode("utf-8"))

    allow_partial = snapshot.get("state") == "PARTIAL"
    return export_results(input_rows, remote_rows, export_dir, allow_partial=allow_partial)
