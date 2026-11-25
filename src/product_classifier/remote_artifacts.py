"""Small file contract shared by the Kaggle worker and its local client."""

import hashlib
import json
import math
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from .dataset import row_signature

RESULT_FILE = "c03-result.zip"
IDENTITY = ("schema_version", "job_id", "scope", "attempt", "input_sha256", "bundle_sha256", "row_count")
LIMIT = 8 * 1024 * 1024


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def json_bytes(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False) + "\n").encode("utf-8")


def checkpoint_rows(data, rows, input_hash, run_signature):
    """Validate a complete JSONL prefix and project public labels."""
    if data and not data.endswith(b"\n"):
        raise ValueError("Checkpoint has an incomplete trailing record")
    found = {}
    for line in data.splitlines():
        record = json.loads(line)
        index = record["row_index"]
        if type(index) is not int or not 0 <= index < len(rows) or index in found:
            raise ValueError("Checkpoint has a duplicate or invalid row index")
        if (record["dataset_hash"], record["run_signature"], record["row_signature"]) != (
            input_hash, run_signature, row_signature(rows[index]),
        ):
            raise ValueError("Checkpoint identity differs from frozen input")
        result = record["result"]
        labels = {"personalized": "PER", "fixed": "FIX"}
        label = labels.get(result["classification"])
        if result["status"] == "failed" and result["classification"] == "":
            status = "failed"
        elif result["status"] == "classified" and label is not None:
            status = "completed"
        else:
            raise ValueError("Invalid result status or classification")
        confidence = result["confidence"]
        review = result["review_required"]
        if (type(confidence) not in (int, float) or not math.isfinite(confidence)
                or not 0 <= confidence <= 1 or type(review) is not bool):
            raise ValueError("Invalid result confidence or review flag")
        found[index] = {"row_index": index, "status": status, "classification": label,
                        "confidence": confidence, "needs_review": review}
    return [found[i] for i in sorted(found)]


def counts(rows):
    totals = {"PER": 0, "FIX": 0, "failed": 0}
    for row in rows:
        totals[row["classification"] or "failed"] += 1
    return totals


def write_result(path, job, outcome, *, rows=None, checkpoint=None, verification=None, **fields):
    path = Path(path)
    summary = {key: job[key] for key in IDENTITY}
    summary.update(outcome=outcome, **fields)
    entries = {}
    if rows is not None:
        summary.update(processed=len(rows), pending=job["row_count"] - len(rows),
                       counts=counts(rows), checkpoint_sha256=sha256(checkpoint))
        entries.update({"rows.json": json_bytes(rows), "checkpoint.jsonl": checkpoint})
    if verification is not None:
        entries["verification.json"] = json_bytes(verification)
    temporary = path.with_suffix(".tmp")
    with ZipFile(temporary, "w", ZIP_DEFLATED) as output:
        output.writestr("summary.json", json_bytes(summary))
        for name, data in entries.items():
            output.writestr(name, data)
    temporary.replace(path)


def read_result(path, job, *, input_rows=None, run_signature=None):
    """Read known members only, without extracting file paths from the archive."""
    with ZipFile(path) as archive:
        members = archive.infolist()
        if len(members) > 3 or sum(item.file_size for item in members) > LIMIT:
            raise ValueError("Result artifact exceeds the PoC bounds")
        names = set(archive.namelist())
        if len(names) != len(members) or "summary.json" not in names:
            raise ValueError("Unexpected result archive members")
        summary = json.loads(archive.read("summary.json"))
        if any(type(summary.get(key)) is not type(job[key]) or summary[key] != job[key] for key in IDENTITY):
            raise ValueError("Result belongs to a different job, snapshot or attempt")
        outcome = summary["outcome"]
        if outcome == "FAILED" and names == {"summary.json"}:
            return summary, None
        if job["scope"] == "authorized_verification":
            if outcome not in ("COMPLETED", "FAILED") or names != {"summary.json", "verification.json"}:
                raise ValueError("Invalid verification artifact")
            verification = json.loads(archive.read("verification.json"))
            if outcome == "COMPLETED":
                expected_indices = list(range(job["row_count"]))
                indices = [row["row_index"] for row in verification["rows"]]
                if (verification.get("run_status") != "completed" or verification.get("scope") != "authorized"
                        or type(verification.get("row_count")) is not int or verification["row_count"] != job["row_count"]
                        or any(type(i) is not int for i in indices) or indices != expected_indices
                        or sum(bool(row["differences"]) for row in verification["rows"]) != verification["differing_rows"]):
                    raise ValueError("Incomplete verification report")
            return summary, None
        if outcome not in ("PARTIAL", "COMPLETED") or names != {"summary.json", "rows.json", "checkpoint.jsonl"}:
            raise ValueError("Invalid classification artifact")
        checkpoint = archive.read("checkpoint.jsonl")
        expected = checkpoint_rows(checkpoint, input_rows, job["input_sha256"], run_signature)
        original = archive.read("rows.json")
        if (summary["checkpoint_sha256"] != sha256(checkpoint) or original != json_bytes(expected)
                or json_bytes(summary["counts"]) != json_bytes(counts(expected))):
            raise ValueError("Result rows, counts and checkpoint do not reconcile")
        pending = job["row_count"] - len(expected)
        if (type(summary["processed"]) is not int or type(summary["pending"]) is not int
                or summary["processed"] != len(expected) or summary["pending"] != pending
                or (pending == 0) != (outcome == "COMPLETED")):
            raise ValueError("Result does not conserve input rows")
        if not all(isinstance(summary["runtime"][field], dict) and summary["runtime"][field]
                   for field in ("platform", "packages")):
            raise ValueError("Result does not identify the runtime used")
        return summary, checkpoint
