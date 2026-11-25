"""Original semicolon CSV and row signatures."""

import csv
import hashlib
import io
import json
from dataclasses import dataclass
from pathlib import Path

from .config import SOURCE_FIELDS


@dataclass(frozen=True)
class Dataset:
    source_path: Path
    dataset_hash: str
    all_rows: list[dict[str, str]]
    rows: list[dict[str, str]]


def row_signature(row: dict[str, str]) -> str:
    payload = json.dumps(row, ensure_ascii=False, sort_keys=True).encode("utf8")
    return hashlib.sha256(payload).hexdigest()[:20]


def load_dataset(path: Path, *, max_rows: int | None = None) -> Dataset:
    """Hash full input bytes and keep the selected prefix for classification."""
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"Không tìm thấy INPUT_CSV: {path}")
    return parse_dataset(path.read_bytes(), path, max_rows=max_rows)


def parse_dataset(data: bytes, source_path: Path, *, max_rows: int | None = None) -> Dataset:
    with io.StringIO(data.decode("utf-8-sig"), newline="") as stream:
        reader = csv.DictReader(stream, delimiter=";")
        if reader.fieldnames != SOURCE_FIELDS:
            raise AssertionError(f"Sai cấu trúc CSV: {reader.fieldnames}")
        all_rows = [{k: (row.get(k) or "") for k in SOURCE_FIELDS} for row in reader]
    if not all_rows:
        raise AssertionError("CSV không có hàng dữ liệu.")
    rows = all_rows if max_rows is None else all_rows[:int(max_rows)]
    return Dataset(source_path, hashlib.sha256(data).hexdigest(), all_rows, rows)
