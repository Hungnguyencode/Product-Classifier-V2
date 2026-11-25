"""Minimal Local Application UI for Product Classifier V2 (Task A03).

Zero-dependency local web server (Python stdlib http.server) reusing
`product_classifier.io` for CSV/XLSX validation and safe export, plus read-only
local status inspection for existing C03 `KaggleBackend` job directories.

Demo Mode Notice:
Until the production classification backend is approved and connected, the
"Start Classification (Demo Mode)" action produces deterministic SYNTHETIC
results clearly labeled as DEMO MODE — never presented as real AI inference.

Launch:
    python -m product_classifier.local_ui
"""

from __future__ import annotations

import argparse
import base64
import json
import mimetypes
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
    InputValidationError,
    LoadedInput,
    ResultValidationError,
    export_results,
    read_products,
)

EXPORT_KEY_TO_FILENAME = {
    "personalized_csv": "Personalized.csv",
    "fixed_csv": "Fixed.csv",
    "failed_csv": "Failed.csv",
    "combined_csv": "Combined.csv",
    "combined_xlsx": "Combined.xlsx",
}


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
        counts = self.counts()
        return {
            "job_id": self.job_id,
            "filename": self.filename,
            "format": self.loaded.format,
            "input_sha256": self.loaded.input_sha256,
            "row_count": len(self.loaded.rows),
            "state": self.state,
            "is_demo": self.is_demo,
            "mode_notice": "DEMO MODE (Synthetic Results) — Not real AI inference.",
            "elapsed_seconds": self.elapsed_seconds(),
            "processed": self.processed,
            "counts": counts,
            "error_message": self.error_message,
            "preview_rows": self.loaded.rows[:5],
            "results_preview": self.results[:10],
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


class LocalUIApp:
    """In-memory job manager for the minimal local UI (single local user)."""

    def __init__(self, work_dir: Path, *, demo_step_delay: float = 0.04) -> None:
        self.work_dir = Path(work_dir)
        self.work_dir.mkdir(parents=True, exist_ok=True)
        self.demo_step_delay = demo_step_delay
        self._lock = threading.Lock()
        self._jobs: dict[str, LocalDemoJob] = {}

    def validate_upload(self, filename: str, raw_bytes: bytes) -> LocalDemoJob:
        safe_name = Path(filename).name
        if not safe_name:
            raise InputValidationError("Filename is empty.")
        job_id = uuid.uuid4().hex[:10]
        job_dir = self.work_dir / f"job_{job_id}"
        job_dir.mkdir(parents=True, exist_ok=True)
        input_path = job_dir / safe_name
        input_path.write_bytes(raw_bytes)

        loaded = read_products(input_path)
        job = LocalDemoJob(job_id=job_id, filename=safe_name, loaded=loaded, job_dir=job_dir)
        with self._lock:
            self._jobs[job_id] = job
        return job

    def get_job(self, job_id: str) -> LocalDemoJob:
        with self._lock:
            if job_id not in self._jobs:
                raise KeyError(f"Unknown job_id: {job_id}")
            return self._jobs[job_id]

    def start_demo_job(self, job_id: str) -> LocalDemoJob:
        job = self.get_job(job_id)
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

        thread = threading.Thread(target=self._run_demo_worker, args=(job,), daemon=True)
        thread.start()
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

            summary = export_results(job.loaded.rows, job.results, job.job_dir / "exports")
            with self._lock:
                job.export_summary = summary
                job.state = "COMPLETED"
                job.finished_at = time.monotonic()
        except Exception as exc:
            with self._lock:
                job.state = "FAILED"
                job.error_message = str(exc)
                job.finished_at = time.monotonic()

    @staticmethod
    def inspect_c03_local_status(job_dir_str: str) -> dict[str, Any]:
        """Read-only local status inspection of an existing C03 KaggleBackend directory (no network)."""
        target = Path(job_dir_str).expanduser()
        if not target.is_dir():
            raise FileNotFoundError(f"C03 job directory not found: {target}")
        from .remote import KaggleBackend

        backend = KaggleBackend(target)
        return backend.status()


INDEX_HTML = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Product Classifier V2 — Local App (Demo Mode)</title>
  <style>
    :root {
      --bg: #f6f8fa;
      --card: #ffffff;
      --border: #d0d7de;
      --text: #1f2328;
      --muted: #656d76;
      --primary: #0969da;
      --primary-hover: #0550ae;
      --per: #1a7f37;
      --fix: #0969da;
      --fail: #cf222e;
      --warn-bg: #fff8c5;
      --warn-border: #d4a72c;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      background: var(--bg);
      color: var(--text);
      line-height: 1.5;
    }
    .container { max-width: 920px; margin: 28px auto; padding: 0 20px 40px; }
    header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 16px; }
    h1 { font-size: 1.45rem; margin: 0; }
    .badge {
      display: inline-block; padding: 4px 10px; border-radius: 999px;
      font-size: 0.78rem; font-weight: 600;
      background: var(--warn-bg); border: 1px solid var(--warn-border); color: #5c4300;
    }
    .notice {
      background: var(--warn-bg); border: 1px solid var(--warn-border);
      border-radius: 8px; padding: 10px 14px; font-size: 0.9rem; margin-bottom: 18px;
    }
    .card {
      background: var(--card); border: 1px solid var(--border);
      border-radius: 10px; padding: 18px 20px; margin-bottom: 16px;
    }
    .card h2 { font-size: 1.05rem; margin: 0 0 12px; }
    .dropzone {
      border: 2px dashed var(--border); border-radius: 8px; padding: 26px;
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
    .btn-secondary:hover { background: #f3f4f6; }
    .metrics { display: grid; grid-template-columns: repeat(5, 1fr); gap: 10px; margin: 14px 0; }
    .metric {
      border: 1px solid var(--border); border-radius: 8px; padding: 10px 12px; text-align: center;
      background: #fafbfc;
    }
    .metric .label { font-size: 0.78rem; color: var(--muted); text-transform: uppercase; }
    .metric .val { font-size: 1.35rem; font-weight: 700; margin-top: 2px; }
    .val.per { color: var(--per); }
    .val.fix { color: var(--fix); }
    .val.fail { color: var(--fail); }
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
    details { margin-top: 12px; }
    summary { cursor: pointer; font-weight: 600; color: var(--muted); }
    input[type="text"] {
      width: 72%; padding: 8px 10px; border: 1px solid var(--border); border-radius: 6px;
      font-size: 0.9rem; margin-right: 8px;
    }
    .hidden { display: none; }
    pre {
      background: #f6f8fa; border: 1px solid var(--border); border-radius: 6px;
      padding: 10px; font-size: 0.8rem; overflow-x: auto;
    }
  </style>
</head>
<body>
  <div class="container">
    <header>
      <h1>Product Classifier V2</h1>
      <span class="badge">DEMO MODE · Synthetic Results</span>
    </header>

    <div class="notice">
      <strong>Demo Mode Notice:</strong> This local interface runs in <strong>synthetic demo mode</strong>
      until the production classification backend is approved and connected. Results shown here are
      simulated for workflow validation and are <strong>not real AI inference</strong>.
    </div>

    <section class="card">
      <h2>1. Select Product File (CSV or XLSX)</h2>
      <div id="dropzone" class="dropzone">
        <p><strong>Drag &amp; drop a CSV or XLSX file here</strong></p>
        <p>Required columns: <code>provider, title, product_type, size, thumbnail, designs</code></p>
        <button id="browseBtn" type="button" class="btn btn-secondary" style="margin-top:8px;">Choose File</button>
        <input id="fileInput" type="file" accept=".csv,.xlsx" class="hidden" />
      </div>
      <div id="validationFeedback"></div>
      <div id="previewContainer"></div>
    </section>

    <section class="card">
      <h2>2. Run Classification (Demo Mode)</h2>
      <div style="display:flex; align-items:center; gap:12px;">
        <button id="startBtn" type="button" class="btn btn-primary" disabled>Start Classification (Demo)</button>
        <span id="statusText" style="color:var(--muted); font-size:0.92rem;">Waiting for valid input file.</span>
      </div>

      <div class="metrics">
        <div class="metric"><div class="label">Status</div><div id="mState" class="val">—</div></div>
        <div class="metric"><div class="label">Elapsed</div><div id="mElapsed" class="val">0.0s</div></div>
        <div class="metric"><div class="label">PER</div><div id="mPer" class="val per">0</div></div>
        <div class="metric"><div class="label">FIX</div><div id="mFix" class="val fix">0</div></div>
        <div class="metric"><div class="label">Failed</div><div id="mFail" class="val fail">0</div></div>
      </div>
      <div id="progressNote" style="font-size:0.86rem; color:var(--muted);"></div>
    </section>

    <section class="card">
      <h2>3. Export Results</h2>
      <p id="exportHint" style="margin:0; color:var(--muted); font-size:0.9rem;">
        Exports will appear here once classification completes (formula-injection safe).
      </p>
      <div id="exportLinks" class="exports"></div>
    </section>

    <details class="card">
      <summary>Inspect Existing C03 Remote Job (Local Snapshot Only — No Network)</summary>
      <div style="margin-top:12px;">
        <p style="font-size:0.86rem; color:var(--muted); margin-top:0;">
          Reads local snapshot from an existing C03 <code>KaggleBackend(job_dir).status()</code> directory.
        </p>
        <input id="c03DirInput" type="text" placeholder="Path to local C03 job directory..." />
        <button id="c03CheckBtn" type="button" class="btn btn-secondary">Read Local Status</button>
        <pre id="c03Output" class="hidden"></pre>
      </div>
    </details>
  </div>

  <script>
    let currentJobId = null;
    let pollTimer = null;

    const dropzone = document.getElementById("dropzone");
    const fileInput = document.getElementById("fileInput");
    const browseBtn = document.getElementById("browseBtn");
    const validationFeedback = document.getElementById("validationFeedback");
    const previewContainer = document.getElementById("previewContainer");
    const startBtn = document.getElementById("startBtn");
    const statusText = document.getElementById("statusText");
    const exportLinks = document.getElementById("exportLinks");
    const exportHint = document.getElementById("exportHint");

    browseBtn.addEventListener("click", () => fileInput.click());
    fileInput.addEventListener("change", () => {
      if (fileInput.files.length > 0) handleFile(fileInput.files[0]);
    });
    dropzone.addEventListener("dragover", (e) => { e.preventDefault(); dropzone.classList.add("dragover"); });
    dropzone.addEventListener("dragleave", () => dropzone.classList.remove("dragover"));
    dropzone.addEventListener("drop", (e) => {
      e.preventDefault();
      dropzone.classList.remove("dragover");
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

    async function handleFile(file) {
      if (pollTimer) { clearInterval(pollTimer); pollTimer = null; }
      validationFeedback.innerHTML = "";
      previewContainer.innerHTML = "";
      exportLinks.innerHTML = "";
      exportHint.textContent = "Exports will appear here once classification completes (formula-injection safe).";
      startBtn.disabled = true;

      const buf = await file.arrayBuffer();
      const resp = await fetch("/api/validate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ filename: file.name, content_b64: arrayBufferToBase64(buf) })
      });
      const data = await resp.json();
      if (!resp.ok) {
        currentJobId = null;
        validationFeedback.innerHTML = `<div class="error-box"><strong>Validation failed:</strong> ${escapeHtml(data.error)}</div>`;
        statusText.textContent = "Fix input file and try again.";
        document.getElementById("mState").textContent = "INVALID";
        return;
      }

      currentJobId = data.job_id;
      validationFeedback.innerHTML = `<div class="ok-box"><strong>Valid input:</strong> ${escapeHtml(data.filename)} (${escapeHtml(data.format)}) — <strong>${data.row_count} products</strong> ready.</div>`;
      renderPreview(data.preview_rows);
      updateMetrics(data);
      startBtn.disabled = false;
      statusText.textContent = `Ready to run synthetic demo on ${data.row_count} products.`;
    }

    function renderPreview(rows) {
      if (!rows || !rows.length) return;
      let html = "<table><thead><tr><th>#</th><th>provider</th><th>title</th><th>product_type</th><th>size</th></tr></thead><tbody>";
      rows.forEach((r, i) => {
        html += `<tr><td>${i}</td><td>${escapeHtml(r.provider)}</td><td>${escapeHtml(r.title)}</td><td>${escapeHtml(r.product_type)}</td><td>${escapeHtml(r.size)}</td></tr>`;
      });
      html += "</tbody></table>";
      previewContainer.innerHTML = html;
    }

    function updateMetrics(data) {
      document.getElementById("mState").textContent = data.state;
      document.getElementById("mElapsed").textContent = `${Number(data.elapsed_seconds).toFixed(1)}s`;
      document.getElementById("mPer").textContent = data.counts.PER;
      document.getElementById("mFix").textContent = data.counts.FIX;
      document.getElementById("mFail").textContent = data.counts.failed;
      document.getElementById("progressNote").textContent =
        `Processed ${data.processed} / ${data.row_count} products · ${data.mode_notice}`;

      if (data.export_ready) {
        exportHint.textContent = "Synthetic demo exports ready (UTF-8 BOM CSV & XLSX, formula-injection protected):";
        exportLinks.innerHTML = Object.entries(data.export_files).map(([key, name]) =>
          `<a class="btn btn-secondary" href="/api/export/${encodeURIComponent(data.job_id)}/${encodeURIComponent(key)}" download="${escapeHtml(name)}">Download ${escapeHtml(name)}</a>`
        ).join("");
      }
    }

    startBtn.addEventListener("click", async () => {
      if (!currentJobId) return;
      startBtn.disabled = true;
      statusText.textContent = "Running synthetic demo classification...";
      const resp = await fetch("/api/start-demo", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ job_id: currentJobId })
      });
      const data = await resp.json();
      updateMetrics(data);
      pollTimer = setInterval(pollJob, 200);
    });

    async function pollJob() {
      if (!currentJobId) return;
      const resp = await fetch(`/api/job/${encodeURIComponent(currentJobId)}`);
      const data = await resp.json();
      updateMetrics(data);
      if (data.state === "COMPLETED" || data.state === "FAILED") {
        clearInterval(pollTimer);
        pollTimer = null;
        startBtn.disabled = false;
        statusText.textContent = data.state === "COMPLETED"
          ? `Completed (Demo Mode) in ${Number(data.elapsed_seconds).toFixed(2)}s.`
          : `Failed: ${data.error_message}`;
      }
    }

    document.getElementById("c03CheckBtn").addEventListener("click", async () => {
      const out = document.getElementById("c03Output");
      const jobDir = document.getElementById("c03DirInput").value.trim();
      if (!jobDir) return;
      const resp = await fetch("/api/c03-status", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ job_dir: jobDir })
      });
      const data = await resp.json();
      out.classList.remove("hidden");
      out.textContent = JSON.stringify(data, null, 2);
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
    """Create a ThreadingHTTPServer bound to `host:port` serving `app`."""

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            return

        def _send_json(self, status: int, payload: dict[str, Any]) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _read_json_body(self) -> dict[str, Any]:
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length) if length > 0 else b"{}"
            return json.loads(raw.decode("utf-8"))

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path

            if path == "/":
                body = INDEX_HTML.encode("utf-8")
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return

            if path.startswith("/api/job/"):
                job_id = path.removeprefix("/api/job/")
                try:
                    job = app.get_job(job_id)
                except KeyError:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": f"Job not found: {job_id}"})
                    return
                self._send_json(HTTPStatus.OK, job.to_dict())
                return

            if path.startswith("/api/export/"):
                parts = path.removeprefix("/api/export/").split("/")
                if len(parts) != 2:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid export path."})
                    return
                job_id, file_key = parts
                try:
                    job = app.get_job(job_id)
                except KeyError:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": f"Job not found: {job_id}"})
                    return
                if job.export_summary is None or file_key not in job.export_summary.files:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": f"Export not available: {file_key}"})
                    return
                file_path = job.export_summary.files[file_key]
                data = file_path.read_bytes()
                ctype = mimetypes.guess_type(file_path.name)[0] or "application/octet-stream"
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Disposition", f'attachment; filename="{file_path.name}"')
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return

            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})

        def do_POST(self) -> None:
            path = urlparse(self.path).path

            if path == "/api/validate":
                try:
                    body = self._read_json_body()
                    filename = str(body.get("filename", ""))
                    raw = base64.b64decode(body.get("content_b64", ""))
                    job = app.validate_upload(filename, raw)
                except (InputValidationError, ValueError, KeyError) as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                    return
                self._send_json(HTTPStatus.OK, job.to_dict())
                return

            if path == "/api/start-demo":
                try:
                    body = self._read_json_body()
                    job = app.start_demo_job(str(body.get("job_id", "")))
                except (KeyError, ResultValidationError) as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                    return
                self._send_json(HTTPStatus.OK, job.to_dict())
                return

            if path == "/api/c03-status":
                try:
                    body = self._read_json_body()
                    snapshot = app.inspect_c03_local_status(str(body.get("job_dir", "")))
                except Exception as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                    return
                self._send_json(HTTPStatus.OK, snapshot)
                return

            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})

    return ThreadingHTTPServer((host, port), Handler)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Product Classifier V2 — Minimal Local UI (Demo Mode)")
    parser.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8501, help="Bind port (default: 8501)")
    parser.add_argument(
        "--work-dir",
        type=Path,
        default=Path("runtime/local_ui"),
        help="Local workspace directory for uploaded inputs and exports",
    )
    args = parser.parse_args(argv)

    app = LocalUIApp(args.work_dir)
    server = create_server(app, host=args.host, port=args.port)
    print(f"Product Classifier V2 Local UI (DEMO MODE) running at http://{args.host}:{args.port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
