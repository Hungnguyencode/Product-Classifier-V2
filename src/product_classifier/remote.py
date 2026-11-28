"""C03 local workbench and official Kaggle CLI adapter."""

import argparse
import base64
import json
import re
import subprocess
import tempfile
import zlib
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from uuid import uuid4
from zipfile import BadZipFile

from .config import V1Config
from .remote_artifacts import LIMIT, RESULT_FILE, json_bytes, read_result, sha256

TERMINAL = {"OUTPUT_READY", "PARTIAL", "COMPLETED", "FAILED", "CANCELLED"}
PROVIDER_STATES = {
    "queued": "QUEUED", "pending": "QUEUED", "running": "RUNNING",
    "complete": "OUTPUT_READY", "completed": "OUTPUT_READY",
    "error": "FAILED", "failed": "FAILED",
    "cancelacknowledged": "CANCELLED", "cancelled": "CANCELLED", "canceled": "CANCELLED",
}
SLUG = r"[a-z0-9][a-z0-9_-]{1,49}"


class RemoteError(RuntimeError):
    pass


def _save(path, value):
    pending = path.with_suffix(".tmp")
    pending.write_bytes(json_bytes(value))
    pending.replace(path)


def _prepare(job_dir, owner, scope, row_count, input_hash, *, snapshot=b"", files=None, **details):
    if not isinstance(owner, str) or not re.fullmatch(SLUG, owner):
        raise ValueError("Invalid Kaggle owner slug")
    if files is None:
        from verification.c03.bundle import source_bundle

        files = source_bundle()
    job_dir = Path(job_dir)
    bundle = json_bytes(files)
    job_dir.mkdir(parents=True, exist_ok=True)
    if any(job_dir.iterdir()):
        raise RemoteError("Choose an empty job directory")
    job = {
        "schema_version": 1, "job_id": uuid4().hex[:16], "owner": owner, "scope": scope, "row_count": row_count,
        "state": "PREPARED", "attempt": 0, "remote_ref": None, "remote_version": None, "result": None,
        "input_sha256": input_hash, "bundle_sha256": sha256(bundle), "created_at": datetime.now(timezone.utc).isoformat(),
        **details,
    }
    (job_dir / "bundle.json").write_bytes(bundle)
    (job_dir / "input.json").write_bytes(snapshot)
    _save(job_dir / "job.json", job)
    return job


def prepare_synthetic(job_dir, owner):
    """Freeze the reviewed 24-row synthetic corpus without contacting Kaggle."""
    from verification.g1b.corpus import synthetic_snapshot

    with tempfile.TemporaryDirectory(prefix="c03-synthetic-") as folder:
        _, rows, assets, _ = synthetic_snapshot(folder)
    snapshot = json_bytes({
        "rows": rows,
        "assets": {name: {"base64": base64.b64encode(data).decode("ascii"), "content_type": mime}
                   for name, (data, mime) in assets.items()},
    })
    return _prepare(job_dir, owner, "synthetic", len(rows), sha256(snapshot), snapshot=snapshot)


def prepare_verification(job_dir, owner, dataset, manifest_path, snapshot_sha256, row_count, data_approval):
    """Reference an already approved and privately attached G1b snapshot."""
    reference = dataset.split("/")
    path = PurePosixPath(manifest_path)
    if (len(reference) != 2 or any(not re.fullmatch(SLUG, part) for part in reference)
            or path.is_absolute() or ".." in path.parts or not path.parts or "\\" in manifest_path
            or ":" in manifest_path or not re.fullmatch(r"[0-9a-f]{64}", snapshot_sha256)
            or type(row_count) is not int or not 20 <= row_count <= 30 or not data_approval.strip()):
        raise ValueError("Invalid private snapshot reference, hash, row count or data approval")
    return _prepare(job_dir, owner, "authorized_verification", row_count, snapshot_sha256,
                    dataset=dataset, manifest_path=path.as_posix(), data_approval=data_approval)


def kaggle_cli(*args):
    """Inherit official CLI authentication without capturing secrets in errors."""
    try:
        response = subprocess.run(["kaggle", *args], check=True, capture_output=True, text=True,
                                  encoding="utf-8", errors="replace", timeout=120)
    except FileNotFoundError:
        raise RemoteError("Install the official Kaggle CLI and configure account access externally") from None
    except (OSError, subprocess.SubprocessError):
        raise RemoteError("Kaggle CLI request failed or timed out. Check account access and provider status") from None
    return response.stdout


def _script_source(files, job, input_data, checkpoint, *, sqlite_checkpoint=False):
    payload = json_bytes({
        "files": files, "job": job, "input": input_data.decode("utf-8"),
        "checkpoint": base64.b64encode(checkpoint).decode("ascii") if sqlite_checkpoint else checkpoint.decode("utf-8"),
    })
    seed = ('(work / "resume.sqlite3").write_bytes(base64.b64decode(payload["checkpoint"], validate=True))'
            if sqlite_checkpoint else '(work / "resume.jsonl").write_bytes(payload["checkpoint"].encode("utf-8"))')
    entry = "c05_worker.py" if sqlite_checkpoint else "c03_worker.py"
    packed = base64.b64encode(zlib.compress(payload)).decode("ascii")
    return f"""import base64
import json
import subprocess
import sys
import tempfile
import zlib
from pathlib import Path

payload = json.loads(zlib.decompress(base64.b64decode({packed!r})))
with tempfile.TemporaryDirectory(prefix="pc-c03-") as folder:
    work = Path(folder)
    for name, text in payload["files"].items():
        path = work / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8"))
    (work / "job.json").write_text(json.dumps(payload["job"]), encoding="utf-8")
    (work / "input.json").write_bytes(payload["input"].encode("utf-8"))
    {seed}
    subprocess.run([sys.executable, {entry!r}], cwd=work, check=True)
"""


class KaggleBackend:
    def __init__(self, job_dir, *, cli=kaggle_cli):
        self.root = Path(job_dir).resolve()
        self.cli = cli

    def status(self):
        return json.loads((self.root / "job.json").read_bytes())

    def _save(self, job):
        _save(self.root / "job.json", job)
        return job

    def _script(self, files, job, data, checkpoint):
        return _script_source(files, job, data, checkpoint)

    def _input(self, job):
        data = (self.root / "input.json").read_bytes()
        if job["scope"] == "synthetic":
            if sha256(data) != job["input_sha256"]:
                raise RemoteError("Frozen synthetic input has changed")
        elif data:
            raise RemoteError("Verification jobs may contain only private dataset references")
        return data

    def submit(self, *, approval, provider_permitted, max_rows=None, max_seconds=1800):
        job = self.status()
        if job["state"] != "PREPARED":
            raise RemoteError("This job already has an attempt. Poll or resume it")
        return self._start(job, approval, provider_permitted, max_rows, max_seconds)

    def resume(self, *, approval, provider_permitted, max_rows=None, max_seconds=1800):
        job = self.status()
        if job["state"] != "PARTIAL" or job["scope"] != "synthetic":
            raise RemoteError("Resume requires a verified synthetic PARTIAL result")
        summary, checkpoint = self._read(self.root / f"result-a{job['attempt']}.zip", job)
        if summary["outcome"] != "PARTIAL":
            raise RemoteError("Previous artifact is not partial")
        runtime = summary["runtime"]
        return self._start(job, approval, provider_permitted, max_rows, max_seconds, checkpoint,
                           resume_platform=runtime["platform"], resume_packages=runtime["packages"])

    def _start(self, job, approval, provider_permitted, max_rows, max_seconds, checkpoint=b"", **resume):
        if not approval or not approval.strip() or provider_permitted is not True:
            raise RemoteError("Submission requires written approval and confirmed provider permission")
        if (max_rows is not None and (type(max_rows) is not int or not 1 <= max_rows <= job["row_count"]
                                      or job["scope"] not in ("synthetic", "classification_v2"))
                or type(max_seconds) is not int or not 1 <= max_seconds <= 3600):
            raise ValueError("Invalid attempt budget")
        bundle = (self.root / "bundle.json").read_bytes()
        if sha256(bundle) != job["bundle_sha256"]:
            raise RemoteError("Runtime source bundle changed after preparation")
        data = self._input(job)
        attempt = job["attempt"] + 1
        slug = f"pc-c03-{job['job_id']}-a{attempt}"
        remote_ref = f"{job['owner']}/{slug}"
        job.update(attempt=attempt, remote_ref=remote_ref, remote_version=None, result=None, state="SUBMITTING")
        job["resume_checkpoint"] = {"bytes": len(checkpoint), "sha256": sha256(checkpoint)} if checkpoint else None
        specs = dict(job, max_rows=max_rows, max_seconds=max_seconds, **resume)
        metadata = {
            "id": remote_ref, "title": slug, "code_file": "run.py", "language": "python", "kernel_type": "script",
            "is_private": True, "enable_gpu": True, "enable_internet": True, "enable_tpu": False,
            "machine_shape": "NvidiaTeslaT4",
            "dataset_sources": [job["dataset"]] if job["scope"] == "authorized_verification" else [],
            "competition_sources": [], "kernel_sources": [], "model_sources": [],
        }
        with tempfile.TemporaryDirectory(prefix="c03-push-", dir=self.root) as folder:
            folder = Path(folder)
            (folder / "kernel-metadata.json").write_bytes(json_bytes(metadata))
            (folder / "run.py").write_text(self._script(json.loads(bundle), specs, data, checkpoint), encoding="utf-8")
            # Persist the unique ref before crossing the network. Never retry a push implicitly.
            self._save(job)
            response = self.cli("kernels", "push", "-p", str(folder), "--accelerator", "NvidiaTeslaT4",
                                "--timeout", str(max_seconds + 1800))
        receipt = re.search(r"^Kernel version(?: (\d+))? successfully pushed\.", response, re.M)
        if receipt is None:
            raise RemoteError("Push confirmation was unavailable. Poll the existing ref before taking further action")
        job.update(state="QUEUED", remote_version=int(receipt[1]) if receipt[1] else None)
        return self._save(job)

    @staticmethod
    def _versioned_ref(job):
        return f"{job['remote_ref']}/{job['remote_version']}" if job["remote_version"] else job["remote_ref"]

    def poll(self):
        job = self.status()
        if job["state"] == "PREPARED" or job["state"] in TERMINAL:
            return job
        ref = self._versioned_ref(job)
        try:
            output = self.cli("kernels", "status", ref)
        except RemoteError:
            return dict(job, state="UNKNOWN", last_known_state=job["state"])
        match = re.search(r'^' + re.escape(ref) + r' has status "([A-Za-z_.]+)"\s*$', output, re.M)
        provider_status = match[1].split(".")[-1].replace("_", "").lower() if match else ""
        state = PROVIDER_STATES.get(provider_status)
        if state is None:
            return dict(job, state="UNKNOWN", last_known_state=job["state"])
        if job["state"] == "RUNNING" and state == "QUEUED":
            return job
        job["state"] = state
        return self._save(job)

    def _read(self, path, job):
        try:
            if path.stat().st_size > LIMIT:
                raise ValueError("Oversized ZIP")
            data = self._input(job)
            rows = json.loads(data)["rows"] if job["scope"] == "synthetic" else None
            summary, checkpoint = read_result(path, job, input_rows=rows, run_signature=V1Config().run_signature)
            prefix = job.get("resume_checkpoint")
            if prefix and checkpoint is not None and sha256(checkpoint[:prefix["bytes"]]) != prefix["sha256"]:
                raise ValueError("Resumed output changed prior records")
            return summary, checkpoint
        except (OSError, BadZipFile, ValueError, KeyError, AttributeError, TypeError):
            raise RemoteError("Artifact missing, malformed or inconsistent with this attempt") from None

    def _download_artifact(self, job, payload):
        self.cli("kernels", "output", self._versioned_ref(job), "-p", str(payload.parent),
                 "--file-pattern", r"^c03-result\.zip$")

    def fetch_results(self):
        job = self.status()
        if job["result"] is not None:
            return job
        if job["state"] not in {"OUTPUT_READY", "FAILED", "CANCELLED"}:
            raise RemoteError("Poll until the current Kaggle attempt has ended")
        destination = self.root / f"result-a{job['attempt']}.zip"
        with tempfile.TemporaryDirectory(prefix="c03-fetch-", dir=self.root) as folder:
            payload = Path(folder) / RESULT_FILE
            self._download_artifact(job, payload)
            summary, _ = self._read(payload, job)
            if job["state"] in ("FAILED", "CANCELLED") and summary["outcome"] != "FAILED":
                raise RemoteError("Kaggle terminal status conflicts with artifact outcome")
            payload.replace(destination)
        if job["state"] == "OUTPUT_READY":
            job["state"] = summary["outcome"]
        job["result"] = dict(summary, archive=str(destination))
        return self._save(job)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    commands = cli.add_subparsers(dest="command", required=True)
    for action in ("prepare", "prepare-verification", "status", "submit", "poll", "fetch", "resume"):
        cmd = commands.add_parser(action)
        cmd.add_argument("job_dir", type=Path)
        if action in ("prepare", "prepare-verification"):
            cmd.add_argument("--owner", required=True)
        if action == "prepare-verification":
            cmd.add_argument("--dataset", required=True)
            cmd.add_argument("--manifest-path", required=True)
            cmd.add_argument("--snapshot-sha256", required=True)
            cmd.add_argument("--row-count", type=int, required=True)
            cmd.add_argument("--data-approval", required=True)
        if action in ("submit", "resume"):
            cmd.add_argument("--approval", required=True)
            cmd.add_argument("--provider-permitted", action="store_true")
            cmd.add_argument("--max-rows", type=int)
            cmd.add_argument("--max-seconds", type=int, default=1800)
    args = vars(cli.parse_args())
    action, root = args.pop("command"), args.pop("job_dir")
    try:
        if action == "prepare":
            job = prepare_synthetic(root, **args)
        elif action == "prepare-verification":
            job = prepare_verification(root, **args)
        else:
            backend = KaggleBackend(root)
            job = backend.fetch_results() if action == "fetch" else getattr(backend, action)(**args)
    except (RemoteError, ValueError, OSError) as error:
        cli.exit(1, f"C03: {error}\n")
    print(json.dumps(job, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
