"""V1 JSONL restore, append, and snapshot publication."""

import csv
import hashlib
import json
import os
import shutil
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from .config import SOURCE_FIELDS
from .dataset import row_signature

EXTRA_COLS = [
    "classification", "confidence", "review_required", "status", "reason", "source_used",
    "image_count_checked", "face_count", "ocr_text", "visible_personal_names", "exception", "clip_top", "errors",
]
OUTPUT_NAMES = ("personalized", "fixed", "needs_review", "failed")
CLASSIFIED = ("fixed", "personalized")


def result_bucket(result):
    if result.get("status") == "classified" and result.get("classification") in CLASSIFIED:
        return result["classification"]
    return "failed"


@dataclass(frozen=True)
class ResumeSeed:
    """Authenticated input for the Resume notebook's pre-restore step."""

    data: bytes
    sha256: str
    dataset_hash: str
    run_signature: str
    minimum_records: int


class CheckpointStore:
    def __init__(self, dataset, run_signature, output_dir):
        self.dataset = dataset
        self.run_signature = run_signature
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.results_path = self.output_dir / "results.jsonl"
        self.results = {}

    def _record_matches(self, obj, index):
        return (
            0 <= index < len(self.dataset.all_rows)
            and obj.get("dataset_hash") == self.dataset.dataset_hash
            and obj.get("run_signature") == self.run_signature
            and obj.get("row_signature") == row_signature(self.dataset.all_rows[index])
        )

    def _record(self, index, result):
        return {
            "row_index": index, "row_signature": row_signature(self.dataset.all_rows[index]),
            "dataset_hash": self.dataset.dataset_hash, "run_signature": self.run_signature, "result": result,
        }

    def restore_seed(self, seed: ResumeSeed):
        """Apply the Resume-only merge before regular Working/Input restore."""
        if hashlib.sha256(seed.data).hexdigest() != seed.sha256:
            raise AssertionError("Checkpoint embedded corrupted")
        if self.dataset.dataset_hash != seed.dataset_hash:
            raise AssertionError("CSV has changed; must not reuse checkpoint")
        if self.run_signature != seed.run_signature:
            raise AssertionError("Pipeline signature has changed; must not reuse checkpoint")

        by_index = {}
        working = self.results_path.read_bytes() if self.results_path.exists() else b""
        for payload in (seed.data, working):
            for line in payload.splitlines():
                try:
                    record = json.loads(line)
                    index = record["row_index"]
                    if not isinstance(index, int) or not self._record_matches(record, index):
                        continue
                    old = by_index.get(index)
                    if old is None or (
                        old["result"].get("status") == "failed" and record["result"].get("status") == "classified"
                    ):
                        by_index[index] = record
                except (ValueError, KeyError, TypeError):
                    continue
        if len(by_index) < seed.minimum_records:
            raise AssertionError("Checkpoint restore incomplete; stop rather than rerun rows")
        with self.results_path.open("w", encoding="utf-8") as stream:
            for index in sorted(by_index):
                stream.write(json.dumps(by_index[index], ensure_ascii=False) + "\n")
            stream.flush()
            os.fsync(stream.fileno())

    def restore(self, image_cache, *, input_root=None):
        """Restore Working then sorted Input paths. Cache sees even superseded records."""
        paths = [self.results_path]
        if input_root is not None:
            paths.extend(sorted(Path(input_root).glob("**/results.jsonl")))
        seen = set()
        for path in paths:
            if not path.is_file() or str(path.resolve()) in seen:
                continue
            seen.add(str(path.resolve()))
            with path.open("r", encoding="utf-8") as stream:
                for line in stream:
                    try:
                        obj = json.loads(line)
                        index = int(obj["row_index"])
                        if not self._record_matches(obj, index):
                            continue
                        result = obj["result"]
                        if not isinstance(result, dict):
                            continue
                        if index not in self.results or (
                            self.results[index]["status"] == "failed" and result.get("status") == "classified"
                        ):
                            self.results[index] = result
                        for detail in result.get("details", []):
                            if (detail.get("img_sha256") and not detail.get("error")
                                    and detail.get("label") in (*CLASSIFIED, "uncertain")):
                                image_cache[detail["img_sha256"]] = detail
                    except Exception:
                        # V1 skips malformed lines and details without rolling back prior updates.
                        continue
        if self.results and not self.results_path.exists():
            with self.results_path.open("w", encoding="utf8") as stream:
                for index in sorted(self.results):
                    stream.write(json.dumps(self._record(index, self.results[index]), ensure_ascii=False) + "\n")

    def pending(self, *, retry_failed):
        return [
            index for index in range(len(self.dataset.rows))
            if index not in self.results or (retry_failed and self.results[index].get("status") == "failed")
        ]

    def append(self, index, result):
        with self.results_path.open("a", encoding="utf8") as stream:
            stream.write(json.dumps(self._record(index, result), ensure_ascii=False) + "\n")
            stream.flush()
            os.fsync(stream.fileno())
        self.results[index] = result

    def export(self):
        groups = {name: [] for name in OUTPUT_NAMES}
        for index, row in enumerate(self.dataset.rows):
            if index not in self.results:
                continue
            result = self.results[index]
            data = dict(row)
            for key in EXTRA_COLS:
                value = result.get(key, "")
                data[key] = json.dumps(value, ensure_ascii=False) if isinstance(value, (dict, list)) else value
            name = result_bucket(result)
            groups[name].append(data)
            if name != "failed" and result.get("review_required"):
                groups["needs_review"].append(data)

        for name, rows in groups.items():
            path = self.output_dir / f"{name}.csv"
            tmp = path.with_suffix(".csv.tmp")
            with tmp.open("w", newline="", encoding="utf-8-sig") as stream:
                writer = csv.DictWriter(stream, fieldnames=SOURCE_FIELDS + EXTRA_COLS,
                                        delimiter=";", extrasaction="ignore")
                writer.writeheader()
                writer.writerows(rows)
            os.replace(tmp, path)
        processed = sum(len(groups[key]) for key in ("personalized", "fixed", "failed"))
        summary = {
            "source_file": self.dataset.source_path.name, "dataset_total_rows": len(self.dataset.all_rows),
            "target_rows": len(self.dataset.rows), "processed_rows": processed,
            "remaining_rows": len(self.dataset.rows) - processed,
            "personalized": len(groups["personalized"]), "fixed": len(groups["fixed"]),
            "needs_review": len(groups["needs_review"]), "failed": len(groups["failed"]),
            "run_signature": self.run_signature, "dataset_hash": self.dataset.dataset_hash,
            "updated_at_utc": datetime.now(timezone.utc).isoformat(), "output_folder": str(self.output_dir),
        }
        tmp = self.output_dir / "summary.json.tmp"
        tmp.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, self.output_dir / "summary.json")
        return summary

    def archive(self):
        """Explicit equivalent of the final notebook cell's ZIP operation."""
        return Path(shutil.make_archive(str(self.output_dir.parent / "classification_outputs"), "zip",
                                        root_dir=self.output_dir, base_dir=None))
