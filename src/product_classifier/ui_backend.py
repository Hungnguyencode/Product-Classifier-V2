"""Minimal admin configuration and injectable C03/C04 backend adapters for Local UI.

- Strictly follows `docs/engineering/C03_CONTRACT.md` (Kaggle remote synthetic/verification)
  and `docs/engineering/C04_CONTRACT.md` (V2 ClassificationEngine public schema).
- Does NOT invent any unpublished C05 remote backend contract.
"""

from __future__ import annotations

import json
import os
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Protocol

from .io import ExportSummary, export_results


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
    Never fabricates `provider_permitted` or `written_approval`.
    """

    kaggle_owner: str = ""
    written_approval: str = ""
    provider_permitted: bool = False
    poll_interval_seconds: float = 30.0
    max_seconds: int = 1800
    auto_resume: bool = True

    def is_authorized(self) -> bool:
        return bool(
            self.kaggle_owner.strip()
            and self.written_approval.strip()
            and self.provider_permitted is True
        )

    def public_summary(self, *, engine_available: bool = False) -> dict[str, Any]:
        """Return safe non-secret readiness flags for the UI."""
        return {
            "engine_available": engine_available,
            "remote_configured": self.is_authorized(),
            "owner_configured": bool(self.kaggle_owner.strip()),
            "approval_configured": bool(self.written_approval.strip()),
            "provider_permitted": self.provider_permitted is True,
            "auto_resume": self.auto_resume,
            "poll_interval_seconds": self.poll_interval_seconds,
            "supported_scope": "C03 synthetic verification (24 frozen rows)",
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

        env_perm = os.environ.get("PC_ADMIN_PROVIDER_PERMITTED")
        if env_perm is not None:
            permitted = env_perm.strip().lower() in ("1", "true", "yes")
        else:
            permitted = data.get("provider_permitted") is True

        poll_sec = float(data.get("poll_interval_seconds", 30.0))
        poll_sec = max(0.01, min(300.0, poll_sec))
        max_sec = int(data.get("max_seconds", 1800))
        max_sec = max(1, min(3600, max_sec))
        auto_resume = bool(data.get("auto_resume", True))

        return cls(
            kaggle_owner=owner.strip(),
            written_approval=approval.strip(),
            provider_permitted=permitted,
            poll_interval_seconds=poll_sec,
            max_seconds=max_sec,
            auto_resume=auto_resume,
        )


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
    """Export C04 public PER/FIX/failed results using `product_classifier.io.export_results`.

    C04 public result schema (`C04_CONTRACT.md`):
    row_index, status (completed|failed), classification (PER|FIX|None),
    needs_review (bool), confidence, reason (code), source_used, errors (codes).
    """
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
