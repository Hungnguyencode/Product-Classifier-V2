"""Integrity rules for a C04 SQLite checkpoint transported by C03."""

import json
import math
import re
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from .engine_v2 import ClassificationEngine, EngineConfig
from .remote_artifacts import IDENTITY, counts, json_bytes, sha256
from .runtime_v2 import RuntimeConfig

SCOPE = "classification_v2"
SQLITE = "checkpoint.sqlite3"
ARTIFACT_LIMIT = 32 * 1024 * 1024
EXPORT_KEYS = {"row_index", "status", "classification", "needs_review", "confidence", "reason", "source_used", "errors"}


def engine_config(job, model_dir, *, candidate=None):
    return EngineConfig(
        runtime=RuntimeConfig(str(model_dir), qwen_devices=tuple(job["qwen_devices"])),
        media_revision=job["input_sha256"],
        candidate=candidate,
    )


def _valid_result(row, index):
    if not isinstance(row, dict) or row.keys() != EXPORT_KEYS or type(row["row_index"]) is not int or row["row_index"] != index:
        return False
    status, label, conf = row["status"], row["classification"], row["confidence"]
    valid_class = ((status == "failed" and label is None and conf is None)
                   or (status == "completed" and label in ("PER", "FIX") and type(conf) in (int, float)
                       and 0 <= conf <= 1 and math.isfinite(conf)))
    code = r"[A-Za-z0-9_]{1,64}"
    evidence = row["reason"].split(", ") if isinstance(row["reason"], str) and row["reason"] else []
    return (valid_class and type(row["needs_review"]) is bool and isinstance(row["reason"], str)
            and row["source_used"] in ("design", "thumbnail", "none")
            and isinstance(row["errors"], list)
            and all(isinstance(item, str) and re.fullmatch(code, item) for item in evidence + row["errors"]))


def inspect_checkpoint(path, job, rows, outcome, *, candidate=None):
    """Inspect an isolated read-only snapshot. Return only validated public rows."""
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        schema = set(db.execute("SELECT name, type FROM sqlite_schema WHERE name NOT LIKE 'sqlite_%'"))
        if schema != {("job", "table"), ("results", "table")} or db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise ValueError("SQLite checkpoint is malformed")
        records = db.execute("SELECT input, meta FROM job").fetchall()
        if len(records) != 1:
            raise ValueError("Checkpoint has no unique job")
        stored, metadata = records[0]
        meta = json.loads(metadata)
        engine = ClassificationEngine(path.parent, load_row=None, config=engine_config(job, "", candidate=candidate))
        expected_state = "COMPLETED" if outcome == "COMPLETED" else "INTERRUPTED"
        job_id = meta["job_id"]
        if (not isinstance(job_id, str) or not re.fullmatch(r"[0-9a-f]{32}", job_id)
                or type(meta["schema_version"]) is not int or meta["schema_version"] != 1
                or meta["engine_signature"] != engine.signature or meta["state"] != expected_state
                or type(meta["row_count"]) is not int or meta["row_count"] != len(rows)
                or meta["input_sha256"] != sha256(stored.encode("utf-8")) or json.loads(stored) != rows):
            raise ValueError("Checkpoint input, execution fingerprint or state does not match")
        results = []
        seen = set()
        for index, classification, payload in db.execute(
            "SELECT row_index, classification, payload FROM results ORDER BY row_index"
        ):
            record = json.loads(payload)
            if (type(index) is not int or not 0 <= index < len(rows) or index in seen
                    or not _valid_result(record, index) or classification != record["classification"]):
                raise ValueError("Invalid committed row")
            results.append(record)
            seen.add(index)
        if (len(results) == len(rows)) != (outcome == "COMPLETED"):
            raise ValueError("Checkpoint does not conserve input rows")
    return meta["job_id"], results


def publish(path, job, *, checkpoint=None, records=None, outcome="FAILED", **details):
    summary = {key: job[key] for key in IDENTITY}
    summary.update(outcome=outcome, **details)
    if checkpoint is not None:
        summary.update(
            checkpoint_sha256=sha256(checkpoint), processed=len(records), pending=job["row_count"] - len(records),
            counts=counts(records), parent_checkpoint_sha256=(job.get("resume_from") or {}).get("checkpoint_sha256"),
        )
    temp = path.with_suffix(".tmp")
    with ZipFile(temp, "w", ZIP_DEFLATED) as archive:
        archive.writestr("summary.json", json_bytes(summary))
        if checkpoint is not None:
            archive.writestr("rows.json", json_bytes(records))
            archive.writestr(SQLITE, checkpoint)
    temp.replace(path)


def read_artifact(path, job, rows):
    if path.stat().st_size > ARTIFACT_LIMIT:
        raise ValueError("Result ZIP exceeds the limit")
    with ZipFile(path) as archive:
        members = archive.infolist()
        names = set(archive.namelist())
        if (len(members) != len(names) or names not in ({"summary.json"}, {"summary.json", "rows.json", SQLITE})
                or sum(item.file_size for item in members) > ARTIFACT_LIMIT):
            raise ValueError("Unexpected or oversized archive members")
        summary = json.loads(archive.read("summary.json"))
        if any(type(summary.get(key)) is not type(job[key]) or summary[key] != job[key] for key in IDENTITY):
            raise ValueError("Artifact belongs to a different job or attempt")
        outcome = summary["outcome"]
        if outcome == "FAILED" and names == {"summary.json"}:
            return summary, None, []
        if outcome not in ("PARTIAL", "COMPLETED") or SQLITE not in names:
            raise ValueError("Invalid result outcome")
        checkpoint = archive.read(SQLITE)
        parent = job.get("resume_from") or {}
        if (sha256(checkpoint) != summary["checkpoint_sha256"]
                or "parent_checkpoint_sha256" not in summary
                or summary["parent_checkpoint_sha256"] != parent.get("checkpoint_sha256")):
            raise ValueError("Checkpoint checksum or parent link does not match")
        with tempfile.TemporaryDirectory(dir=path.parent) as folder:
            db_path = Path(folder) / SQLITE
            db_path.write_bytes(checkpoint)
            recovery_pending = summary.get("recovery_pending", False)
            if type(recovery_pending) is not bool or (recovery_pending and (
                    outcome != "PARTIAL" or job.get("modal_background") != 1)):
                raise ValueError("Invalid recovery checkpoint state")
            engine_id, expected = inspect_checkpoint(db_path, job, rows,
                                                     "COMPLETED" if recovery_pending else outcome)
        if (archive.read("rows.json") != json_bytes(expected)
                or json_bytes(summary["counts"]) != json_bytes(counts(expected))
                or type(summary["processed"]) is not int or summary["processed"] != len(expected)
                or type(summary["pending"]) is not int or summary["pending"] != len(rows) - len(expected)
                or summary["engine_job_id"] != engine_id or (parent and parent["engine_job_id"] != engine_id)
                or not isinstance(summary["runtime"], dict) or not summary["runtime"]):
            raise ValueError("Checkpoint and public results do not reconcile")
        return summary, checkpoint, expected
