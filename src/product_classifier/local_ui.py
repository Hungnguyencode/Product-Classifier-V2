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
import threading
import time
import uuid
from dataclasses import dataclass, field
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from .io import (
    ExportSummary,
    source_trace,
    InputValidationError,
    LoadedInput,
    ResultValidationError,
    export_results,
    read_products,
)
from .input_selection import inspect_table, select_products
from .ui_backend import (
    AdminRemoteConfig,
    BackendFactoryFn,
    C05ProductionEngineAdapter,
    ClassificationEngineProtocol,
    PrepareSyntheticFn,
    build_c05_engine_if_authorized,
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
MAX_AUTO_RESUME_ATTEMPTS = 5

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


def _is_loopback_origin(origin_header: str) -> bool:
    parsed = urlparse(origin_header)
    return parsed.scheme in ("http", "https") and (parsed.hostname or "").lower() in LOOPBACK_HOSTS


def _resolve_safe_subdir(root: Path, candidate: str) -> Path:
    """Resolve `candidate` and guarantee it stays strictly inside `root`."""
    resolved_root = Path(root).resolve()
    raw_path = Path(candidate)
    resolved = (resolved_root / raw_path).resolve() if not raw_path.is_absolute() else raw_path.resolve()
    if resolved == resolved_root or not resolved.is_relative_to(resolved_root):
        raise SecurityError("Job directory must be located inside the local application workspace.")
    return resolved


@dataclass
class LocalDemoJob:
    job_id: str
    filename: str
    loaded: LoadedInput
    job_dir: Path
    state: str = "VALIDATED"
    is_demo: bool = True
    started_at: float | None = None
    finished_at: float | None = None
    processed: int = 0
    results: list[dict[str, Any]] = field(default_factory=list)
    export_summary: ExportSummary | None = None
    error_message: str | None = None

    def elapsed_seconds(self) -> float:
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
            "filename": self.filename,
            "format": self.loaded.format,
            "input_sha256": self.loaded.input_sha256,
            "row_count": len(self.loaded.rows),
            "state": self.state,
            "is_demo": True,
            "mode_notice": "Chế độ thử nghiệm (kết quả giả lập — không phải suy luận AI thật).",
            "elapsed_seconds": self.elapsed_seconds(),
            "processed": self.processed,
            "counts": self.counts(),
            "error_message": self.error_message,
            "preview_rows": self.loaded.rows[:5],
            "selection": self.loaded.selection,
            "export_ready": self.export_summary is not None,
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
            "classification": "",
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
        return {
            "job_id": self.job_id,
            "engine_job_id": self.engine_job_id,
            "mode": "v2_engine",
            "is_demo": False,
            "mode_notice": "Phân loại bằng AI thật (C04/C05) — Số liệu chỉ phản ánh checkpoint đã xác minh.",
            "filename": self.filename,
            "row_count": self.status_snapshot.get("row_count", len(self.loaded.rows)),
            **({"selection": self.loaded.selection} if self.loaded.selection is not None else {}),
            "state": self.status_snapshot.get("state", "STARTING"),
            "remote_state": self.status_snapshot.get("remote_state"),
            "attempt": self.status_snapshot.get("attempt"),
            "remote_ref": self.status_snapshot.get("remote_ref"),
            "processed": self.status_snapshot.get("processed"),
            "pending": self.status_snapshot.get("pending"),
            "counts": safe_counts,
            "devices": self.status_snapshot.get("devices"),
            "setup_seconds": self.status_snapshot.get("setup_seconds"),
            "elapsed_seconds": self.elapsed_seconds(),
            "error_message": raw_error,
            "user_message_vi": humanize_error_vi(raw_error),
            "export_ready": self.export_summary is not None,
            "is_partial_export": (
                self.export_summary.is_partial if self.export_summary is not None else False
            ),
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

        self._lock = threading.Lock()
        self._demo_jobs: dict[str, LocalDemoJob] = {}
        self._engine_jobs: dict[str, EngineManagedJob] = {}
        self._remote_jobs: dict[str, RemoteManagedJob] = {}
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

    def start_demo_job(self, job_id: str) -> LocalDemoJob:
        job = self.get_demo_job(job_id)
        with self._lock:
            if job.state == "RUNNING":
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
            with self._lock:
                job.export_summary = summary
                job.state = "COMPLETED"
                job.finished_at = time.monotonic()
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
            with self._lock:
                self._engine_jobs[jid] = managed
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

        # Pass filename if adapter supports persisting UI metadata alongside C05 job_dir
        if upload.loaded.selection is not None:
            if not isinstance(self._classification_engine, C05ProductionEngineAdapter):
                raise ValueError("The configured backend does not support selected input.")
            engine_job_id = self._classification_engine.start(
                upload.loaded.rows, max_rows=max_rows, filename=upload.filename, selection=upload.loaded.selection
            )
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

        should_auto_resume = self.admin_config.auto_resume if auto_resume is None else bool(auto_resume)
        should_auto_resume = should_auto_resume and self.admin_config.provider != "modal"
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
            managed.active = True
            managed.finished_at = None
            managed.error_message = None

        should_auto_resume = self.admin_config.auto_resume if auto_resume is None else bool(auto_resume)
        should_auto_resume = should_auto_resume and self.admin_config.provider != "modal"
        threading.Thread(
            target=self._run_engine_lifecycle,
            args=(managed, None, should_auto_resume),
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
            if cur_state in ("STARTING", "RUNNING", "UNKNOWN"):
                raise RuntimeError(
                    f"Duplicate submission blocked: job {job_id} is {cur_state}. Monitor existing attempt first."
                )
            if cur_state != "INTERRUPTED":
                raise ResultValidationError(
                    f"Only INTERRUPTED/PARTIAL jobs can be resumed (current state: {cur_state})."
                )
            managed.active = True
            managed.finished_at = None
            managed.error_message = None

        try:
            self._classification_engine.resume(managed.engine_job_id, max_rows=max_rows)
        except Exception:
            with self._lock:
                managed.active = False
            raise

        should_auto_resume = self.admin_config.auto_resume if auto_resume is None else bool(auto_resume)
        should_auto_resume = should_auto_resume and self.admin_config.provider != "modal"
        threading.Thread(
            target=self._run_engine_lifecycle,
            args=(managed, max_rows, should_auto_resume),
            daemon=True,
        ).start()
        return managed

    def _run_engine_lifecycle(
        self,
        managed: EngineManagedJob,
        max_rows: int | None,
        auto_resume: bool,
    ) -> None:
        assert self._classification_engine is not None
        engine = self._classification_engine
        resumes_done = 0
        try:
            while True:
                snap = engine.status(managed.engine_job_id)
                state = snap.get("state")

                if state in ("STARTING", "RUNNING"):
                    with self._lock:
                        managed.status_snapshot = snap
                    time.sleep(self.engine_poll_interval)
                    continue

                if state == "UNKNOWN":
                    # Stop honestly without fabricating progress or auto-resubmitting
                    with self._lock:
                        managed.status_snapshot = snap
                    break

                if state == "INTERRUPTED":
                    partial_rows = engine.results(managed.engine_job_id)
                    exp = None
                    if partial_rows:
                        exp = export_c04_engine_results(
                            managed.loaded.rows,
                            partial_rows,
                            managed.job_dir / "exports",
                            allow_partial=True,
                            selection=managed.loaded.selection,
                        )
                        self._write_export_manifest(
                            managed.job_dir / "exports",
                            self._current_export_fingerprint(managed.engine_job_id, snap),
                        )
                    with self._lock:
                        managed.status_snapshot = snap
                        if exp is not None:
                            managed.export_summary = exp
                    if auto_resume and resumes_done < MAX_AUTO_RESUME_ATTEMPTS:
                        resumes_done += 1
                        engine.resume(managed.engine_job_id, max_rows=max_rows)
                        continue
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

                # FAILED or unknown terminal state
                with self._lock:
                    managed.status_snapshot = snap
                break
        except Exception as exc:
            with self._lock:
                managed.error_message = str(exc)
        finally:
            with self._lock:
                managed.active = False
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


INDEX_HTML = """<!doctype html>
<html lang="vi">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Phân loại Sản phẩm V2 — Ứng dụng Nội bộ</title>
  <style>
    :root {
      --bg: #f6f8fa; --card: #ffffff; --border: #d0d7de; --text: #1f2328; --muted: #656d76;
      --primary: #0969da; --primary-hover: #0550ae;
      --per: #1a7f37; --fix: #0969da; --fail: #cf222e;
      --warn-bg: #fff8c5; --warn-border: #d4a72c;
      --info-bg: #ddf4ff; --info-border: #54aeff;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      background: var(--bg); color: var(--text); line-height: 1.5;
    }
    .container { max-width: 940px; margin: 26px auto; padding: 0 20px 40px; }
    header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 14px; gap: 12px; }
    h1 { font-size: 1.45rem; margin: 0; }
    .badge {
      display: inline-block; padding: 4px 10px; border-radius: 999px;
      font-size: 0.78rem; font-weight: 600;
      background: var(--warn-bg); border: 1px solid var(--warn-border); color: #5c4300;
    }
    .badge-real {
      background: var(--info-bg); border: 1px solid var(--info-border); color: #0550ae;
    }
    .notice {
      background: var(--warn-bg); border: 1px solid var(--warn-border);
      border-radius: 8px; padding: 10px 14px; font-size: 0.9rem; margin-bottom: 16px;
    }
    .notice-real {
      background: var(--info-bg); border: 1px solid var(--info-border); color: #0a3069;
    }
    .card {
      background: var(--card); border: 1px solid var(--border);
      border-radius: 10px; padding: 18px 20px; margin-bottom: 16px;
    }
    .card h2 { font-size: 1.05rem; margin: 0 0 12px; display: flex; justify-content: space-between; align-items: center; gap: 8px; }
    .dropzone {
      border: 2px dashed var(--border); border-radius: 8px; padding: 24px;
      text-align: center; cursor: pointer; background: #fafbfc; transition: border-color .15s;
    }
    .dropzone.dragover { border-color: var(--primary); background: #eef6ff; }
    .dropzone p { margin: 4px 0; color: var(--muted); }
    .btn {
      display: inline-block; padding: 9px 16px; border-radius: 6px; border: 1px solid transparent;
      font-size: 0.92rem; font-weight: 600; cursor: pointer; text-decoration: none;
    }
    .btn-primary { background: var(--primary); color: #fff; }
    .btn-primary:hover:not(:disabled) { background: var(--primary-hover); }
    .btn-primary:disabled { opacity: 0.5; cursor: not-allowed; }
    .btn-secondary { background: #fff; color: var(--text); border-color: var(--border); }
    .btn-secondary:hover:not(:disabled) { background: #f3f4f6; }
    .btn-secondary:disabled { opacity: 0.5; cursor: not-allowed; }
    .metrics { display: grid; grid-template-columns: repeat(auto-fit, minmax(145px, 1fr)); gap: 10px; margin: 14px 0; }
    .metric {
      border: 1px solid var(--border); border-radius: 8px; padding: 10px 10px; text-align: center;
      background: #fafbfc; min-width: 0;
    }
    .metric .label { font-size: 0.75rem; color: var(--muted); font-weight: 600; }
    .metric .val { font-size: 1.15rem; font-weight: 700; margin-top: 3px; overflow-wrap: anywhere; line-height: 1.3; }
    .state-code { display: block; font-size: 0.72rem; font-weight: 600; color: var(--muted); font-family: ui-monospace, SFMono-Regular, Menlo, monospace; margin-top: 2px; }
    @media (max-width: 680px) {
      header { flex-direction: column; align-items: flex-start; }
      .metrics { grid-template-columns: repeat(2, 1fr); }
      .metric-status { grid-column: 1 / -1; }
    }
    .val.per { color: var(--per); } .val.fix { color: var(--fix); } .val.fail { color: var(--fail); }
    .error-box {
      background: #ffebe9; border: 1px solid #ff8182; color: #82071e;
      border-radius: 6px; padding: 10px 12px; margin-top: 10px; font-size: 0.9rem;
    }
    .ok-box {
      background: #dafbe1; border: 1px solid #4ac26b; color: #116329;
      border-radius: 6px; padding: 10px 12px; margin-top: 10px; font-size: 0.9rem;
    }
    .exports { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 10px; }
    table { width: 100%; border-collapse: collapse; font-size: 0.84rem; margin-top: 10px; }
    th, td { border: 1px solid var(--border); padding: 6px 8px; text-align: left; }
    th { background: #f3f4f6; }
    details.card { padding: 14px 20px; }
    details summary { cursor: pointer; font-weight: 600; color: var(--muted); font-size: 0.94rem; }
    .hidden { display: none; }
  </style>
</head>
<body>
  <div class="container">
    <header>
      <h1>Phân loại Sản phẩm V2</h1>
      <span id="headerModeBadge" class="badge">Chế độ thử nghiệm</span>
    </header>

    <div id="modeNoticeBanner" class="notice">
      <strong>Lưu ý chế độ chạy:</strong> Ứng dụng tách biệt rõ giữa <strong>Chế độ thử nghiệm</strong>
      (kết quả giả lập để kiểm tra quy trình — không phải suy luận AI thật) và
      <strong>Phân loại bằng AI thật</strong> (sử dụng backend C05 khi quản trị viên đã cấu hình phê duyệt).
    </div>

    <section class="card">
      <h2>1. Chọn tệp sản phẩm (CSV hoặc XLSX)</h2>
      <div id="dropzone" class="dropzone">
        <p><strong>Kéo và thả tệp CSV hoặc XLSX vào đây</strong> (tối đa 15 MiB)</p>
        <p>Các cột bắt buộc: <code>provider, title, product_type, size, thumbnail, designs</code></p>
        <button id="browseBtn" type="button" class="btn btn-secondary" style="margin-top:8px;">Chọn tệp</button>
        <input id="fileInput" type="file" accept=".csv,.xlsx" class="hidden" />
      </div>
      <div id="validationFeedback"></div>
      <div id="previewContainer"></div>
    </section>

    <section class="card">
      <h2>2. Bắt đầu phân loại &amp; Theo dõi <span id="activeModeBadge" class="badge">Chế độ thử nghiệm</span></h2>
      <div style="display:flex; flex-wrap:wrap; align-items:center; gap:10px;">
        <button id="startEngineBtn" type="button" class="btn btn-primary hidden" disabled>Phân loại bằng AI thật</button>
        <button id="resumeEngineBtn" type="button" class="btn btn-secondary hidden">Tiếp tục phiên</button>
        <button id="startBtn" type="button" class="btn btn-secondary" disabled>Chạy thử nghiệm (Giả lập)</button>
        <span id="statusText" style="color:var(--muted); font-size:0.92rem;">Đang chờ tệp đầu vào hợp lệ.</span>
      </div>
      <div class="metrics">
        <div class="metric metric-status"><div class="label">Trạng thái</div><div id="mState" class="val">—</div></div>
        <div class="metric"><div class="label">Thời gian chạy</div><div id="mElapsed" class="val">0.0s</div></div>
        <div class="metric"><div class="label">Cá nhân hóa (PER)</div><div id="mPer" class="val per">0</div></div>
        <div class="metric"><div class="label">Cố định (FIX)</div><div id="mFix" class="val fix">0</div></div>
        <div class="metric"><div class="label">Lỗi xử lý (FAILED)</div><div id="mFail" class="val fail">0</div></div>
      </div>
      <div id="progressNote" style="font-size:0.86rem; color:var(--muted);"></div>
      <div id="engineErrorBox"></div>
      <div id="recoveredJobsBox" class="hidden" style="margin-top:14px; border-top:1px solid var(--border); padding-top:12px;">
        <div style="font-size:0.88rem; font-weight:600; margin-bottom:4px;">Các phiên phân loại đã lưu / khôi phục trên máy</div>
        <div style="font-size:0.82rem; color:var(--muted); margin-bottom:6px;">
          Khi mở lại ứng dụng, bạn có thể theo dõi tiếp phiên đang chạy, tiếp tục phiên tạm dừng hoặc tải lại kết quả đã hoàn tất.
        </div>
        <div id="recoveredJobsList"></div>
      </div>
    </section>

    <section class="card">
      <h2>3. Xuất kết quả</h2>
      <p id="exportHint" style="margin:0; color:var(--muted); font-size:0.9rem;">
        Các tệp kết quả sẽ hiển thị tại đây sau khi phân loại hoàn tất (đã bảo vệ chống công thức độc hại trong bảng tính).
      </p>
      <div id="exportLinks" class="exports"></div>
    </section>

    <details class="card">
      <summary>Khu vực Quản trị viên &amp; Kiểm thử kỹ thuật (C03 / C05)</summary>
      <div style="margin-top:14px;">
        <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:8px;">
          <strong style="font-size:0.94rem;">Trạng thái cấu hình hệ thống &amp; Kiểm thử C03</strong>
          <span id="adminBadge" class="badge badge-real">Đang kiểm tra cấu hình...</span>
        </div>
        <p id="adminNote" style="margin:0 0 12px; font-size:0.88rem; color:var(--muted);"></p>
        <div style="display:flex; flex-wrap:wrap; align-items:center; gap:10px;">
          <button id="c03StartBtn" type="button" class="btn btn-primary" disabled>Chạy kiểm thử kỹ thuật C03 (24 dòng tổng hợp)</button>
          <button id="c03ResumeBtn" type="button" class="btn btn-secondary hidden">Tiếp tục phiên C03</button>
          <span id="c03StatusText" style="color:var(--muted); font-size:0.9rem;"></span>
        </div>
        <div id="c03Metrics" class="metrics hidden">
          <div class="metric"><div class="label">Trạng thái C03</div><div id="rState" class="val">—</div></div>
          <div class="metric"><div class="label">Thời gian chạy</div><div id="rElapsed" class="val">0.0s</div></div>
          <div class="metric"><div class="label">Cá nhân hóa (PER)</div><div id="rPer" class="val per">—</div></div>
          <div class="metric"><div class="label">Cố định (FIX)</div><div id="rFix" class="val fix">—</div></div>
          <div class="metric"><div class="label">Lỗi xử lý (FAILED)</div><div id="rFail" class="val fail">—</div></div>
        </div>
        <div id="c03ProgressNote" style="font-size:0.86rem; color:var(--muted);"></div>
        <div id="c03ErrorBox"></div>
        <div id="c03ExportLinks" class="exports"></div>
        <div style="margin-top:14px; border-top:1px solid var(--border); padding-top:10px;">
          <strong style="font-size:0.84rem; color:var(--muted);">Chẩn đoán kỹ thuật (chỉ dành cho Quản trị viên)</strong>
          <pre id="adminDiagLog" style="background:#f6f8fa;border:1px solid var(--border);border-radius:6px;padding:8px 10px;font-size:0.78rem;overflow-x:auto;margin:6px 0 0;">Chưa có thông tin chẩn đoán.</pre>
        </div>
      </div>
    </details>
  </div>

  <script>
    let currentDemoJobId = null;
    let demoPollTimer = null;
    let currentEngineJobId = null;
    let enginePollTimer = null;
    let engineAvailable = false;
    let currentRemoteJobId = null;
    let remotePollTimer = null;

    const dropzone = document.getElementById("dropzone");
    const fileInput = document.getElementById("fileInput");
    const browseBtn = document.getElementById("browseBtn");
    const validationFeedback = document.getElementById("validationFeedback");
    const previewContainer = document.getElementById("previewContainer");
    const startBtn = document.getElementById("startBtn");
    const startEngineBtn = document.getElementById("startEngineBtn");
    const resumeEngineBtn = document.getElementById("resumeEngineBtn");
    const headerModeBadge = document.getElementById("headerModeBadge");
    const modeNoticeBanner = document.getElementById("modeNoticeBanner");
    const activeModeBadge = document.getElementById("activeModeBadge");
    const statusText = document.getElementById("statusText");
    const exportLinks = document.getElementById("exportLinks");
    const exportHint = document.getElementById("exportHint");

    const c03StartBtn = document.getElementById("c03StartBtn");
    const c03ResumeBtn = document.getElementById("c03ResumeBtn");

    const STATE_LABELS_VI = {
      "VALIDATED": "Hợp lệ",
      "PREPARED": "Đã chuẩn bị",
      "STARTING": "Đang khởi tạo",
      "SUBMITTING": "Đang gửi phiên",
      "QUEUED": "Đang chờ hàng đợi",
      "RUNNING": "Đang chạy",
      "OUTPUT_READY": "Đã có kết quả",
      "PARTIAL": "Hoàn tất một phần",
      "INTERRUPTED": "Tạm dừng",
      "COMPLETED": "Hoàn tất",
      "FAILED": "Lỗi xử lý",
      "CANCELLED": "Đã hủy",
      "UNKNOWN": "Không xác định",
      "INVALID": "Tệp không hợp lệ"
    };

    const EXPORT_LABELS_VI = {
      "personalized_csv": "Tải Personalized.csv (Cá nhân hóa)",
      "fixed_csv": "Tải Fixed.csv (Cố định)",
      "failed_csv": "Tải Failed.csv (Lỗi xử lý)",
      "combined_csv": "Tải Combined.csv (Tổng hợp CSV)",
      "combined_xlsx": "Tải Combined.xlsx (Tổng hợp Excel)"
    };

    function formatStateHtml(state, remoteState) {
      if (!state) return "—";
      const vi = STATE_LABELS_VI[state] || state;
      const code = remoteState && remoteState !== state ? `${state} / ${remoteState}` : state;
      return `${escapeHtml(vi)}<span class="state-code">${escapeHtml(code)}</span>`;
    }

    function updateAdminDiag(info) {
      const el = document.getElementById("adminDiagLog");
      if (el) el.textContent = JSON.stringify(info, null, 2);
    }

    browseBtn.addEventListener("click", () => fileInput.click());
    fileInput.addEventListener("change", () => { if (fileInput.files.length > 0) handleFile(fileInput.files[0]); });
    dropzone.addEventListener("dragover", (e) => { e.preventDefault(); dropzone.classList.add("dragover"); });
    dropzone.addEventListener("dragleave", () => dropzone.classList.remove("dragover"));
    dropzone.addEventListener("drop", (e) => {
      e.preventDefault(); dropzone.classList.remove("dragover");
      if (e.dataTransfer.files.length > 0) handleFile(e.dataTransfer.files[0]);
    });

    function arrayBufferToBase64(buffer) {
      let binary = "";
      const bytes = new Uint8Array(buffer);
      for (let i = 0; i < bytes.byteLength; i++) binary += String.fromCharCode(bytes[i]);
      return btoa(binary);
    }
    function escapeHtml(s) {
      return String(s).replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;");
    }

    async function loadAdminConfig() {
      const resp = await fetch("/api/config");
      const cfg = await resp.json();
      engineAvailable = Boolean(cfg.engine_available);
      startEngineBtn.classList.toggle("hidden", !engineAvailable);
      const gpuLabel = cfg.gpu_mode === "dual" ? "Đa GPU (2× T4)" : "Đơn GPU (mặc định)";

      if (engineAvailable) {
        headerModeBadge.textContent = "Phân loại bằng AI thật · Có chế độ thử nghiệm";
        headerModeBadge.classList.add("badge-real");
        activeModeBadge.textContent = "Phân loại bằng AI thật (Sẵn sàng)";
        activeModeBadge.classList.add("badge-real");
        modeNoticeBanner.classList.add("notice-real");
        modeNoticeBanner.innerHTML =
          `<strong>Phân loại bằng AI thật đã sẵn sàng:</strong> Nhấn <strong>Phân loại bằng AI thật</strong> để chạy xử lý thật qua hệ thống C05 (${escapeHtml(gpuLabel)}). Nút <strong>Chạy thử nghiệm (Giả lập)</strong> được tách riêng để kiểm thử quy trình mà không gọi AI thật.`;
      } else {
        headerModeBadge.textContent = "Chế độ thử nghiệm";
        activeModeBadge.textContent = "Chế độ thử nghiệm";
        modeNoticeBanner.innerHTML =
          `<strong>Đang ở Chế độ thử nghiệm:</strong> Kết quả chạy thử là dữ liệu giả lập, <strong>không phải suy luận AI thật</strong>. Để bật <strong>Phân loại bằng AI thật</strong>, quản trị viên cần hoàn tất cấu hình phê duyệt một lần (mục Quản trị viên bên dưới).`;
      }

      const badge = document.getElementById("adminBadge");
      const note = document.getElementById("adminNote");
      if (cfg.production_authorized) {
        badge.textContent = `Đã cấp quyền AI thật (C05 · ${gpuLabel})`;
        note.textContent = `Quản trị viên đã cấu hình phê duyệt nhà cung cấp, dữ liệu và danh sách tên miền media (${cfg.media_hosts_count} host). Nhân viên không cần nhập mã phê duyệt hay token khi chạy.`;
        c03StartBtn.disabled = false;
      } else if (cfg.remote_configured) {
        badge.textContent = "Đã cấp quyền kiểm thử C03";
        note.textContent = "Đã cấu hình quyền kiểm thử kỹ thuật C03 (24 dòng tổng hợp). Để bật Phân loại bằng AI thật (C05), quản trị viên cần bổ sung data_approval và media_hosts trong admin_config.json.";
        c03StartBtn.disabled = false;
      } else {
        badge.textContent = "Cần quản trị viên cấu hình";
        note.textContent = "Quản trị viên cần cấu hình một lần tệp runtime/local_ui/admin_config.json (kaggle_owner, written_approval, provider_permitted=true, data_approval, media_hosts) trước khi chạy thật.";
        c03StartBtn.disabled = true;
      }
    }
    loadAdminConfig();
    loadRecoveredJobs();

    async function loadRecoveredJobs() {
      const resp = await fetch("/api/engine/jobs");
      if (!resp.ok) return;
      const data = await resp.json();
      const jobs = data.jobs || [];
      const box = document.getElementById("recoveredJobsBox");
      const list = document.getElementById("recoveredJobsList");
      if (!jobs.length) { box.classList.add("hidden"); return; }
      box.classList.remove("hidden");
      let html = "<table><thead><tr><th>Tệp</th><th>Mã phiên</th><th>Trạng thái</th><th>Tiến độ</th><th>Thao tác</th></tr></thead><tbody>";
      jobs.forEach((j) => {
        const prog = j.processed === null ? `Chờ xác minh / ${j.row_count || "?"}` : `${j.processed} / ${j.row_count}`;
        const canMonitor = ["STARTING", "RUNNING", "UNKNOWN"].includes(j.state);
        const canResume = j.state === "INTERRUPTED";
        html += `<tr>
          <td>${escapeHtml(j.filename)}</td>
          <td><code>${escapeHtml(j.job_id)}</code></td>
          <td>${escapeHtml(formatStateVi(j.state, j.remote_state))}</td>
          <td>${escapeHtml(prog)}</td>
          <td>
            <button type="button" class="btn btn-secondary" style="padding:4px 8px;font-size:0.8rem;" onclick="reopenRecoveredJob('${escapeHtml(j.job_id)}', ${canMonitor})">${canMonitor ? "Theo dõi" : "Mở lại"}</button>
            ${canResume ? `<button type="button" class="btn btn-primary" style="padding:4px 8px;font-size:0.8rem;" onclick="resumeRecoveredJob('${escapeHtml(j.job_id)}')">Tiếp tục</button>` : ""}
          </td>
        </tr>`;
      });
      html += "</tbody></table>";
      list.innerHTML = html;
    }

    window.reopenRecoveredJob = async function(jobId, startMonitor) {
      currentEngineJobId = jobId;
      activeModeBadge.textContent = "Phân loại bằng AI thật";
      activeModeBadge.classList.add("badge-real");
      const url = startMonitor ? `/api/engine/monitor/${encodeURIComponent(jobId)}` : `/api/engine/job/${encodeURIComponent(jobId)}`;
      const resp = await fetch(url, startMonitor ? { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" } : {});
      if (!resp.ok) return;
      const d = await resp.json();
      updateDemoMetrics(d);
      resumeEngineBtn.classList.toggle("hidden", d.state !== "INTERRUPTED");
      if (startMonitor && !enginePollTimer) {
        statusText.textContent = "Đang tiếp tục theo dõi phiên đã lưu...";
        enginePollTimer = setInterval(async () => {
          const r = await fetch(`/api/engine/job/${encodeURIComponent(currentEngineJobId)}`);
          const st = await r.json();
          updateDemoMetrics(st);
          resumeEngineBtn.classList.toggle("hidden", st.state !== "INTERRUPTED");
          if (["COMPLETED", "FAILED", "INTERRUPTED", "UNKNOWN"].includes(st.state)) {
            clearInterval(enginePollTimer); enginePollTimer = null;
            loadRecoveredJobs();
          }
        }, 500);
      }
    };

    window.resumeRecoveredJob = async function(jobId) {
      currentEngineJobId = jobId;
      resumeEngineBtn.click();
    };

    async function handleFile(file) {
      if (demoPollTimer) { clearInterval(demoPollTimer); demoPollTimer = null; }
      if (enginePollTimer) { clearInterval(enginePollTimer); enginePollTimer = null; }
      validationFeedback.innerHTML = "";
      previewContainer.innerHTML = "";
      exportLinks.innerHTML = "";
      exportHint.textContent = "Các tệp kết quả sẽ hiển thị tại đây sau khi phân loại hoàn tất (đã bảo vệ chống công thức độc hại trong bảng tính).";
      startBtn.disabled = true;
      startEngineBtn.disabled = true;

      const buf = await file.arrayBuffer();
      const resp = await fetch("/api/validate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ filename: file.name, content_b64: arrayBufferToBase64(buf) })
      });
      const data = await resp.json();
      if (!resp.ok) {
        currentDemoJobId = null;
        validationFeedback.innerHTML = `<div class="error-box"><strong>Tệp không hợp lệ:</strong> ${escapeHtml(data.error)}</div>`;
        statusText.textContent = "Vui lòng kiểm tra lại tệp đầu vào và thử lại.";
        document.getElementById("mState").textContent = formatStateVi("INVALID");
        return;
      }
      currentDemoJobId = data.job_id;
      validationFeedback.innerHTML = `<div class="ok-box"><strong>Tệp hợp lệ:</strong> ${escapeHtml(data.filename)} (${escapeHtml(data.format)}) — Đã sẵn sàng <strong>${data.row_count} sản phẩm</strong>.</div>`;
      renderPreview(data.preview_rows, data.selection?.source_data_rows);
      updateDemoMetrics(data);
      startBtn.disabled = false;
      if (engineAvailable) startEngineBtn.disabled = false;
      statusText.textContent = engineAvailable
        ? `Sẵn sàng Phân loại bằng AI thật hoặc Chạy thử nghiệm trên ${data.row_count} sản phẩm.`
        : `Sẵn sàng Chạy thử nghiệm (giả lập) trên ${data.row_count} sản phẩm.`;
    }

    function renderPreview(rows, sourceRows) {
      if (!rows || !rows.length) return;
      const rowHeading = sourceRows ? "Dòng dữ liệu nguồn" : "Thứ tự bản ghi";
      let html = `<table><thead><tr><th>${rowHeading}</th><th>Nhà cung cấp (provider)</th><th>Tiêu đề (title)</th><th>Loại SP (product_type)</th><th>Kích thước (size)</th></tr></thead><tbody>`;
      rows.forEach((r, i) => {
        html += `<tr><td>${escapeHtml(sourceRows?.[i] ?? (i + 1))}</td><td>${escapeHtml(r.provider)}</td><td>${escapeHtml(r.title)}</td><td>${escapeHtml(r.product_type)}</td><td>${escapeHtml(r.size)}</td></tr>`;
      });
      html += "</tbody></table>";
      previewContainer.innerHTML = html;
    }

    function formatStateVi(state, remoteState) {
      if (!state) return "—";
      const vi = STATE_LABELS_VI[state] || state;
      const code = remoteState && remoteState !== state ? `${state} / ${remoteState}` : state;
      return `${vi} (${code})`;
    }

    function updateDemoMetrics(data) {
      const mode = data.mode || "demo";
      document.getElementById("mState").innerHTML = formatStateHtml(data.state, data.remote_state);
      document.getElementById("mElapsed").textContent = `${Number(data.elapsed_seconds).toFixed(1)}s`;
      document.getElementById("mPer").textContent = data.counts.PER === null ? "—" : data.counts.PER;
      document.getElementById("mFix").textContent = data.counts.FIX === null ? "—" : data.counts.FIX;
      document.getElementById("mFail").textContent = data.counts.failed === null ? "—" : data.counts.failed;
      const proc = data.processed === null
        ? "Chưa có số dòng xác minh (chờ kết quả từ hệ thống từ xa)"
        : `${data.processed} / ${data.row_count} sản phẩm đã xác minh`;
      document.getElementById("progressNote").textContent = `Tiến độ: ${proc} · ${data.mode_notice}`;
      const errBox = document.getElementById("engineErrorBox");
      if (errBox) {
        const msg = data.user_message_vi || data.error_message || "";
        errBox.innerHTML = msg ? `<div class="error-box">${escapeHtml(msg)}</div>` : "";
      }
      if (mode === "v2_engine") {
        updateAdminDiag({
          job_id: data.job_id,
          state: data.state,
          remote_state: data.remote_state,
          attempt: data.attempt,
          remote_ref: data.remote_ref,
          devices: data.devices,
          processed: data.processed,
          row_count: data.row_count,
          raw_error: data.error_message || null
        });
      }
      if (data.export_ready) {
        exportHint.textContent = mode === "v2_engine"
          ? "Kết quả phân loại bằng AI thật đã sẵn sàng (CSV UTF-8 BOM & XLSX, đã bảo vệ chống công thức độc hại):"
          : "Kết quả Chế độ thử nghiệm đã sẵn sàng (dữ liệu giả lập — không phải AI thật):";
        exportLinks.innerHTML = Object.entries(data.export_files).map(([key, name]) =>
          `<a class="btn btn-secondary" href="/api/export/${encodeURIComponent(mode)}/${encodeURIComponent(data.job_id)}/${encodeURIComponent(key)}" download="${escapeHtml(name)}">${escapeHtml(EXPORT_LABELS_VI[key] || ("Tải " + name))}</a>`
        ).join("");
      }
    }

    startEngineBtn.addEventListener("click", async () => {
      if (!currentDemoJobId) return;
      startEngineBtn.disabled = true;
      startBtn.disabled = true;
      activeModeBadge.textContent = "Phân loại bằng AI thật";
      activeModeBadge.classList.add("badge-real");
      statusText.textContent = "Đang khởi chạy Phân loại bằng AI thật...";
      const resp = await fetch("/api/engine/start", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ upload_job_id: currentDemoJobId })
      });
      const data = await resp.json();
      if (!resp.ok) {
        statusText.textContent = data.user_message_vi || data.error || "Chưa thể khởi chạy hệ thống AI thật.";
        updateAdminDiag({ raw_error: data.error || null });
        startBtn.disabled = false;
        if (engineAvailable) startEngineBtn.disabled = false;
        return;
      }
      currentEngineJobId = data.job_id;
      updateDemoMetrics(data);
      loadRecoveredJobs();
      enginePollTimer = setInterval(async () => {
        const r = await fetch(`/api/engine/job/${encodeURIComponent(currentEngineJobId)}`);
        const d = await r.json();
        updateDemoMetrics(d);
        resumeEngineBtn.classList.toggle("hidden", d.state !== "INTERRUPTED");
        if (["COMPLETED", "FAILED", "INTERRUPTED", "UNKNOWN"].includes(d.state)) {
          clearInterval(enginePollTimer); enginePollTimer = null;
          startEngineBtn.disabled = false;
          startBtn.disabled = false;
          loadRecoveredJobs();
          statusText.textContent = d.state === "COMPLETED"
            ? `Hoàn tất Phân loại bằng AI thật trong ${Number(d.elapsed_seconds).toFixed(2)}s.`
            : d.state === "INTERRUPTED"
              ? `Phiên tạm dừng với kết quả một phần đã xác minh (${d.processed}/${d.row_count}). Nhấn Tiếp tục phiên để chạy phần còn lại.`
              : d.state === "UNKNOWN"
                ? `Trạng thái không xác định (UNKNOWN). Không gửi lại phiên mới; hãy nhấn Theo dõi để kiểm tra phiên cũ.`
                : `Lỗi xử lý: ${d.user_message_vi || d.error_message || "Lỗi hệ thống"}`;
        }
      }, 500);
    });

    resumeEngineBtn.addEventListener("click", async () => {
      if (!currentEngineJobId) return;
      resumeEngineBtn.classList.add("hidden");
      startEngineBtn.disabled = true;
      statusText.textContent = "Đang tiếp tục phân loại từ checkpoint đã xác minh...";
      const resp = await fetch(`/api/engine/resume/${encodeURIComponent(currentEngineJobId)}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({})
      });
      if (!resp.ok) {
        const err = await resp.json();
        statusText.textContent = err.user_message_vi || err.error || "Không thể tiếp tục phiên.";
        updateAdminDiag({ job_id: currentEngineJobId, raw_error: err.error || null });
        if (engineAvailable) startEngineBtn.disabled = false;
        return;
      }
      updateDemoMetrics(await resp.json());
      if (!enginePollTimer) {
        enginePollTimer = setInterval(async () => {
          const r = await fetch(`/api/engine/job/${encodeURIComponent(currentEngineJobId)}`);
          const d = await r.json();
          updateDemoMetrics(d);
          resumeEngineBtn.classList.toggle("hidden", d.state !== "INTERRUPTED");
          if (["COMPLETED", "FAILED", "INTERRUPTED", "UNKNOWN"].includes(d.state)) {
            clearInterval(enginePollTimer); enginePollTimer = null;
            startEngineBtn.disabled = false;
            startBtn.disabled = false;
            loadRecoveredJobs();
          }
        }, 500);
      }
    });

    startBtn.addEventListener("click", async () => {
      if (!currentDemoJobId) return;
      startBtn.disabled = true;
      activeModeBadge.textContent = "Chế độ thử nghiệm";
      activeModeBadge.classList.remove("badge-real");
      statusText.textContent = "Đang chạy thử nghiệm (dữ liệu giả lập)...";
      const resp = await fetch("/api/start-demo", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ job_id: currentDemoJobId })
      });
      updateDemoMetrics(await resp.json());
      demoPollTimer = setInterval(async () => {
        const r = await fetch(`/api/job/${encodeURIComponent(currentDemoJobId)}`);
        const d = await r.json();
        updateDemoMetrics(d);
        if (d.state === "COMPLETED" || d.state === "FAILED") {
          clearInterval(demoPollTimer); demoPollTimer = null;
          startBtn.disabled = false;
          statusText.textContent = d.state === "COMPLETED"
            ? `Hoàn tất Chế độ thử nghiệm trong ${Number(d.elapsed_seconds).toFixed(2)}s (kết quả giả lập).`
            : `Lỗi xử lý: ${d.error_message}`;
        }
      }, 200);
    });

    function updateRemoteMetrics(data) {
      document.getElementById("c03Metrics").classList.remove("hidden");
      document.getElementById("rState").textContent = formatStateVi(data.state);
      document.getElementById("rElapsed").textContent = `${Number(data.elapsed_seconds).toFixed(1)}s`;
      document.getElementById("rPer").textContent = data.counts.PER === null ? "—" : data.counts.PER;
      document.getElementById("rFix").textContent = data.counts.FIX === null ? "—" : data.counts.FIX;
      document.getElementById("rFail").textContent = data.counts.failed === null ? "—" : data.counts.failed;
      const procText = data.processed === null ? "Đang chờ artifact xác minh" : `Đã xử lý ${data.processed} / ${data.row_count}`;
      document.getElementById("c03ProgressNote").textContent = `Lượt ${data.attempt} · ${procText}`;
      document.getElementById("c03ErrorBox").innerHTML = data.error_message
        ? `<div class="error-box">${escapeHtml(data.error_message)}</div>` : "";
      c03ResumeBtn.classList.toggle("hidden", data.state !== "PARTIAL");
      if (data.export_ready) {
        document.getElementById("c03ExportLinks").innerHTML = Object.entries(data.export_files).map(([key, name]) =>
          `<a class="btn btn-secondary" href="/api/export/c03_remote/${encodeURIComponent(data.job_id)}/${encodeURIComponent(key)}" download="${escapeHtml(name)}">${escapeHtml(EXPORT_LABELS_VI[key] || ("Tải " + name))}</a>`
        ).join("");
      }
    }

    async function pollRemoteJob() {
      if (!currentRemoteJobId) return;
      const resp = await fetch(`/api/remote/job/${encodeURIComponent(currentRemoteJobId)}`);
      const d = await resp.json();
      updateRemoteMetrics(d);
      if (["COMPLETED", "FAILED", "CANCELLED"].includes(d.state) || d.error_message) {
        clearInterval(remotePollTimer); remotePollTimer = null;
        c03StartBtn.disabled = false;
        document.getElementById("c03StatusText").textContent = `Phiên C03 kết thúc: ${formatStateVi(d.state)}`;
      }
    }

    c03StartBtn.addEventListener("click", async () => {
      c03StartBtn.disabled = true;
      document.getElementById("c03StatusText").textContent = "Đang gửi phiên kiểm thử C03...";
      const resp = await fetch("/api/remote/start-synthetic", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({})
      });
      const data = await resp.json();
      if (!resp.ok) {
        document.getElementById("c03ErrorBox").innerHTML = `<div class="error-box">${escapeHtml(data.error)}</div>`;
        c03StartBtn.disabled = false;
        return;
      }
      currentRemoteJobId = data.job_id;
      updateRemoteMetrics(data);
      remotePollTimer = setInterval(pollRemoteJob, 1000);
    });

    c03ResumeBtn.addEventListener("click", async () => {
      if (!currentRemoteJobId) return;
      c03ResumeBtn.classList.add("hidden");
      const resp = await fetch(`/api/remote/resume/${encodeURIComponent(currentRemoteJobId)}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({})
      });
      if (resp.ok) {
        updateRemoteMetrics(await resp.json());
        if (!remotePollTimer) remotePollTimer = setInterval(pollRemoteJob, 1000);
      }
    });
  </script>
</body>
</html>
"""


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
            if host_hdr and not _is_loopback_netloc(host_hdr):
                self._send_json(HTTPStatus.FORBIDDEN, {"error": "Forbidden Host header."})
                return False
            origin_hdr = self.headers.get("Origin")
            if origin_hdr is not None and not _is_loopback_origin(origin_hdr):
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
                self._send_json(
                    HTTPStatus.OK,
                    app.admin_config.public_summary(engine_available=app._classification_engine is not None),
                )
                return

            if path == "/api/engine/jobs":
                self._send_json(HTTPStatus.OK, {"jobs": app.list_engine_jobs()})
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
                    results = [dict(row, **source_trace(selection, row["row_index"])) for row in rows]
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

        def do_POST(self) -> None:
            if not self._validate_local_request():
                return
            path = urlparse(self.path).path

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
                self._send_json(HTTPStatus.OK, job.to_dict())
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

            if path.startswith("/api/engine/monitor/"):
                job_id = path.removeprefix("/api/engine/monitor/")
                try:
                    body = self._read_json_body()
                    managed = app.monitor_engine_job(job_id, auto_resume=body.get("auto_resume"))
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

    return ThreadingHTTPServer((host, port), Handler)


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
    args = parser.parse_args(argv)

    admin_cfg = AdminRemoteConfig.load(args.admin_config)
    c05_engine = build_c05_engine_if_authorized(admin_cfg, args.work_dir)
    app = LocalUIApp(
        args.work_dir,
        admin_config=admin_cfg,
        classification_engine=c05_engine,
        engine_poll_interval=admin_cfg.poll_interval_seconds,
    )
    server = create_server(app, host=args.host, port=args.port)
    mode_label = "C05 Production Ready + Demo" if c05_engine is not None else "Demo Mode (Admin C05 config required for real runs)"
    print(f"Product Classifier V2 Local UI [{mode_label}] running at http://{args.host}:{args.port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
