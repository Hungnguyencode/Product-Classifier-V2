"""Run an authorized C05 attempt without a Kaggle runtime."""

import argparse
import json
import re
from pathlib import Path

from . import production_worker
from .config import SOURCE_FIELDS
from .engine_v2 import _lease
from .production import INPUT_LIMIT, ProductionConfig, _worker_files
from .production_artifacts import ARTIFACT_LIMIT, SCOPE, publish
from .production_media import approved_target
from .production_recovery import is_public_https
from .remote_artifacts import json_bytes, sha256

TARGET = "standalone_linux"


def validate_attempt(job, data, admin, *, target=TARGET):
    if not isinstance(job, dict):
        raise ValueError("Expected a C05 attempt object")
    if (not admin.is_authorized() or admin.qwen_devices != (0,)
            or job.get("owner") != admin.kaggle_owner or job.get("media_hosts") != list(admin.media_hosts)
            or job.get("qwen_devices") != [0] or job.get("max_seconds") != admin.max_seconds):
        raise ValueError("Standalone attempt requires matching approved admin scope and CUDA:0")
    if (job.get("execution_target") != target or job.get("remote_ref") is not None
            or job.get("remote_version") is not None or job.get("scope") != SCOPE
            or type(job.get("schema_version")) is not int or job["schema_version"] != 1
            or not isinstance(job.get("job_id"), str) or not re.fullmatch(r"[0-9a-f]{16}", job["job_id"])
            or type(job.get("attempt")) is not int or job["attempt"] < 1):
        raise ValueError("Expected a standalone C05 attempt without a provider reference")
    if (len(data) > INPUT_LIMIT or sha256(data) != job.get("input_sha256")
            or sha256(json_bytes(_worker_files())) != job.get("bundle_sha256")):
        raise ValueError("Input snapshot or installed C05 worker fingerprint does not match")
    rows = json.loads(data)["rows"]
    if (not isinstance(rows, list) or not rows or type(job.get("row_count")) is not int
            or len(rows) != job["row_count"]):
        raise ValueError("Input rows do not match the attempt")
    auto_fallback = job.get("media_policy") == "auto_https_fallback"
    # Public HTTPS policy: every URL is checked per request by the transport and a refused one fails only its row.
    public = is_public_https(admin.media_hosts)
    for row in rows:
        if (not isinstance(row, dict) or row.keys() != set(SOURCE_FIELDS)
                or any(not isinstance(value, str) for value in row.values())):
            raise ValueError("Expected six validated source fields per row")
        if not auto_fallback and not public:
            for item in row["designs"].split("|") + [row["thumbnail"]]:
                if item.strip():
                    approved_target(item.strip(), admin.media_hosts)
    maximum = job["max_rows"]
    if maximum is not None and (type(maximum) is not int or not 1 <= maximum <= len(rows)):
        raise ValueError("Invalid row budget")
    parent = job.get("resume_from")
    if job["attempt"] == 1 and parent is None:
        if job.get("resume_runtime") is not None:
            raise ValueError("Initial attempt cannot have a resume runtime")
    elif (not isinstance(parent, dict) or type(parent.get("attempt")) is not int
          or not 1 <= parent["attempt"] < job["attempt"] or not isinstance(parent.get("runtime"), dict)
          or not parent["runtime"] or job.get("resume_runtime") != parent["runtime"]):
        raise ValueError("Resume requires a verified prior attempt and matching runtime")


def bounded_read(path, limit):
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError("Attempt input exceeds the permitted size")
    return data


def launch(args):
    output = args.output.resolve()
    if output.suffix != ".zip" or not output.parent.is_dir():
        raise ValueError("Choose a fresh .zip output in an existing private directory")
    job = json.loads(bounded_read(args.job, INPUT_LIMIT))
    data = bounded_read(args.input, INPUT_LIMIT)
    validate_attempt(job, data, ProductionConfig.load(args.admin))
    # The C05 ZIP publisher uses an adjacent .tmp before atomically replacing the output.
    lock = _lease(output.with_name(f".{output.stem}.c05.lock"))
    if lock is None:
        raise ValueError("Another launcher is writing this output")
    with lock:
        if output.exists() or output.with_suffix(".tmp").exists():
            raise ValueError("Choose a fresh .zip output in an existing private directory")
        return run_attempt(args, output, job, data)


def run_attempt(args, output, job, data, *, verify_hf_cache=False):
    work = args.work_dir.resolve()
    work.mkdir()
    try:
        seed = bounded_read(args.checkpoint, ARTIFACT_LIMIT) if args.checkpoint else b""
        options = {"helper_cache": args.helper_cache.resolve()} if args.helper_cache else {}
        if verify_hf_cache:
            options["verify_hf_cache"] = True
        production_worker.run(work, output, job, data, seed, **options)
    except Exception as exc:
        publish(output, job, error_type=type(exc).__name__)
        print(f"C05 attempt {job['attempt']} FAILED ({type(exc).__name__}).")
        return 1
    print(f"C05 attempt {job['attempt']} published its result ZIP.")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("job", "input", "admin", "work-dir", "output"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    parser.add_argument("--checkpoint", type=Path)
    parser.add_argument("--helper-cache", type=Path)
    try:
        return launch(parser.parse_args(argv))
    except (OSError, ValueError, TypeError, KeyError) as exc:
        parser.exit(2, f"Invalid standalone attempt ({type(exc).__name__}). Check paths, job and admin scope.\n")


if __name__ == "__main__":
    raise SystemExit(main())
