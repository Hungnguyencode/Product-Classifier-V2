"""Minimal Local Application UI for Product Classifier V2 (A03 / A03 Integration).

Zero-dependency local web server (Python stdlib http.server) reusing:
- `product_classifier.io` for CSV/XLSX validation and safe export.
- `product_classifier.ui_backend` for one-time admin config and injectable C03
  remote backend lifecycle (submit -> poll -> fetch -> resume -> export).

Basic local protections:
- Localhost-only binding (127.0.0.1 / localhost / ::1).
- Request Host & Origin validation on state-changing POST requests.
- Upload size cap (15 MiB raw file / 22 MiB JSON request body).
- Safe job directory containment strictly inside `work_dir`.
- Safe filename and job_id validation.

Launch:
    python -m product_classifier.local_ui
"""

from __future__ import annotations

import argparse
import base64
import json
import mimetypes
import re
import socket
import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from . import user_messages
from .io import (
    ExportSummary,
    source_trace,
    InputValidationError,
    LoadedInput,
    ResultValidationError,
    export_results,
    prepare_export_rows,
    read_products,
)
from .input_selection import inspect_table, select_products, validate_selection
from .modal_connection import ConnectionError as ModalConnectionError
from .remote import RemoteError
from .ui_backend import (
    AdminRemoteConfig,
    BackendFactoryFn,
    C05ProductionEngineAdapter,
    ClassificationEngineProtocol,
    PrepareSyntheticFn,
    build_c05_engine_if_authorized,
    build_managed_modal_engine,
    default_backend_factory,
    default_prepare_synthetic,
    export_c03_synthetic_results,
    export_c04_engine_results,
    humanize_error_vi,
)

LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
MAX_UPLOAD_BYTES = 15 * 1024 * 1024  # 15 MiB raw file limit
MAX_BODY_BYTES = 22 * 1024 * 1024  # ~15 MiB base64 JSON envelope limit
SAFE_JOB_ID_RE = re.compile(r"^[A-Za-z0-9_-]{4,64}$")
ALLOWED_UPLOAD_EXTS = frozenset({".csv", ".xlsx"})
MAX_AUTO_RESUME_ATTEMPTS = 250  # Legacy C03/Kaggle cap.
MODAL_ATTEMPT_LIMIT = 9999  # Modal attempt-key range.
BACKGROUND_RECHECK_DELAYS = (60,) * 15
MODAL_RECOVERY_DELAYS = (1, 2, 4, 8, 15, 30, 30, 30)
# A failed status poll is shown as "Đang kết nối lại…" (amber, last verified state kept) while the backoff above
# retries. Only the 6th consecutive failure (after 1+2+4+8+15 = 30 s of back-off with no verified answer) turns the
# job red/UNKNOWN; so does running out of retries. One verified answer resets the count.
UNKNOWN_ALERT_FAILURES = 6

EXPORT_KEY_TO_FILENAME = {
    "personalized_csv": "Personalized.csv",
    "fixed_csv": "Fixed.csv",
    "failed_csv": "Failed.csv",
    "combined_csv": "Combined.csv",
    "combined_xlsx": "Combined.xlsx",
}


class SecurityError(PermissionError):
    """Raised when a local server security guard rejects a request."""


class PayloadTooLargeError(ValueError):
    """Raised when an upload exceeds MAX_UPLOAD_BYTES or MAX_BODY_BYTES."""


def _is_loopback_netloc(host_header: str) -> bool:
    if not host_header:
        return False
    parsed = urlparse(f"http://{host_header}")
    return (parsed.hostname or "").lower() in LOOPBACK_HOSTS


def _resolve_safe_subdir(root: Path, candidate: str) -> Path:
    """Resolve `candidate` and guarantee it stays strictly inside `root`."""
    resolved_root = Path(root).resolve()
    raw_path = Path(candidate)
    resolved = (resolved_root / raw_path).resolve() if not raw_path.is_absolute() else raw_path.resolve()
    if resolved == resolved_root or not resolved.is_relative_to(resolved_root):
        raise SecurityError("Job directory must be located inside the local application workspace.")
    return resolved


def _build_export_counts(summary: ExportSummary | None) -> dict[str, int]:
    if summary is None:
        return {}
    return {
        "personalized_csv": summary.personalized,
        "fixed_csv": summary.fixed,
        "failed_csv": summary.failed,
        "combined_csv": summary.processed,
        "combined_xlsx": summary.processed,
    }


def _load_index_html() -> str:
    """Assemble the zero-CDN local desktop HTML shell from `ui_assets/`."""
    assets_dir = files(__package__).joinpath("ui_assets")
    template = (assets_dir / "index.html").read_text(encoding="utf-8")
    styles = (assets_dir / "styles.css").read_text(encoding="utf-8")
    script = (assets_dir / "app.js").read_text(encoding="utf-8")
    return template.replace("/*__INLINE_STYLES__*/", styles).replace("/*__INLINE_SCRIPT__*/", script)


def _result_source(row: dict[str, str]) -> dict[str, Any]:
    designs = [url.strip() for url in row["designs"].split("|") if url.strip()]
    thumbnail = row["thumbnail"].strip()
    hosts = set()
    for url in designs + ([thumbnail] if thumbnail else []):
        try:
            parsed = urlparse(url)
            if parsed.scheme in ("http", "https") and parsed.hostname:
                hosts.add(parsed.hostname)
        except ValueError:
            continue
    return {
        "source_row": {field: row[field] for field in ("provider", "title", "product_type", "size")},
        "media": {"design_count": len(designs), "has_thumbnail": bool(thumbnail), "hosts": sorted(hosts)},
    }


@dataclass
class LocalDemoJob:
    job_id: str
    filename: str
    loaded: LoadedInput
    job_dir: Path
    state: str = "VALIDATED"
    is_demo: bool = True
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    started_at: float | None = None
    finished_at: float | None = None
    processed: int = 0
    results: list[dict[str, Any]] = field(default_factory=list)
    export_summary: ExportSummary | None = None
    error_message: str | None = None
    saved_elapsed: float | None = None

    def elapsed_seconds(self) -> float:
        if self.saved_elapsed is not None:
            return self.saved_elapsed
        if self.started_at is None:
            return 0.0
        end = self.finished_at if self.finished_at is not None else time.monotonic()
        return round(max(0.0, end - self.started_at), 2)

    def counts(self) -> dict[str, int]:
        per = sum(1 for r in self.results if r["status"] == "completed" and r["classification"] == "PER")
        fix = sum(1 for r in self.results if r["status"] == "completed" and r["classification"] == "FIX")
        failed = sum(1 for r in self.results if r["status"] == "failed")
        return {"PER": per, "FIX": fix, "failed": failed}

    def to_dict(self) -> dict[str, Any]:
        return {
            "job_id": self.job_id,
            "mode": "demo",
            "provider": "demo",
            "filename": self.filename,
            "format": self.loaded.format,
            "input_sha256": self.loaded.input_sha256,
            "row_count": len(self.loaded.rows),
            "state": self.state,
            "is_demo": True,
            "created_at": self.created_at,
            "mode_notice": "Chế độ thử nghiệm (kết quả giả lập — không phải suy luận AI thật).",
            "elapsed_seconds": self.elapsed_seconds(),
            "processed": self.processed,
            "counts": self.counts(),
            "error_message": self.error_message,
            "preview_rows": self.loaded.rows[:5],
            "selection": self.loaded.selection,
            "export_ready": self.export_summary is not None,
            "is_partial_export": (
                self.export_summary.is_partial if self.export_summary is not None else False
            ),
            "export_counts": _build_export_counts(self.export_summary),
            "export_files": (
                {k: EXPORT_KEY_TO_FILENAME[k] for k in self.export_summary.files}
                if self.export_summary is not None
                else {}
            ),
        }


@dataclass
class RemoteManagedJob:
    """Tracks a real C03 backend job driven through `RemoteBackendProtocol`."""

    job_id: str
    job_dir: Path
    snapshot: dict[str, Any]
    started_at: float | None = None
    finished_at: float | None = None
    export_summary: ExportSummary | None = None
    error_message: str | None = None
    active: bool = False

    def elapsed_seconds(self) -> float:
        if self.started_at is None:
            return 0.0
        end = self.finished_at if self.finished_at is not None else time.monotonic()
        return round(max(0.0, end - self.started_at), 2)

    def to_dict(self) -> dict[str, Any]:
        result = self.snapshot.get("result") or {}
        counts = result.get("counts") if isinstance(result, dict) else None
        processed = result.get("processed") if isinstance(result, dict) else None
        pending = result.get("pending") if isinstance(result, dict) else None

        return {
            "job_id": self.job_id,
            "mode": "c03_remote",
            "is_demo": False,
            "mode_notice": "REAL REMOTE BACKEND (C03 Contract) — Progress shown only from verified backend artifacts.",
            "scope": self.snapshot.get("scope"),
            "state": self.snapshot.get("state"),
            "last_known_state": self.snapshot.get("last_known_state"),
            "attempt": self.snapshot.get("attempt", 0),
            "remote_ref": self.snapshot.get("remote_ref"),
            "row_count": self.snapshot.get("row_count"),
            "processed": processed,
            "pending": pending,
            "counts": counts if isinstance(counts, dict) else {"PER": None, "FIX": None, "failed": None},
            "elapsed_seconds": self.elapsed_seconds(),
            "error_message": self.error_message,
            "export_ready": self.export_summary is not None,
            "export_files": (
                {k: EXPORT_KEY_TO_FILENAME[k] for k in self.export_summary.files}
                if self.export_summary is not None
                else {}
            ),
        }


def _demo_classify_row(idx: int, row: dict[str, str]) -> dict[str, Any]:
    """Deterministic synthetic demo classifier (NOT real AI inference)."""
    title_l = row.get("title", "").lower()
    designs_l = row.get("designs", "").lower()
    thumb_l = row.get("thumbnail", "").lower()

    if any(tok in designs_l or tok in thumb_l for tok in ("404", "403", "timeout", "broken")) or (
        not designs_l.strip() and not thumb_l.strip()
    ):
        return {
            "row_index": idx,
            "status": "failed",
            "classification": None,
            "needs_review": True,
            "confidence": "",
            "reason": "[DEMO SYNTHETIC] Simulated unreachable or missing media.",
            "source_used": "none",
            "errors": ["DEMO_SIMULATED_MEDIA_ERROR"],
        }

    if any(kw in title_l for kw in ("custom", "family", "gia đình", "pet", "name", "kỷ niệm", "portrait")):
        return {
            "row_index": idx,
            "status": "completed",
            "classification": "PER",
            "needs_review": False,
            "confidence": 0.91,
            "reason": "[DEMO SYNTHETIC] Simulated personalized cue (not AI inference).",
            "source_used": "design" if designs_l.strip() else "thumbnail",
            "errors": [],
        }

    return {
        "row_index": idx,
        "status": "completed",
        "classification": "FIX",
        "needs_review": False,
        "confidence": 0.89,
        "reason": "[DEMO SYNTHETIC] Simulated fixed artwork (not AI inference).",
        "source_used": "design" if designs_l.strip() else "thumbnail",
        "errors": [],
    }


@dataclass
class EngineManagedJob:
    """Tracks a real V2 classification job driven through `ClassificationEngineProtocol` (C04)."""

    job_id: str
    engine_job_id: str
    filename: str
    loaded: LoadedInput
    job_dir: Path
    status_snapshot: dict[str, Any]
    started_at: float | None = None
    finished_at: float | None = None
    export_summary: ExportSummary | None = None
    error_message: str | None = None
    active: bool = False
    auto_resume: bool | None = None
    pause_requested: bool = False
    max_rows: int | None = None
    recovering: bool = False
    poll_failures: int = 0  # Consecutive status polls without a verified answer (reset by one verified answer).
    last_verified: dict[str, Any] | None = None  # UI and remote state of the last verified status.

    def observe(self, snapshot: dict[str, Any]) -> None:
        if snapshot.get("state") not in (None, "UNKNOWN"):
            self.last_verified = {"state": snapshot.get("state"), "remote_state": snapshot.get("remote_state")}
        if snapshot.get("processed") is None and self.status_snapshot.get("processed") is not None:
            previous = self.status_snapshot
            snapshot = dict(snapshot, **{key: previous.get(key) for key in (
                "processed", "pending", "counts", "artifact_elapsed_seconds", "attempt_elapsed_seconds", "setup_seconds",
                "timing",
            )}, verified_attempt=previous.get("verified_attempt", previous.get("attempt")))
        self.status_snapshot = snapshot

    def elapsed_seconds(self) -> float:
        snap_elapsed = self.status_snapshot.get("elapsed_seconds")
        if isinstance(snap_elapsed, (int, float)) and not isinstance(snap_elapsed, bool):
            return round(max(0.0, float(snap_elapsed)), 2)
        if self.started_at is None:
            return 0.0
        end = self.finished_at if self.finished_at is not None else time.monotonic()
        return round(max(0.0, end - self.started_at), 2)

    def to_dict(self) -> dict[str, Any]:
        counts = self.status_snapshot.get("counts")
        safe_counts = (
            counts
            if isinstance(counts, dict)
            else {"PER": None, "FIX": None, "failed": None}
        )
        raw_error = self.error_message or self.status_snapshot.get("error")
        observed_state = self.status_snapshot.get("state", "STARTING")
        # A transient poll failure while the backoff still retries: keep the last verified state and progress, no
        # red error. ``observed_state`` keeps the raw value for diagnostics.
        reconnecting = bool(observed_state == "UNKNOWN" and self.recovering and self.last_verified is not None
                            and self.poll_failures < UNKNOWN_ALERT_FAILURES and not self.error_message)
        if reconnecting:
            raw_error = None
        shown = self.last_verified if reconnecting else {"state": observed_state,
                                                          "remote_state": self.status_snapshot.get("remote_state")}
        return {
            "job_id": self.job_id,
            "engine_job_id": self.engine_job_id,
            "mode": "v2_engine",
            "is_demo": False,
            "provider": self.status_snapshot.get("provider"),
            "modal_connection": self.status_snapshot.get("modal_connection"),
            "created_at": self.status_snapshot.get("created_at"),
            "mode_notice": "Phân loại bằng AI thật (C04/C05) — Số liệu chỉ phản ánh checkpoint đã xác minh.",
            "filename": self.filename,
            "row_count": self.status_snapshot.get("row_count", len(self.loaded.rows)),
            **({"selection": self.loaded.selection} if self.loaded.selection is not None else {}),
            "state": shown["state"],
            "remote_state": shown["remote_state"],
            "observed_state": observed_state,
            "reconnecting": reconnecting,
            "poll_failures": self.poll_failures,
            "coordinator_active": self.active,
            "can_resume_verified_parent": self.status_snapshot.get("can_resume_verified_parent", False),
            "abandoned": self.status_snapshot.get("abandoned") is True,
            "abandoned_at": self.status_snapshot.get("abandoned_at"),
            "pause_requested": self.pause_requested,
            "recovering": self.recovering,
            "remote_background": self.status_snapshot.get("remote_background", False),
            "recovery_active": self.status_snapshot.get("recovery_active", False),
            "recovered": self.status_snapshot.get("recovered"),
            "stop_reason": self.status_snapshot.get("stop_reason"),
            "attempt": self.status_snapshot.get("attempt"),
            "remote_ref": self.status_snapshot.get("remote_ref"),
            "processed": self.status_snapshot.get("processed"),
            "pending": self.status_snapshot.get("pending"),
            "counts": safe_counts,
            "devices": self.status_snapshot.get("devices"),
            "setup_seconds": self.status_snapshot.get("setup_seconds"),
            "artifact_elapsed_seconds": self.status_snapshot.get("artifact_elapsed_seconds"),
            "attempt_elapsed_seconds": self.status_snapshot.get("attempt_elapsed_seconds"),
            "timing": self.status_snapshot.get("timing"),  # Gửi → Hoàn tất (was dropped here before RC.28 final).
            "verified_attempt": self.status_snapshot.get("verified_attempt", self.status_snapshot.get("attempt"))
            if self.status_snapshot.get("processed") is not None else None,
            "elapsed_seconds": self.elapsed_seconds(),
            "error_message": raw_error,
            "user_message_vi": humanize_error_vi(raw_error),
            "export_ready": self.export_summary is not None,
            "is_partial_export": (
                self.export_summary.is_partial if self.export_summary is not None else False
            ),
            "export_counts": _build_export_counts(self.export_summary),
            "export_files": (
                {k: EXPORT_KEY_TO_FILENAME[k] for k in self.export_summary.files}
                if self.export_summary is not None
                else {}
            ),
        }


class LocalUIApp:
    """Local application controller managing Demo jobs, C04 engine jobs, and C03 remote jobs."""

    def __init__(
        self,
        work_dir: Path,
        *,
        admin_config: AdminRemoteConfig | None = None,
        classification_engine: ClassificationEngineProtocol | None = None,
        prepare_synthetic_fn: PrepareSyntheticFn = default_prepare_synthetic,
        backend_factory: BackendFactoryFn = default_backend_factory,
        demo_step_delay: float = 0.04,
        engine_poll_interval: float = 0.5,
    ) -> None:
        self.work_dir = Path(work_dir).resolve()
        self.work_dir.mkdir(parents=True, exist_ok=True)
        self.remote_root = (self.work_dir / "c03_jobs").resolve()
        self.remote_root.mkdir(parents=True, exist_ok=True)

        self.admin_config = admin_config if admin_config is not None else AdminRemoteConfig()
        self._classification_engine = classification_engine
        self._prepare_synthetic_fn = prepare_synthetic_fn
        self._backend_factory = backend_factory
        self.demo_step_delay = demo_step_delay
        self.engine_poll_interval = max(0.005, float(engine_poll_interval))

        self._lock = threading.RLock()
        self._demo_jobs: dict[str, LocalDemoJob] = {}
        self._engine_jobs: dict[str, EngineManagedJob] = {}
        self._remote_jobs: dict[str, RemoteManagedJob] = {}
        self._recover_demo_jobs()
        self.recover_persisted_jobs()

    # --- Demo Mode workflow (explicitly separated from real backend) ---

    def validate_upload(self, filename: str, raw_bytes: bytes, *, selection=None) -> LocalDemoJob:
        if len(raw_bytes) > MAX_UPLOAD_BYTES:
            raise PayloadTooLargeError(
                f"Uploaded file exceeds maximum allowed size of {MAX_UPLOAD_BYTES // (1024 * 1024)} MiB."
            )
        safe_name = Path(filename).name
        if not safe_name or safe_name != filename.replace("\\", "/").split("/")[-1]:
            raise InputValidationError("Invalid filename.")
        suffix = Path(safe_name).suffix.lower()
        if suffix not in ALLOWED_UPLOAD_EXTS:
            raise InputValidationError(f"Unsupported file extension {suffix!r}; expected .csv or .xlsx.")

        job_id = uuid.uuid4().hex[:12]
        job_dir = self.work_dir / f"demo_{job_id}"
        job_dir.mkdir(parents=True, exist_ok=True)
        # Store under safe fixed filename to prevent OS special-name issues
        input_path = job_dir / f"input{suffix}"
        input_path.write_bytes(raw_bytes)

        try:
            loaded = read_products(input_path) if selection is None else select_products(input_path, selection)
        except Exception:
            input_path.unlink()
            job_dir.rmdir()
            raise
        job = LocalDemoJob(job_id=job_id, filename=safe_name, loaded=loaded, job_dir=job_dir)
        with self._lock:
            self._demo_jobs[job_id] = job
        return job

    def get_demo_job(self, job_id: str) -> LocalDemoJob:
        if not SAFE_JOB_ID_RE.fullmatch(job_id):
            raise KeyError("Invalid job_id format.")
        with self._lock:
            if job_id not in self._demo_jobs:
                raise KeyError(f"Unknown demo job_id: {job_id}")
            return self._demo_jobs[job_id]

    def list_demo_jobs(self) -> list[dict[str, Any]]:
        """List started and recovered Demo jobs, excluding unstarted upload drafts."""
        with self._lock:
            jobs = [j for j in self._demo_jobs.values() if j.state != "VALIDATED"]
        jobs.sort(key=lambda j: j.created_at, reverse=True)
        return [j.to_dict() for j in jobs]

    def _recover_demo_jobs(self) -> None:
        for path in self.work_dir.glob("demo_*/demo-result.json"):
            try:
                snapshot = json.loads(path.read_bytes())
                if not isinstance(snapshot, dict):
                    continue
                job_id = path.parent.name.removeprefix("demo_")
                if not SAFE_JOB_ID_RE.fullmatch(job_id):
                    continue
                filename = snapshot["filename"]
                if not isinstance(filename, str) or not filename or Path(filename).name != filename:
                    continue
                created_at = snapshot["created_at"]
                elapsed = snapshot["elapsed_seconds"]
                if (not isinstance(created_at, str) or isinstance(elapsed, bool)
                        or not isinstance(elapsed, (int, float)) or elapsed < 0):
                    continue
                suffix = Path(filename).suffix.lower()
                if suffix not in ALLOWED_UPLOAD_EXTS:
                    continue
                source = path.parent / ("input" + suffix)
                scope = snapshot["selection"]
                if scope is None:
                    loaded = read_products(source)
                else:
                    loaded = select_products(source, {k: scope[k] for k in ("sheet", "mapping", "start_row", "end_row")})
                    validate_selection(scope, len(loaded.rows))
                    if loaded.selection != scope:
                        continue
                results = snapshot["results"]
                if (not isinstance(results, list) or loaded.input_sha256 != snapshot["input_sha256"]
                        or len(results) != len(loaded.rows)):
                    continue
                prepare_export_rows(loaded.rows, results)
                exports = {k: path.parent / "exports" / name for k, name in EXPORT_KEY_TO_FILENAME.items()}
                if any(not export.is_file() or export.stat().st_size == 0 for export in exports.values()):
                    continue
                job = LocalDemoJob(job_id, filename, loaded, path.parent, state="COMPLETED",
                                   created_at=created_at, processed=len(results), results=results,
                                   saved_elapsed=float(elapsed))
                counts = job.counts()
                job.export_summary = ExportSummary(exports, len(results), len(results), 0,
                                                   counts["PER"], counts["FIX"], counts["failed"], False)
                self._demo_jobs[job_id] = job
            except (OSError, TypeError, ValueError, KeyError, ResultValidationError):
                continue

    def get_demo_results(self, job_id: str) -> dict[str, Any]:
        job = self.get_demo_job(job_id)
        if job.state != "COMPLETED":
            raise ResultValidationError("Demo results are not available until the job completes.")
        selection = job.loaded.selection
        enriched: list[dict[str, Any]] = []
        for row in job.results:
            idx = row["row_index"]
            item = dict(row, **source_trace(selection, idx))
            if 0 <= idx < len(job.loaded.rows):
                item.update(_result_source(job.loaded.rows[idx]))
            enriched.append(item)
        return {"selection": selection, "results": enriched}

    def start_demo_job(self, job_id: str) -> LocalDemoJob:
        job = self.get_demo_job(job_id)
        with self._lock:
            if job.state in ("RUNNING", "COMPLETED"):
                return job
            job.state = "RUNNING"
            job.started_at = time.monotonic()
            job.finished_at = None
            job.processed = 0
            job.results = []
            job.export_summary = None
            job.error_message = None

        threading.Thread(target=self._run_demo_worker, args=(job,), daemon=True).start()
        return job

    def _run_demo_worker(self, job: LocalDemoJob) -> None:
        try:
            for idx, row in enumerate(job.loaded.rows):
                if self.demo_step_delay > 0:
                    time.sleep(self.demo_step_delay)
                res = _demo_classify_row(idx, row)
                with self._lock:
                    job.results.append(res)
                    job.processed = len(job.results)

            summary = export_results(job.loaded.rows, job.results, job.job_dir / "exports",
                                     selection=job.loaded.selection)
            duration = job.elapsed_seconds()
            destination = job.job_dir / "demo-result.json"
            temp = destination.with_suffix(".tmp")
            temp.write_text(json.dumps({"filename": job.filename, "created_at": job.created_at,
                                        "selection": job.loaded.selection, "input_sha256": job.loaded.input_sha256,
                                        "results": job.results, "elapsed_seconds": duration},
                                       ensure_ascii=False), encoding="utf-8")
            temp.replace(destination)
            with self._lock:
                job.export_summary = summary
                job.state = "COMPLETED"
                job.finished_at = time.monotonic()
                job.saved_elapsed = duration
        except Exception as exc:
            with self._lock:
                job.state = "FAILED"
                job.error_message = str(exc)
                job.finished_at = time.monotonic()

    # --- Real V2 Classification Engine workflow (injectable C04 / C05 adapter + disk recovery) ---

    def _current_export_fingerprint(self, job_id: str, snap: dict[str, Any]) -> dict[str, Any]:
        engine = self._classification_engine
        if engine is not None and hasattr(engine, "get_verified_artifact_fingerprint"):
            fp = engine.get_verified_artifact_fingerprint(job_id)  # type: ignore[attr-defined]
            if fp is not None:
                return fp
        return {
            "job_id": job_id,
            "attempt": snap.get("attempt", 0),
            "remote_state": snap.get("remote_state") or snap.get("state"),
            "processed": snap.get("processed"),
            "pending": snap.get("pending"),
            "archive_sha256": "",
        }

    def _write_export_manifest(self, export_dir: Path, fingerprint: dict[str, Any]) -> None:
        manifest_path = export_dir / ".export_manifest.json"
        tmp = export_dir / ".export_manifest.json.tmp"
        tmp.write_text(json.dumps(fingerprint, ensure_ascii=False, sort_keys=True), encoding="utf-8")
        tmp.replace(manifest_path)

    def _export_manifest_matches(self, export_dir: Path, expected_fp: dict[str, Any]) -> bool:
        manifest_path = export_dir / ".export_manifest.json"
        if not manifest_path.is_file():
            return False
        try:
            stored = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return False
        return stored == expected_fp

    def _hydrate_recovered_export(
        self,
        job_id: str,
        job_dir: Path,
        rows: list[dict[str, str]],
        snap: dict[str, Any],
        selection=None,
    ) -> ExportSummary | None:
        state = snap.get("state")
        if state not in ("COMPLETED", "INTERRUPTED"):
            return None
        export_dir = job_dir / "exports"
        expected_files = {k: export_dir / name for k, name in EXPORT_KEY_TO_FILENAME.items()}
        expected_fp = self._current_export_fingerprint(job_id, snap)
        processed = snap.get("processed")
        pending = snap.get("pending")
        counts = snap.get("counts") or {}

        # Reuse existing export files ONLY if manifest matches current verified artifact identity
        if (
            all(p.is_file() for p in expected_files.values())
            and self._export_manifest_matches(export_dir, expected_fp)
            and isinstance(processed, int)
            and isinstance(pending, int)
        ):
            return ExportSummary(
                files=expected_files,
                total_input=len(rows),
                processed=processed,
                pending=pending,
                personalized=int(counts.get("PER") or 0),
                fixed=int(counts.get("FIX") or 0),
                failed=int(counts.get("failed") or 0),
                is_partial=(state == "INTERRUPTED"),
            )

        # Otherwise regenerate exports from current verified results (never serve stale partial files)
        if self._classification_engine is None:
            return None
        try:
            res_rows = self._classification_engine.results(job_id)
            if not res_rows:
                return None
            summary = export_c04_engine_results(
                rows,
                res_rows,
                export_dir,
                allow_partial=(state == "INTERRUPTED"),
                selection=selection,
            )
            self._write_export_manifest(export_dir, expected_fp)
            return summary
        except Exception:
            return None

    def recover_persisted_jobs(self) -> list[dict[str, Any]]:
        """Discover and re-hydrate persisted C05 jobs from disk (zero network)."""
        engine = self._classification_engine
        if engine is None or not hasattr(engine, "discover_jobs"):
            return []
        recovered_list: list[dict[str, Any]] = []
        for entry in engine.discover_jobs():
            jid = str(entry["job_id"])
            with self._lock:
                existing = self._engine_jobs.get(jid)
            if existing is not None:
                recovered_list.append(existing.to_dict())
                continue

            job_dir = Path(entry["job_dir"])
            snap = dict(entry["status"])
            filename = str(entry.get("filename") or job_dir.name)
            try:
                payload = (engine.load_input_snapshot(jid) if hasattr(engine, "load_input_snapshot")
                           else {"rows": engine.load_input_rows(jid)})
            except Exception:
                payload = {"rows": []}
            rows = payload["rows"]

            loaded = LoadedInput(
                source_path=job_dir / "input.json",
                input_sha256="",
                format="c05_persisted",
                rows=rows,
                selection=payload.get("selection"),
            )
            exp = self._hydrate_recovered_export(jid, job_dir, rows, snap, loaded.selection) if rows else None
            managed = EngineManagedJob(
                job_id=jid,
                engine_job_id=jid,
                filename=filename,
                loaded=loaded,
                job_dir=job_dir,
                status_snapshot=snap,
                export_summary=exp,
                active=False,
            )
            if self._is_managed_modal():
                try:
                    policy = json.loads((job_dir / "ui-resume.json").read_bytes())
                    managed.auto_resume = policy["auto_resume"] is True
                    managed.pause_requested = policy["paused"] is not False
                    managed.max_rows = policy.get("max_rows")
                except FileNotFoundError:
                    pass  # Old jobs reconcile the last attempt on reconnect, without submitting.
                except (OSError, ValueError, KeyError, TypeError):
                    managed.pause_requested = True
            with self._lock:
                self._engine_jobs.setdefault(jid, managed)
            recovered_list.append(managed.to_dict())
        return recovered_list

    def list_engine_jobs(self) -> list[dict[str, Any]]:
        self.recover_persisted_jobs()
        with self._lock:
            jobs = list(self._engine_jobs.values())
        jobs.sort(key=lambda j: str(j.status_snapshot.get("created_at") or ""), reverse=True)
        return [j.to_dict() for j in jobs]

    def start_engine_job(
        self,
        upload_job_id: str,
        *,
        max_rows: int | None = None,
        auto_resume: bool | None = None,
    ) -> EngineManagedJob:
        """Run real classification on a validated CSV/XLSX upload via injected C04/C05 engine."""
        if self._classification_engine is None:
            raise RuntimeError(
                "Production classification backend (C05) is not connected yet. "
                "Use Demo Mode or configure an approved C04/C05 classification backend."
            )
        upload = self.get_demo_job(upload_job_id)
        should_auto_resume = self._resolve_auto_resume(auto_resume)

        # Pass filename if adapter supports persisting UI metadata alongside C05 job_dir
        if isinstance(self._classification_engine, C05ProductionEngineAdapter):
            options = ({"auto_resume": should_auto_resume}
                       if self._classification_engine.supports_background_jobs() else {})
            engine_job_id = self._classification_engine.start(
                upload.loaded.rows, max_rows=max_rows, filename=upload.filename, selection=upload.loaded.selection,
                **options,
            )
        elif upload.loaded.selection is not None:
            raise ValueError("The configured backend does not support selected input.")
        else:
            try:
                engine_job_id = self._classification_engine.start(
                    upload.loaded.rows, max_rows=max_rows, filename=upload.filename
                )  # type: ignore[call-arg]
            except TypeError:
                engine_job_id = self._classification_engine.start(upload.loaded.rows, max_rows=max_rows)

        if hasattr(self._classification_engine, "local_status"):
            initial_snap = self._classification_engine.local_status(engine_job_id)  # type: ignore[attr-defined]
        else:
            initial_snap = self._classification_engine.status(engine_job_id)

        if hasattr(self._classification_engine, "get_job_dir"):
            managed_id = engine_job_id
            managed_dir = Path(self._classification_engine.get_job_dir(engine_job_id))  # type: ignore[attr-defined]
        else:
            managed_id = uuid.uuid4().hex[:12]
            managed_dir = self.work_dir / f"engine_{managed_id}"
            managed_dir.mkdir(parents=True, exist_ok=True)

        managed = EngineManagedJob(
            job_id=managed_id,
            engine_job_id=engine_job_id,
            filename=upload.filename,
            loaded=upload.loaded,
            job_dir=managed_dir,
            status_snapshot=initial_snap,
            started_at=time.monotonic(),
            active=True,
        )
        with self._lock:
            self._engine_jobs[managed_id] = managed

        self._set_engine_policy(managed, should_auto_resume, max_rows)
        threading.Thread(
            target=self._run_engine_lifecycle,
            args=(managed, max_rows, should_auto_resume),
            daemon=True,
        ).start()
        return managed

    def get_engine_job(self, job_id: str) -> EngineManagedJob:
        if not SAFE_JOB_ID_RE.fullmatch(job_id):
            raise KeyError("Invalid engine job_id format.")
        with self._lock:
            if job_id in self._engine_jobs:
                return self._engine_jobs[job_id]
        self.recover_persisted_jobs()
        with self._lock:
            if job_id not in self._engine_jobs:
                raise KeyError(f"Unknown engine job_id: {job_id}")
            return self._engine_jobs[job_id]

    def monitor_engine_job(
        self,
        job_id: str,
        *,
        auto_resume: bool | None = None,
    ) -> EngineManagedJob:
        """Continue monitoring an existing/recovered job without submitting a duplicate attempt."""
        if self._classification_engine is None:
            raise RuntimeError("Classification backend is not connected.")
        managed = self.get_engine_job(job_id)
        with self._lock:
            if managed.active:
                return managed
            cur_state = managed.status_snapshot.get("state")
            if cur_state in ("COMPLETED", "FAILED"):
                return managed
            if isinstance(self._classification_engine, C05ProductionEngineAdapter):
                self._classification_engine.require_remote_job(job_id)
            managed.active = True
            managed.finished_at = None
            managed.error_message = None

        should_auto_resume = (managed.auto_resume is True if self._is_managed_modal()
                              else self._resolve_auto_resume(auto_resume))
        threading.Thread(
            target=self._run_engine_lifecycle,
            args=(managed, managed.max_rows, should_auto_resume),
            daemon=True,
        ).start()
        return managed

    def resume_engine_job(
        self,
        job_id: str,
        *,
        max_rows: int | None = None,
        auto_resume: bool | None = None,
    ) -> EngineManagedJob:
        if self._classification_engine is None:
            raise RuntimeError("Classification backend is not connected.")
        managed = self.get_engine_job(job_id)
        with self._lock:
            if managed.active:
                raise RuntimeError(
                    f"Duplicate submission blocked: job {job_id} is currently active. Monitor it instead."
                )
            cur_state = managed.status_snapshot.get("state")
            if managed.status_snapshot.get("abandoned"):
                raise ResultValidationError(user_messages.JOB_ABANDONED)
            if cur_state in ("STARTING", "RUNNING", "UNKNOWN"):
                raise RuntimeError(
                    f"Duplicate submission blocked: job {job_id} is {cur_state}. Monitor existing attempt first."
                )
            if cur_state != "INTERRUPTED" and not managed.status_snapshot.get("can_resume_verified_parent"):
                raise ResultValidationError(
                    f"Only INTERRUPTED/PARTIAL jobs can be resumed (current state: {cur_state})."
                )
            if isinstance(self._classification_engine, C05ProductionEngineAdapter):
                self._classification_engine.require_remote_job(job_id)
            previous = managed.status_snapshot
            if max_rows is None:
                max_rows = managed.max_rows
            should_auto_resume = self._resolve_auto_resume(managed.auto_resume if auto_resume is None else auto_resume)
            self._set_engine_policy(managed, should_auto_resume, max_rows)
            managed.observe(dict(previous, state="STARTING", remote_state="SUBMITTING", processed=None))
            managed.active = True
            managed.finished_at = None
            managed.error_message = None

        try:
            if previous.get("remote_background"):
                self._classification_engine.resume(managed.engine_job_id, max_rows=max_rows,
                                                   auto_resume=should_auto_resume)
            else:
                self._classification_engine.resume(managed.engine_job_id, max_rows=max_rows)
        except Exception:
            snap = None
            if hasattr(self._classification_engine, "local_status"):
                try:
                    snap = self._classification_engine.local_status(managed.engine_job_id)
                except Exception:
                    pass
            with self._lock:
                if (snap is not None and snap.get("state") == previous.get("state")
                        and snap.get("attempt") == previous.get("attempt")):
                    managed.status_snapshot = previous
                else:
                    managed.observe(dict(snap or previous, state="UNKNOWN", remote_state="UNKNOWN", processed=None))
                managed.active = False
            if self._is_managed_modal() and snap is not None and snap.get("state") in ("STARTING", "RUNNING", "UNKNOWN"):
                return self.monitor_engine_job(job_id)
            raise

        threading.Thread(
            target=self._run_engine_lifecycle,
            args=(managed, max_rows, should_auto_resume),
            daemon=True,
        ).start()
        return managed

    def _is_managed_modal(self) -> bool:
        return (isinstance(self._classification_engine, C05ProductionEngineAdapter)
                and self._classification_engine.profiles is not None)

    def _set_engine_policy(self, job, auto_resume, max_rows, *, paused=False):
        if self._is_managed_modal():
            path = job.job_dir / "ui-resume.json"
            temporary = path.with_suffix(".tmp")
            with self._lock:
                temporary.write_text(json.dumps({"auto_resume": auto_resume, "max_rows": max_rows,
                                                 "paused": paused}), encoding="utf-8")
                temporary.replace(path)
                job.auto_resume = auto_resume
                job.max_rows = max_rows
                job.pause_requested = paused

    def pause_engine_job(self, job_id):
        if not self._is_managed_modal():
            raise ValueError("Safe pause is supported for managed Modal jobs only.")
        job = self.get_engine_job(job_id)
        if job.status_snapshot.get("remote_background"):
            try:
                self._classification_engine.pause(job.engine_job_id)
            except RemoteError as exc:
                if "no longer active" not in str(exc):
                    raise
        self._set_engine_policy(job, job.auto_resume is not False, job.max_rows, paused=True)
        return job

    def abandon_engine_job(self, job_id, *, confirm_job_id, reopen=False):
        """Explicit, confirmed, local and non-destructive: keeps every result and export of the job (see
        ``ProductionBackend.abandon``). Only a job that no lifecycle thread is driving can be changed."""
        engine = self._classification_engine
        if not isinstance(engine, C05ProductionEngineAdapter):
            raise ValueError("Abandoning a job is supported for production Modal jobs only.")
        managed = self.get_engine_job(job_id)
        with self._lock:
            if managed.active:
                raise RuntimeError(f"Duplicate submission blocked: job {job_id} is currently active. "
                                   "Monitor it until it stops first.")
        snap = (engine.reopen if reopen else engine.abandon)(job_id, confirm_job_id=confirm_job_id)
        with self._lock:
            managed.observe(snap)
            managed.error_message = None
        # An abandoned job is never picked up by the restart coordinator; a reopened one waits for an explicit action.
        self._set_engine_policy(managed, managed.auto_resume is not False, managed.max_rows, paused=True)
        return managed

    def restore_modal_session(self):
        """After a restart, reconnect the saved valid profile and resume reconciling existing attempts."""
        if not self._is_managed_modal():
            return
        try:
            self._classification_engine.restore_connection()
            self.recover_modal_coordination()
        except Exception:
            pass  # The user can still connect manually; nothing is submitted or changed here.

    def recover_modal_coordination(self, *, active_only=False):
        if not self._is_managed_modal():
            return
        for item in self.list_engine_jobs():
            job = self.get_engine_job(item["job_id"])
            if job.status_snapshot.get("abandoned"):
                continue
            if (item["state"] in ("STARTING", "RUNNING", "UNKNOWN")
                    or not active_only and item["state"] == "INTERRUPTED" and job.auto_resume and not job.pause_requested):
                try:
                    self.monitor_engine_job(job.job_id)
                except (PermissionError, RuntimeError):
                    continue  # Different binding, disconnected, or already monitored.

    def _resolve_auto_resume(self, auto_resume: bool | None) -> bool:
        if self._is_managed_modal():
            return True if auto_resume is None else bool(auto_resume)
        should_auto_resume = self.admin_config.auto_resume if auto_resume is None else bool(auto_resume)
        return should_auto_resume and self.admin_config.provider != "modal"

    def _run_engine_lifecycle(
        self,
        managed: EngineManagedJob,
        max_rows: int | None,
        auto_resume: bool,
    ) -> None:
        assert self._classification_engine is not None
        engine = self._classification_engine
        resumes_done = 0
        prev_partial_processed: int | None = None
        modal = self._is_managed_modal()
        failures = 0
        resume_failures = 0
        try:
            while True:
                try:
                    snap = engine.status(managed.engine_job_id)
                except (OSError, TimeoutError):
                    if not modal:
                        raise
                    snap = dict(managed.status_snapshot, state="UNKNOWN", remote_state="UNKNOWN", processed=None)
                state = snap.get("state")

                if state == "UNKNOWN":
                    delays = MODAL_RECOVERY_DELAYS
                    if managed.status_snapshot.get("remote_background"):
                        delays += BACKGROUND_RECHECK_DELAYS
                    with self._lock:
                        managed.observe(snap)
                        managed.poll_failures = failures + 1
                        managed.recovering = modal and failures < len(delays)
                    if not managed.recovering:
                        break
                    time.sleep(delays[failures])
                    failures += 1
                    continue

                failures = 0
                with self._lock:
                    managed.recovering = False
                    managed.poll_failures = 0

                if state in ("STARTING", "RUNNING"):
                    with self._lock:
                        managed.observe(snap)
                    time.sleep(self.engine_poll_interval)
                    continue

                if state == "INTERRUPTED":
                    cur_proc = snap.get("processed")
                    remote_background = snap.get("remote_background")
                    made_progress = (not modal or type(cur_proc) is int and cur_proc > 0) and (
                        prev_partial_processed is None or type(cur_proc) is not int
                        or cur_proc > prev_partial_processed)
                    within_limit = (snap.get("attempt", 0) < MODAL_ATTEMPT_LIMIT if modal
                                    else resumes_done < MAX_AUTO_RESUME_ATTEMPTS)
                    with self._lock:
                        advance = (not remote_background and auto_resume and not managed.pause_requested
                                   and made_progress and within_limit)
                        if advance:
                            managed.status_snapshot = dict(snap, state="STARTING", remote_state="SUBMITTING")
                    if advance:
                        try:
                            engine.resume(managed.engine_job_id, max_rows=max_rows)
                        except Exception as exc:
                            if not modal:
                                raise
                            observed = engine.local_status(managed.engine_job_id)
                            if observed.get("attempt") != snap.get("attempt") or observed.get("state") != "INTERRUPTED":
                                # Submission may already have claimed the next attempt. Poll only.
                                with self._lock:
                                    managed.observe(observed)
                                prev_partial_processed = cur_proc
                                continue
                            if (isinstance(exc, OSError) or getattr(exc, "code", None) == "CONNECTION_CHECK_FAILED") and resume_failures < len(MODAL_RECOVERY_DELAYS):
                                with self._lock:
                                    managed.recovering = True
                                time.sleep(MODAL_RECOVERY_DELAYS[resume_failures])
                                resume_failures += 1
                                continue
                            self._set_engine_policy(managed, auto_resume, max_rows, paused=True)
                            with self._lock:
                                managed.error_message = str(exc)
                        else:
                            resume_failures = 0
                            resumes_done += 1
                            if type(cur_proc) is int:
                                prev_partial_processed = cur_proc
                            continue
                    elif modal and auto_resume and not managed.pause_requested:
                        self._set_engine_policy(managed, auto_resume, max_rows, paused=True)
                    partial_rows = engine.results(managed.engine_job_id)
                    if partial_rows:
                        exp = export_c04_engine_results(
                            managed.loaded.rows, partial_rows, managed.job_dir / "exports",
                            allow_partial=True, selection=managed.loaded.selection,
                        )
                        self._write_export_manifest(
                            managed.job_dir / "exports", self._current_export_fingerprint(managed.engine_job_id, snap),
                        )
                        with self._lock:
                            managed.export_summary = exp
                    with self._lock:
                        managed.status_snapshot = snap
                    break

                if state == "COMPLETED":
                    final_rows = engine.results(managed.engine_job_id)
                    exp = export_c04_engine_results(
                        managed.loaded.rows,
                        final_rows,
                        managed.job_dir / "exports",
                        allow_partial=False,
                        selection=managed.loaded.selection,
                    )
                    self._write_export_manifest(
                        managed.job_dir / "exports",
                        self._current_export_fingerprint(managed.engine_job_id, snap),
                    )
                    with self._lock:
                        managed.export_summary = exp
                        managed.status_snapshot = snap
                    break

                # Terminal provider errors leave the parent checkpoint available for explicit Resume.
                if modal and managed.auto_resume is not None:
                    self._set_engine_policy(managed, auto_resume, max_rows, paused=True)
                with self._lock:
                    managed.observe(snap)
                break
        except Exception as exc:
            with self._lock:
                snap = managed.status_snapshot
                if snap.get("state") in ("STARTING", "RUNNING"):
                    managed.observe(dict(snap, state="UNKNOWN", remote_state="UNKNOWN", processed=None))
                managed.error_message = str(exc)
        finally:
            with self._lock:
                managed.active = False
                managed.recovering = False
                managed.finished_at = time.monotonic()

    # --- Real C03 Remote Backend workflow (strictly per C03_CONTRACT.md) ---

    def _require_admin_auth(self) -> None:
        if not self.admin_config.is_authorized():
            raise PermissionError(
                "Remote backend is not authorized. Administrator must configure kaggle_owner, "
                "written_approval, and provider_permitted=true once before running remote jobs."
            )

    def start_c03_synthetic_job(
        self,
        *,
        max_rows: int | None = None,
        auto_resume: bool | None = None,
    ) -> RemoteManagedJob:
        """Prepare, submit, poll, fetch, and optionally auto-resume a C03 synthetic job."""
        self._require_admin_auth()
        run_id = uuid.uuid4().hex[:12]
        job_dir = self.remote_root / f"c03_{run_id}"
        snapshot = self._prepare_synthetic_fn(job_dir, self.admin_config.kaggle_owner)
        job_id = str(snapshot["job_id"])

        managed = RemoteManagedJob(
            job_id=job_id,
            job_dir=job_dir,
            snapshot=snapshot,
            started_at=time.monotonic(),
            active=True,
        )
        with self._lock:
            self._remote_jobs[job_id] = managed

        should_auto_resume = self.admin_config.auto_resume if auto_resume is None else bool(auto_resume)
        threading.Thread(
            target=self._run_c03_lifecycle,
            args=(managed, max_rows, should_auto_resume),
            daemon=True,
        ).start()
        return managed

    def get_remote_job(self, job_id: str) -> RemoteManagedJob:
        if not SAFE_JOB_ID_RE.fullmatch(job_id):
            raise KeyError("Invalid remote job_id format.")
        with self._lock:
            if job_id not in self._remote_jobs:
                raise KeyError(f"Unknown remote job_id: {job_id}")
            return self._remote_jobs[job_id]

    def resume_c03_job(self, job_id: str, *, max_rows: int | None = None) -> RemoteManagedJob:
        """Manually resume a verified PARTIAL C03 synthetic job."""
        self._require_admin_auth()
        managed = self.get_remote_job(job_id)
        with self._lock:
            if managed.active:
                return managed
            if managed.snapshot.get("state") != "PARTIAL":
                raise ResultValidationError(
                    f"Only PARTIAL synthetic jobs can be resumed (current state: {managed.snapshot.get('state')})."
                )
            managed.active = True
            managed.finished_at = None
            managed.error_message = None

        threading.Thread(
            target=self._run_c03_lifecycle,
            args=(managed, max_rows, self.admin_config.auto_resume, True),
            daemon=True,
        ).start()
        return managed

    def _run_c03_lifecycle(
        self,
        managed: RemoteManagedJob,
        max_rows: int | None,
        auto_resume: bool,
        is_resume: bool = False,
    ) -> None:
        backend = self._backend_factory(managed.job_dir)
        resumes_done = 0
        try:
            if is_resume:
                snap = backend.resume(
                    approval=self.admin_config.written_approval,
                    provider_permitted=self.admin_config.provider_permitted,
                    max_rows=max_rows,
                    max_seconds=self.admin_config.max_seconds,
                )
            else:
                snap = backend.submit(
                    approval=self.admin_config.written_approval,
                    provider_permitted=self.admin_config.provider_permitted,
                    max_rows=max_rows,
                    max_seconds=self.admin_config.max_seconds,
                )
            with self._lock:
                managed.snapshot = snap

            while True:
                state = managed.snapshot.get("state")
                if state in ("PREPARED", "SUBMITTING", "QUEUED", "RUNNING", "UNKNOWN"):
                    time.sleep(self.admin_config.poll_interval_seconds)
                    snap = backend.poll()
                    with self._lock:
                        managed.snapshot = snap
                    continue

                if state == "OUTPUT_READY":
                    snap = backend.fetch_results()
                    exp = export_c03_synthetic_results(managed.job_dir, snap, managed.job_dir / "exports")
                    with self._lock:
                        managed.snapshot = snap
                        managed.export_summary = exp
                    continue

                if state == "PARTIAL":
                    if auto_resume and resumes_done < MAX_AUTO_RESUME_ATTEMPTS:
                        resumes_done += 1
                        snap = backend.resume(
                            approval=self.admin_config.written_approval,
                            provider_permitted=self.admin_config.provider_permitted,
                            max_rows=max_rows,
                            max_seconds=self.admin_config.max_seconds,
                        )
                        with self._lock:
                            managed.snapshot = snap
                        continue
                    break

                # Terminal: COMPLETED, FAILED, CANCELLED
                break
        except Exception as exc:
            with self._lock:
                managed.error_message = str(exc)
        finally:
            with self._lock:
                managed.active = False
                managed.finished_at = time.monotonic()

    def inspect_c03_local_status(self, job_dir_str: str) -> dict[str, Any]:
        """Read-only local status of an existing C03 job strictly inside `self.work_dir`."""
        safe_dir = _resolve_safe_subdir(self.work_dir, job_dir_str)
        if not safe_dir.is_dir():
            raise FileNotFoundError(f"C03 job directory not found inside workspace: {safe_dir.name}")
        return self._backend_factory(safe_dir).status()

    def get_export_file(self, mode: str, job_id: str, file_key: str) -> Path:
        if file_key not in EXPORT_KEY_TO_FILENAME:
            raise KeyError(f"Invalid export file key: {file_key}")
        if mode == "demo":
            job: Any = self.get_demo_job(job_id)
        elif mode == "v2_engine":
            job = self.get_engine_job(job_id)
        else:
            job = self.get_remote_job(job_id)
        if job.export_summary is None or file_key not in job.export_summary.files:
            raise FileNotFoundError(f"Export not available: {file_key}")
        return job.export_summary.files[file_key]


INDEX_HTML = _load_index_html()

def create_server(
    app: LocalUIApp,
    host: str = "127.0.0.1",
    port: int = 8501,
) -> ThreadingHTTPServer:
    """Create a localhost-only ThreadingHTTPServer bound to `host:port`."""
    if host.lower() not in LOOPBACK_HOSTS:
        raise SecurityError(
            f"Refusing to bind local UI to non-loopback host {host!r}; use 127.0.0.1 or localhost."
        )

    class Handler(BaseHTTPRequestHandler):
        def _managed_modal(self):
            engine = app._classification_engine
            return engine if isinstance(engine, C05ProductionEngineAdapter) and engine.profiles is not None else None
        def log_message(self, format: str, *args: Any) -> None:
            return

        def _send_json(self, status: int, payload: dict[str, Any]) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)

        def _validate_local_request(self) -> bool:
            host_hdr = self.headers.get("Host", "")
            try:
                valid_host = _is_loopback_netloc(host_hdr)
            except ValueError:
                valid_host = False
            if not valid_host:
                self._send_json(HTTPStatus.FORBIDDEN, {"error": "Forbidden Host header."})
                return False
            origin_hdr = self.headers.get("Origin")
            if origin_hdr is not None and origin_hdr.lower() != f"http://{host_hdr.lower()}":
                self._send_json(HTTPStatus.FORBIDDEN, {"error": "Cross-origin requests are forbidden."})
                return False
            return True

        def _read_json_body(self) -> dict[str, Any]:
            raw_len = self.headers.get("Content-Length", "0")
            try:
                length = int(raw_len)
            except ValueError as exc:
                raise ValueError("Invalid Content-Length header.") from exc
            if length < 0 or length > MAX_BODY_BYTES:
                raise PayloadTooLargeError(
                    f"Request body exceeds limit ({MAX_BODY_BYTES // (1024 * 1024)} MiB)."
                )
            self._body_consumed = True
            raw = self.rfile.read(length) if length > 0 else b"{}"
            payload = json.loads(raw.decode("utf-8"))
            if not isinstance(payload, dict):
                raise ValueError("Expected a JSON object.")
            return payload

        def do_GET(self) -> None:
            if not self._validate_local_request():
                return
            path = urlparse(self.path).path

            if path == "/":
                body = INDEX_HTML.encode("utf-8")
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("X-Content-Type-Options", "nosniff")
                self.end_headers()
                self.wfile.write(body)
                return

            if path == "/api/config":
                modal = self._managed_modal()
                available = app._classification_engine is not None
                if modal is not None:
                    connection = modal.connection_status()
                    available = connection["can_start"]
                summary = app.admin_config.public_summary(engine_available=available)
                if modal is not None:
                    binding = connection["binding"] or {}
                    summary.update(provider="modal", production_authorized=available, auto_resume=True,
                                   modal_configured=available, modal_app=binding.get("app", ""),
                                   modal_environment=binding.get("environment", ""), approval_configured=available,
                                   data_approval_configured=available, provider_permitted=available,
                                   owner_configured=available)
                self._send_json(
                    HTTPStatus.OK,
                    summary,
                )
                return

            if path == "/api/modal/connection":
                engine = self._managed_modal()
                if engine is None:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "UNAVAILABLE"})
                else:
                    self._send_json(HTTPStatus.OK, engine.connection_status())
                return

            if path.startswith("/api/modal/onboarding/auth/status/"):
                engine = self._managed_modal()
                if engine is None:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "UNAVAILABLE"})
                    return
                flow_id = path.removeprefix("/api/modal/onboarding/auth/status/")
                try:
                    self._send_json(HTTPStatus.OK, engine.get_browser_auth(flow_id))
                except ModalConnectionError as exc:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": exc.code})
                return

            if path.startswith("/api/modal/onboarding/setup/status/"):
                engine = self._managed_modal()
                if engine is None:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "UNAVAILABLE"})
                    return
                setup_id = path.removeprefix("/api/modal/onboarding/setup/status/")
                try:
                    self._send_json(HTTPStatus.OK, engine.get_workspace_setup(setup_id))
                except ModalConnectionError as exc:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": exc.code})
                return

            if path == "/api/engine/jobs":
                try:
                    app.recover_modal_coordination(active_only=True)  # Attach to attempts that ended while closed.
                except Exception:
                    pass
                self._send_json(HTTPStatus.OK, {"jobs": app.list_engine_jobs()})
                return

            if path == "/api/demo/jobs":
                self._send_json(HTTPStatus.OK, {"jobs": app.list_demo_jobs()})
                return

            if path.startswith("/api/demo/results/"):
                job_id = path.removeprefix("/api/demo/results/")
                try:
                    payload = app.get_demo_results(job_id)
                except KeyError:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "Unknown demo job."})
                    return
                except ResultValidationError as exc:
                    self._send_json(HTTPStatus.CONFLICT, {"error": str(exc)})
                    return
                self._send_json(HTTPStatus.OK, payload)
                return

            if path.startswith("/api/engine/results/"):
                job_id = path.removeprefix("/api/engine/results/")
                try:
                    job = app.get_engine_job(job_id)
                    if job.status_snapshot.get("state") not in ("INTERRUPTED", "COMPLETED"):
                        self._send_json(HTTPStatus.CONFLICT, {"error": "Verified results are not available."})
                        return
                    rows = app._classification_engine.results(job.engine_job_id)
                    selection = job.loaded.selection
                    results = []
                    for row in rows:
                        idx = row["row_index"]
                        item = dict(row, **source_trace(selection, idx))
                        if 0 <= idx < len(job.loaded.rows):
                            item.update(_result_source(job.loaded.rows[idx]))
                        results.append(item)
                except KeyError:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "Unknown classification job."})
                    return
                except (OSError, ValueError, RuntimeError):
                    self._send_json(HTTPStatus.CONFLICT, {"error": "Could not read verified results."})
                    return
                self._send_json(HTTPStatus.OK, {"selection": selection, "results": results})
                return

            if path.startswith("/api/engine/job/"):
                job_id = path.removeprefix("/api/engine/job/")
                try:
                    job = app.get_engine_job(job_id)
                except KeyError as exc:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": str(exc)})
                    return
                self._send_json(HTTPStatus.OK, job.to_dict())
                return

            if path.startswith("/api/job/"):
                job_id = path.removeprefix("/api/job/")
                try:
                    job = app.get_demo_job(job_id)
                except KeyError as exc:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": str(exc)})
                    return
                self._send_json(HTTPStatus.OK, job.to_dict())
                return

            if path.startswith("/api/remote/job/"):
                job_id = path.removeprefix("/api/remote/job/")
                try:
                    job = app.get_remote_job(job_id)
                except KeyError as exc:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": str(exc)})
                    return
                self._send_json(HTTPStatus.OK, job.to_dict())
                return

            if path.startswith("/api/export/"):
                parts = path.removeprefix("/api/export/").split("/")
                # Support both /api/export/<mode>/<job_id>/<file_key> and legacy /api/export/<job_id>/<file_key>
                if len(parts) == 3:
                    mode, job_id, file_key = parts
                elif len(parts) == 2:
                    mode, job_id, file_key = "demo", parts[0], parts[1]
                else:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid export path."})
                    return
                if mode not in ("demo", "v2_engine", "c03_remote"):
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid export mode."})
                    return
                try:
                    file_path = app.get_export_file(mode, job_id, file_key)
                except (KeyError, FileNotFoundError) as exc:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": str(exc)})
                    return
                data = file_path.read_bytes()
                ctype = mimetypes.guess_type(file_path.name)[0] or "application/octet-stream"
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Disposition", f'attachment; filename="{file_path.name}"')
                self.send_header("Content-Length", str(len(data)))
                self.send_header("X-Content-Type-Options", "nosniff")
                self.end_headers()
                self.wfile.write(data)
                return

            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})

        def _discard_unread_body(self) -> None:
            """Read and drop a request body the handler answered without reading (403/404/... rejections).

            Closing a socket with unread received data makes Windows send RST instead of FIN, so the client
            could get WinError 10053/10054 instead of the error response it was sent. Bounded by MAX_BODY_BYTES
            and a short timeout; an oversized or truncated body is simply left unread.
            """
            if getattr(self, "_body_consumed", True):
                return
            try:
                remaining = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                return
            if remaining <= 0 or remaining > MAX_BODY_BYTES:
                return
            try:
                self.connection.settimeout(5)
                while remaining > 0:
                    chunk = self.rfile.read(min(remaining, 1 << 16))
                    if not chunk:
                        break
                    remaining -= len(chunk)
            except OSError:
                pass

        def do_POST(self) -> None:
            self._body_consumed = False
            try:
                self._handle_post()
            finally:
                self._discard_unread_body()

        def _handle_post(self) -> None:
            if not self._validate_local_request():
                return
            path = urlparse(self.path).path

            modal_actions = {"/api/modal/connection/select": "select", "/api/modal/connection/check": "check",
                             "/api/modal/connection/disconnect": "disconnect"}
            if path in modal_actions:
                engine = self._managed_modal()
                if engine is None:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "UNAVAILABLE"})
                    return
                if not self.headers.get("Origin") or self.headers.get_content_type() != "application/json":
                    self._send_json(HTTPStatus.FORBIDDEN, {"error": "SAME_ORIGIN_JSON_REQUIRED"})
                    return
                operation = modal_actions[path]
                try:
                    body = self._read_json_body()
                    required = {"profile_id"} if operation == "select" else set()
                    if body.keys() != required or (required and type(body["profile_id"]) is not str):
                        raise ValueError("Invalid connection request")
                    connection = engine.change_connection(operation, body.get("profile_id"))
                    if operation == "select":
                        app.recover_modal_coordination()
                    self._send_json(HTTPStatus.OK, connection)
                except ModalConnectionError as exc:
                    status = (HTTPStatus.CONFLICT if exc.code in ("JOB_ACTIVE_OR_UNKNOWN", "DISCONNECTED", "RECONNECTING")
                              else HTTPStatus.BAD_REQUEST)
                    self._send_json(status, {"error": exc.code})
                except RuntimeError:
                    self._send_json(HTTPStatus.CONFLICT, {"error": "CONNECTION_BUSY"})
                except (ValueError, OSError):
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "INVALID_CONNECTION_REQUEST"})
                return

            if path.startswith("/api/modal/onboarding/"):
                engine = self._managed_modal()
                if engine is None:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "UNAVAILABLE"})
                    return
                if not self.headers.get("Origin") or self.headers.get_content_type() != "application/json":
                    self._send_json(HTTPStatus.FORBIDDEN, {"error": "SAME_ORIGIN_JSON_REQUIRED"})
                    return
                try:
                    body = self._read_json_body()
                    # Hard security boundary: never allow raw tokens, secrets, or passwords over browser HTTP API.
                    def _has_forbidden_secret_key(obj: Any) -> bool:
                        if isinstance(obj, dict):
                            for k, v in obj.items():
                                kl = str(k).lower()
                                if any(tok in kl for tok in ("token", "secret", "password", "credential")):
                                    return True
                                if _has_forbidden_secret_key(v):
                                    return True
                        elif isinstance(obj, list):
                            return any(_has_forbidden_secret_key(item) for item in obj)
                        return False

                    if _has_forbidden_secret_key(body):
                        self._send_json(HTTPStatus.BAD_REQUEST, {"error": "RAW_CREDENTIALS_FORBIDDEN_IN_BROWSER_API"})
                        return

                    if path == "/api/modal/onboarding/auth/start":
                        allowed = {"profile_id", "modal_app", "modal_environment"}
                        if body.keys() - allowed:
                            raise ValueError("Unexpected field")
                        self._send_json(HTTPStatus.OK, engine.start_browser_auth(body))
                        return
                    if path == "/api/modal/onboarding/auth/cancel":
                        if body.keys() != {"flow_id"} or type(body["flow_id"]) is not str:
                            raise ValueError("Invalid flow_id")
                        self._send_json(HTTPStatus.OK, engine.cancel_browser_auth(body["flow_id"]))
                        return
                    if path == "/api/modal/onboarding/native-credential":
                        allowed = {"profile_id", "modal_app", "modal_environment"}
                        if body.keys() - allowed:
                            raise ValueError("Unexpected field")
                        self._send_json(HTTPStatus.OK, engine.trigger_native_credential_dialog(body))
                        return
                    if path == "/api/modal/onboarding/inspect":
                        if body.keys() != {"profile_id"} or type(body["profile_id"]) is not str:
                            raise ValueError("Invalid profile_id")
                        self._send_json(HTTPStatus.OK, engine.inspect_profile(body["profile_id"]))
                        return
                    if path == "/api/modal/onboarding/profile/update":
                        if "profile_id" not in body or type(body["profile_id"]) is not str:
                            raise ValueError("Invalid profile_id")
                        allowed = {"profile_id", "modal_app", "modal_environment", "max_seconds"}
                        if body.keys() - allowed:
                            raise ValueError("Unexpected field")
                        self._send_json(HTTPStatus.OK, engine.update_profile_settings(body["profile_id"], body))
                        return
                    if path == "/api/modal/onboarding/profile/delete":
                        if body.keys() != {"profile_id", "confirm_profile_id"} or not all(
                            type(body[k]) is str for k in ("profile_id", "confirm_profile_id")
                        ):
                            raise ValueError("Invalid delete request")
                        self._send_json(
                            HTTPStatus.OK,
                            engine.delete_profile(
                                body["profile_id"],
                                confirm_profile_id=body["confirm_profile_id"],
                            ),
                        )
                        return
                    if path == "/api/modal/onboarding/setup/start":
                        required = {
                            "profile_id", "action", "confirm_workspace", "acknowledge_cost_and_permissions",
                            "app", "environment", "upload_job_id", "hosts",
                        }
                        confirm_attempts = body.get("confirm_attempts")
                        if (
                            body.keys() - {"confirm_attempts"} != required
                            or (confirm_attempts is not None and (
                                body["action"] != "update_ai" or type(confirm_attempts) is not list
                                or not 0 < len(confirm_attempts) <= 500
                                or any(type(item) is not dict or item.keys() != {"key", "evidence_sha256"}
                                       or type(item["key"]) is not str or type(item["evidence_sha256"]) is not str
                                       or not re.fullmatch(r"[0-9a-f]{16}/a[1-9][0-9]{0,3}", item["key"])
                                       or not re.fullmatch(r"[0-9a-f]{64}", item["evidence_sha256"])
                                       for item in confirm_attempts)))
                            or any(type(body[k]) is not str for k in ("profile_id", "action", "confirm_workspace", "app", "environment"))
                            or type(body["acknowledge_cost_and_permissions"]) is not bool
                            or body["action"] not in ("setup_ai", "enable_scope", "update_ai")
                            or type(body["hosts"]) is not list or len(body["hosts"]) > 200
                            or any(type(host) is not str for host in body["hosts"])
                        ):
                            raise ValueError("Invalid setup request")
                        from .modal_onboarding import media_host_summary

                        candidates, input_hash = set(), None
                        if body["upload_job_id"] is not None:
                            try:
                                upload = app.get_demo_job(body["upload_job_id"])
                            except (KeyError, TypeError):
                                raise ModalConnectionError("INVALID_SCOPE_SOURCES") from None
                            candidates = {item["hostname"] for item in media_host_summary(upload.loaded.rows)["hosts"]}
                            input_hash = upload.loaded.input_sha256
                        selected = tuple(sorted(set(body["hosts"])))
                        if (not set(selected) <= candidates or (body["action"] == "enable_scope" and not selected)
                                or (body["action"] == "update_ai" and (selected or input_hash is not None))):
                            raise ModalConnectionError("INVALID_SCOPE_SOURCES")
                        self._send_json(
                            HTTPStatus.OK,
                            engine.start_workspace_setup(
                                body["profile_id"],
                                action=body["action"],
                                confirm_workspace=body["confirm_workspace"],
                                acknowledge_cost_and_permissions=body["acknowledge_cost_and_permissions"],
                                hosts=selected, upload_sha256=input_hash,
                                expected_app=body["app"], expected_environment=body["environment"],
                                confirm_attempts={item["key"]: item["evidence_sha256"]
                                                  for item in confirm_attempts or ()},
                            ),
                        )
                        return
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})
                    return
                except ModalConnectionError as exc:
                    conflict_codes = ("JOB_ACTIVE_OR_UNKNOWN", "PROFILE_IN_USE", "SETUP_BUSY", "PROFILE_ALREADY_EXISTS",
                                      "RECONNECTING")
                    status = HTTPStatus.CONFLICT if exc.code in conflict_codes else HTTPStatus.BAD_REQUEST
                    self._send_json(status, {"error": exc.code, **({"error_detail": exc.detail}
                                    if exc.stage in ("update_guard", "deploy_config") and exc.detail else {})})
                except RuntimeError:
                    self._send_json(HTTPStatus.CONFLICT, {"error": "CONNECTION_BUSY"})
                except (ValueError, OSError):
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "INVALID_CONNECTION_REQUEST"})
                return

            if path in ("/api/validate", "/api/input/inspect"):
                try:
                    body = self._read_json_body()
                    filename = str(body.get("filename", ""))
                    encoded = body.get("content_b64", "")
                    if not isinstance(encoded, str):
                        raise ValueError("content_b64 must be a base64 string.")
                    raw = base64.b64decode(encoded, validate=True)
                    if path == "/api/input/inspect":
                        if len(raw) > MAX_UPLOAD_BYTES:
                            raise PayloadTooLargeError("Uploaded file exceeds maximum allowed size.")
                        table, _, _ = inspect_table(raw, filename, sheet=body.get("sheet"))
                        self._send_json(HTTPStatus.OK, table)
                        return
                    job = app.validate_upload(filename, raw, selection=body.get("selection"))
                except PayloadTooLargeError as exc:
                    self._send_json(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, {"error": str(exc)})
                    return
                except (InputValidationError, ValueError, KeyError) as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                    return
                from .modal_onboarding import media_host_summary

                self._send_json(HTTPStatus.OK, dict(job.to_dict(), media_sources=media_host_summary(job.loaded.rows)))
                return

            if path == "/api/start-demo":
                try:
                    body = self._read_json_body()
                    job = app.start_demo_job(str(body.get("job_id", "")))
                except (KeyError, ResultValidationError, ValueError) as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                    return
                self._send_json(HTTPStatus.OK, job.to_dict())
                return

            if path == "/api/engine/start":
                try:
                    body = self._read_json_body()
                    managed = app.start_engine_job(
                        str(body.get("upload_job_id", "")),
                        max_rows=body.get("max_rows"),
                        auto_resume=body.get("auto_resume"),
                    )
                except PermissionError as exc:
                    code = "MEDIA_SCOPE_REQUIRED" if str(exc) == "MEDIA_SCOPE_REQUIRED" else "No authorized Modal connection"
                    self._send_json(HTTPStatus.FORBIDDEN, {"error": code})
                    return
                except RuntimeError as exc:
                    msg = str(exc)
                    code = (
                        HTTPStatus.CONFLICT
                        if "duplicate submission blocked" in msg.lower()
                        else HTTPStatus.SERVICE_UNAVAILABLE
                    )
                    self._send_json(code, {"error": msg, "user_message_vi": humanize_error_vi(msg)})
                    return
                except (KeyError, ResultValidationError, ValueError) as exc:
                    msg = str(exc)
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": msg, "user_message_vi": humanize_error_vi(msg)})
                    return
                self._send_json(HTTPStatus.OK, managed.to_dict())
                return

            if path.startswith("/api/engine/pause/"):
                job_id = path.removeprefix("/api/engine/pause/")
                try:
                    self._send_json(HTTPStatus.OK, app.pause_engine_job(job_id).to_dict())
                except KeyError:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "Unknown job"})
                except (ValueError, OSError):
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Could not persist safe pause"})
                except (PermissionError, RuntimeError):
                    self._send_json(HTTPStatus.SERVICE_UNAVAILABLE, {"error": "Remote pause was not confirmed"})
                return

            if path.startswith(("/api/engine/abandon/", "/api/engine/reopen/")):
                reopen = path.startswith("/api/engine/reopen/")
                job_id = path.rsplit("/", 1)[1]
                try:
                    body = self._read_json_body()
                    if body.keys() - {"confirm_job_id"}:
                        raise ValueError("Only confirm_job_id is accepted.")
                    managed = app.abandon_engine_job(job_id, confirm_job_id=str(body.get("confirm_job_id", "")),
                                                     reopen=reopen)
                except KeyError:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "Unknown job"})
                    return
                except PermissionError:
                    self._send_json(HTTPStatus.FORBIDDEN, {"error": "Job belongs to a different or unverified Modal connection"})
                    return
                except RuntimeError as exc:  # Includes RemoteError: not abandonable / not abandoned / job active.
                    msg = str(exc)
                    self._send_json(HTTPStatus.CONFLICT, {"error": msg, "user_message_vi": humanize_error_vi(msg)})
                    return
                except ValueError as exc:
                    msg = str(exc)
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": msg, "user_message_vi": humanize_error_vi(msg)})
                    return
                self._send_json(HTTPStatus.OK, managed.to_dict())
                return

            if path.startswith("/api/engine/monitor/"):
                job_id = path.removeprefix("/api/engine/monitor/")
                try:
                    body = self._read_json_body()
                    managed = app.monitor_engine_job(job_id, auto_resume=body.get("auto_resume"))
                except PermissionError:
                    self._send_json(HTTPStatus.FORBIDDEN, {"error": "Job belongs to a different or unverified Modal connection"})
                    return
                except RuntimeError as exc:
                    self._send_json(HTTPStatus.SERVICE_UNAVAILABLE, {"error": str(exc)})
                    return
                except (KeyError, ValueError) as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                    return
                self._send_json(HTTPStatus.OK, managed.to_dict())
                return

            if path.startswith("/api/engine/resume/"):
                job_id = path.removeprefix("/api/engine/resume/")
                try:
                    body = self._read_json_body()
                    if body.keys() - {"max_rows", "auto_resume"}:
                        raise ValueError("Resume uses the original input selection. Only attempt controls are accepted.")
                    managed = app.resume_engine_job(
                        job_id,
                        max_rows=body.get("max_rows"),
                        auto_resume=body.get("auto_resume"),
                    )
                except PermissionError:
                    self._send_json(HTTPStatus.FORBIDDEN, {"error": "Job belongs to a different or unverified Modal connection"})
                    return
                except RuntimeError as exc:
                    msg = str(exc)
                    code = (
                        HTTPStatus.CONFLICT
                        if "duplicate submission blocked" in msg.lower()
                        else HTTPStatus.SERVICE_UNAVAILABLE
                    )
                    self._send_json(code, {"error": msg, "user_message_vi": humanize_error_vi(msg)})
                    return
                except (KeyError, ResultValidationError, ValueError) as exc:
                    msg = str(exc)
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": msg, "user_message_vi": humanize_error_vi(msg)})
                    return
                self._send_json(HTTPStatus.OK, managed.to_dict())
                return

            if path == "/api/remote/start-synthetic":
                try:
                    body = self._read_json_body()
                    max_rows = body.get("max_rows")
                    auto_resume = body.get("auto_resume")
                    managed = app.start_c03_synthetic_job(max_rows=max_rows, auto_resume=auto_resume)
                except PermissionError as exc:
                    self._send_json(HTTPStatus.FORBIDDEN, {"error": str(exc)})
                    return
                except Exception as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                    return
                self._send_json(HTTPStatus.OK, managed.to_dict())
                return

            if path.startswith("/api/remote/resume/"):
                job_id = path.removeprefix("/api/remote/resume/")
                try:
                    body = self._read_json_body()
                    managed = app.resume_c03_job(job_id, max_rows=body.get("max_rows"))
                except PermissionError as exc:
                    self._send_json(HTTPStatus.FORBIDDEN, {"error": str(exc)})
                    return
                except Exception as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                    return
                self._send_json(HTTPStatus.OK, managed.to_dict())
                return

            if path == "/api/c03-status":
                try:
                    body = self._read_json_body()
                    snapshot = app.inspect_c03_local_status(str(body.get("job_dir", "")))
                except SecurityError as exc:
                    self._send_json(HTTPStatus.FORBIDDEN, {"error": str(exc)})
                    return
                except Exception as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                    return
                self._send_json(HTTPStatus.OK, snapshot)
                return

            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})

    class LoopbackServer(ThreadingHTTPServer):
        def server_bind(self) -> None:
            if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                self.allow_reuse_address = False
                self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            super().server_bind()

    return LoopbackServer((host, port), Handler)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Product Classifier V2 — Minimal Local UI")
    parser.add_argument("--host", default="127.0.0.1", help="Loopback host only (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8501, help="Bind port (default: 8501)")
    parser.add_argument(
        "--work-dir",
        type=Path,
        default=Path("runtime/local_ui"),
        help="Local workspace directory for uploaded inputs, C03 jobs, and exports",
    )
    parser.add_argument(
        "--admin-config",
        type=Path,
        default=Path("runtime/local_ui/admin_config.json"),
        help="Optional one-time administrator remote authorization JSON file",
    )
    from . import deploy_profiles

    parser.add_argument("--deploy-profile", default=None, metavar="NAME", choices=sorted(deploy_profiles.PROFILES),
                        help="Deployment profile for 'Cập nhật AI' (default: <admin-config dir>/deploy-profile.json, "
                             f"else {deploy_profiles.RELEASE_PROFILE}); ignored when PC_* deployment variables are set")
    args = parser.parse_args(argv)
    # Same start-up rule as the Desktop (section 20): without it this entry point expressed no configuration, so an
    # offered "Cập nhật AI" would have redeployed the production worker with the default (non-fast) image.
    import os

    resolution = deploy_profiles.apply_desktop_profile(os.environ, requested=args.deploy_profile,
                                                       config_dir=args.admin_config.parent)
    print(f"Deploy profile: {resolution['profile'] or 'none'} (source={resolution['source']}) "
          f"deploy_config={resolution['sha256'] or 'none'}"
          + (f" ERROR: {resolution['error']}" if resolution["error"] else ""))

    admin_cfg = AdminRemoteConfig.load(args.admin_config)
    c05_engine = build_c05_engine_if_authorized(admin_cfg, args.work_dir)
    if c05_engine is None and not admin_cfg.is_authorized():
        admin_cfg = AdminRemoteConfig(provider="modal", auto_resume=False)
        c05_engine = build_managed_modal_engine(args.work_dir, args.admin_config.parent)
    app = LocalUIApp(
        args.work_dir,
        admin_config=admin_cfg,
        classification_engine=c05_engine,
        engine_poll_interval=admin_cfg.poll_interval_seconds,
    )
    server = create_server(app, host=args.host, port=args.port)
    mode_label = "C05 Production Ready + Demo" if c05_engine is not None else "Demo Mode (Admin C05 config required for real runs)"
    print(f"Product Classifier V2 Local UI [{mode_label}] running at http://{args.host}:{args.port}")
    threading.Thread(target=app.restore_modal_session, daemon=True).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
