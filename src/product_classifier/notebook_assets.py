"""Read the original embedded artifacts on demand without executing notebook code."""

import ast
import base64
import hashlib
import json
import zlib
from pathlib import Path

from .checkpoint import ResumeSeed
from .dataset import parse_dataset

MAIN_SHA256 = "50608c830222302744e91206a0eeb13f8ea8cfa748cac29c923b99f32f5108dd"
RESUME_SHA256 = "19da24af95eee22be030aa95e48d818a3520b424bdcd009faf84b7be347b01b0"


def _read_cell(path, checksums, index):
    data = Path(path).read_bytes()
    if hashlib.sha256(data).hexdigest() not in checksums:
        raise ValueError("Notebook does not match the audited original")
    cell = json.loads(data)["cells"][index]
    return ast.parse("".join(cell["source"]))


def _literal(cell, name):
    return next(
        ast.literal_eval(node.value) for node in cell.body
        if isinstance(node, ast.Assign)
        and any(isinstance(target, ast.Name) and target.id == name for target in node.targets)
    )


def load_embedded_dataset(notebook, *, max_rows=None):
    """Read either verified notebook's embedded CSV into memory."""
    cell = _read_cell(notebook, (MAIN_SHA256, RESUME_SHA256), 7)
    checksum = _literal(cell, "EMBEDDED_CSV_SHA256")
    payload = zlib.decompress(base64.b64decode(_literal(cell, "EMBEDDED_CSV_B64")))
    if hashlib.sha256(payload).hexdigest() != checksum:
        raise AssertionError("Embedded CSV integrity check failed")
    return parse_dataset(payload, Path("merged_designs_02-11-26.csv"), max_rows=max_rows)


def read_resume_seed(notebook):
    cell = _read_cell(notebook, (RESUME_SHA256,), 9)
    payload = zlib.decompress(base64.b64decode(_literal(cell, "_PREVIOUS_RESULTS_B64")))
    checks = [node.test for node in cell.body if isinstance(node, ast.Assert)]
    checkpoint_hash, dataset_hash, run_signature, minimum_records = (
        ast.literal_eval(test.comparators[0]) for test in checks
    )
    return ResumeSeed(payload, checkpoint_hash, dataset_hash, run_signature, minimum_records)
