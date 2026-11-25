"""Minimal admin configuration and injectable C03/C04/C05 backend adapters for Local UI.

- Strictly follows `docs/engineering/C03_CONTRACT.md`, `C04_CONTRACT.md`, and `C05_CONTRACT.md`.
- Keeps credentials, provider authorization, data approval, media host allowlist,
  and GPU device selection (`qwen_devices`) strictly in administrator configuration.
"""

from __future__ import annotations

import json
import os
import time
import uuid
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Protocol

from .io import ExportSummary, export_results
from .production import ProductionBackend, ProductionConfig
from .remote import kaggle_cli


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

    def is_authorized(self) -> bool:
        return bool(
            self.kaggle_owner.strip()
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
            )
        except ValueError:
            return None
        return cfg if cfg.is_authorized() else None

    def public_summary(self, *, engine_available: bool = False) -> dict[str, Any]:
        """Return safe non-secret readiness flags for the UI (no tokens or approval strings)."""
        prod_cfg = self.to_production_config()
        return {
            "engine_available": engine_available,
            "production_authorized": prod_cfg is not None,
            "remote_configured": self.is_authorized(),
            "owner_configured": bool(self.kaggle_owner.strip()),
            "approval_configured": bool(self.written_approval.strip()),
            "data_approval_configured": bool(self.data_approval.strip()),
            "provider_permitted": self.provider_permitted is True,
            "media_hosts_count": len(self.media_hosts),
            "gpu_mode": "dual" if len(self.qwen_devices) > 1 else "single",
            "auto_resume": self.auto_resume,
            "poll_interval_seconds": self.poll_interval_seconds,
            "supported_scope": "C05 general V2 classification" if engine_available else "C03 synthetic verification (24 frozen rows)",
        }

    @classmethod
    def load(cls, config_path: Path | None = None) -> "AdminRemoteConfig":
        """Load admin config from JSON file (if present), with optional env overrides."""
        data: dict[str, Any] = {}
        if config_path is not None and Path(config_path).is_file():
            raw = json.loads(Path(config_path).read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                data.update(raw)

        owner = os.environ.get("PC_ADMIN_KAGGLE_OWNER", str(data.get("kaggle_owner", "")))
        approval = os.environ.get("PC_ADMIN_WRITTEN_APPROVAL", str(data.get("written_approval", "")))
        data_approval = os.environ.get("PC_ADMIN_DATA_APPROVAL", str(data.get("data_approval", "")))

        env_perm = os.environ.get("PC_ADMIN_PROVIDER_PERMITTED")
        if env_perm is not None:
            permitted = env_perm.strip().lower() in ("1", "true", "yes")
        else:
            permitted = data.get("provider_permitted") is True

        raw_hosts = data.get("media_hosts", ())
        media_hosts = tuple(str(h).strip() for h in raw_hosts if str(h).strip()) if isinstance(raw_hosts, (list, tuple)) else ()

        raw_devices = data.get("qwen_devices", (0,))
        qwen_devices = tuple(int(d) for d in raw_devices) if isinstance(raw_devices, (list, tuple)) and raw_devices else (0,)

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
            auto_resume=auto_resume,
        )


class C05ProductionEngineAdapter:
    """Thin adapter connecting `ProductionBackend` (C05) to `ClassificationEngineProtocol`.

    Preserves C05's actual authorization checks, private Kaggle lifecycle
    (prepare_rows -> submit -> poll -> fetch_results -> resume -> results),
    single/dual GPU admin config (`qwen_devices`), and honest progress reporting
    (processed/counts are None until verified artifact is fetched).
    """

    def __init__(
        self,
        jobs_root: Path,
        production_config: ProductionConfig,
        *,
        cli: Callable[..., str] = kaggle_cli,
    ) -> None:
        self.jobs_root = Path(jobs_root).resolve()
        self.jobs_root.mkdir(parents=True, exist_ok=True)
        self.production_config = production_config
        self._cli = cli
        self._backends: dict[str, ProductionBackend] = {}
        self._started_at: dict[str, float] = {}

    def start(self, rows: list[dict[str, str]], *, max_rows: int | None = None) -> str:
        job_dir = self.jobs_root / f"c05_{uuid.uuid4().hex[:12]}"
        backend = ProductionBackend(job_dir, self.production_config, cli=self._cli)
        prepared = backend.prepare_rows(rows)
        backend.submit(max_rows=max_rows)
        job_id = str(prepared["job_id"])
        self._backends[job_id] = backend
        self._started_at[job_id] = time.monotonic()
        return job_id

    def status(self, job_id: str) -> dict[str, Any]:
        backend = self._backends[job_id]
        snap = backend.status()

        if snap.get("state") in ("PREPARED", "SUBMITTING", "QUEUED", "RUNNING", "UNKNOWN"):
            snap = backend.poll()
        if snap.get("state") == "OUTPUT_READY":
            snap = backend.fetch_results()

        remote_state = str(snap.get("state", "UNKNOWN"))
        if remote_state in ("PREPARED", "SUBMITTING", "QUEUED"):
            ui_state = "STARTING"
        elif remote_state in ("RUNNING", "UNKNOWN", "OUTPUT_READY"):
            ui_state = "RUNNING"
        elif remote_state == "PARTIAL":
            ui_state = "INTERRUPTED"
        elif remote_state == "COMPLETED":
            ui_state = "COMPLETED"
        else:
            ui_state = "FAILED"

        result = snap.get("result")
        has_result = isinstance(result, dict)
        counts = (
            result.get("counts")
            if has_result and isinstance(result.get("counts"), dict)
            else {"PER": None, "FIX": None, "failed": None}
        )
        elapsed = round(max(0.0, time.monotonic() - self._started_at.get(job_id, time.monotonic())), 2)
        error_msg = None
        if remote_state in ("FAILED", "CANCELLED"):
            error_msg = f"Remote C05 attempt ended with state {remote_state}."

        return {
            "job_id": job_id,
            "state": ui_state,
            "remote_state": remote_state,
            "last_known_state": snap.get("last_known_state"),
            "attempt": snap.get("attempt", 0),
            "row_count": snap.get("row_count"),
            "processed": result.get("processed") if has_result else None,
            "pending": result.get("pending") if has_result else None,
            "counts": counts,
            "devices": list(self.production_config.qwen_devices),
            "setup_seconds": None,
            "elapsed_seconds": elapsed,
            "error": error_msg,
        }

    def results(self, job_id: str) -> list[dict[str, Any]]:
        return self._backends[job_id].results()

    def resume(self, job_id: str, *, max_rows: int | None = None) -> str:
        self._backends[job_id].resume(max_rows=max_rows)
        return job_id


def build_c05_engine_if_authorized(
    admin_config: AdminRemoteConfig,
    work_dir: Path,
    *,
    cli: Callable[..., str] = kaggle_cli,
) -> C05ProductionEngineAdapter | None:
    """Initialize C05 production engine adapter ONLY when administrator authorization is complete."""
    prod_cfg = admin_config.to_production_config()
    if prod_cfg is None:
        return None
    return C05ProductionEngineAdapter(Path(work_dir) / "c05_jobs", prod_cfg, cli=cli)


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
) -> ExportSummary:
    """Export C04/C05 public PER/FIX/failed results using `product_classifier.io.export_results`."""
    return export_results(input_rows, engine_results, export_dir, allow_partial=allow_partial)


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
