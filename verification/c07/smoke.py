"""Prepare, submit, resume and verify only the fixed six-row C07 fixture."""

import argparse
import base64
import csv
import json
import math
from pathlib import Path

from openpyxl import load_workbook

from product_classifier.io import EXPORT_COLUMNS, prepare_export_rows, sanitize_cell
from product_classifier.production import ProductionBackend, ProductionConfig, _worker_files
from product_classifier.remote import RemoteError, _prepare, _save
from product_classifier.remote_artifacts import json_bytes, sha256
from product_classifier.runtime_v2 import MODEL_REVISIONS

from verification.c07.fixture import (
    BUDGETS, KIND, MANIFEST_SHA256, ROW_COUNT, c05_job, read_manifest, snapshot,
    verify_attempt, verify_job, verify_media,
)

ROOT = Path(__file__).resolve().parent


def manifest():
    return read_manifest((ROOT / "fixtures/manifest.json").read_bytes())


def source_bundle(fixture):
    files = _worker_files()
    files["c07_c05_worker.py"] = files["c05_worker.py"]
    files["c05_worker.py"] = (ROOT / "worker.py").read_text(encoding="utf-8")
    files["c07_fixture.py"] = (ROOT / "fixture.py").read_text(encoding="utf-8")
    files["c07_manifest.json"] = (ROOT / "fixtures/manifest.json").read_bytes().decode("utf-8")
    media = {url: (ROOT / "fixtures/media" / url.rsplit("/", 1)[-1]).read_bytes()
             for url in fixture["assets"]}
    verify_media(fixture, media)
    files["c07_media.json"] = json_bytes({url: base64.b64encode(payload).decode("ascii")
                                         for url, payload in media.items()}).decode("utf-8")
    return files


class C07Backend(ProductionBackend):
    def prepare(self):
        if self.admin.media_hosts or self.admin.qwen_devices != (0,):
            raise ValueError("C07 requires an empty media allowlist and qwen_devices [0]")
        fixture = manifest()
        data = snapshot(fixture)
        return _prepare(self.root, self.admin.kaggle_owner, "synthetic", ROW_COUNT, sha256(data),
                        snapshot=data, files=source_bundle(fixture), verification_kind=KIND,
                        fixture_manifest_sha256=MANIFEST_SHA256, media_hosts=[], qwen_devices=[0])

    def prepare_rows(self, rows):
        raise ValueError("C07 accepts only the frozen six-product fixture")

    def status(self):
        job = json.loads((self.root / "job.json").read_bytes())
        verify_job(job)
        return job

    def _authorize(self):
        if (not self.admin.written_approval.strip() or not self.admin.data_approval.strip()
                or self.admin.provider_permitted is not True):
            raise PermissionError("C07 requires confirmed provider permission and written run/data approval")
        job = self.status()
        if (job["owner"] != self.admin.kaggle_owner or self.admin.media_hosts
                or self.admin.qwen_devices != (0,)):
            raise PermissionError("C07 job does not match the synthetic administrator configuration")
        return job

    def _input(self, job):
        data = super()._input(job)
        if data != snapshot(manifest()):
            raise RemoteError("Input differs from the reviewed C07 fixture")
        return data

    def _script(self, files, job, data, checkpoint):
        verify_job(job)
        verify_attempt(job)
        if files != source_bundle(manifest()):
            raise RemoteError("C07 script differs from its reviewed worker and media bundle")
        return super()._script(files, job, data, checkpoint)

    def _validated(self, path, job):
        summary, checkpoint, rows = super()._validated(path, c05_job(job))
        if summary["outcome"] != "FAILED":
            attempt = job["attempt"]
            expected = {1: ("PARTIAL", [0, 1]), 2: ("COMPLETED", list(range(ROW_COUNT)))}.get(attempt)
            if (expected is None or (summary["outcome"], [row["row_index"] for row in rows]) != expected
                    or summary.get("devices") != [0] or summary.get("fallback") is not None):
                raise RemoteError("C07 expected exactly two then six committed rows on CUDA device 0")
        return summary, checkpoint, rows

    def submit(self):
        return super().submit(max_rows=BUDGETS[1])

    def resume(self):
        if self.status()["attempt"] != 1:
            raise RemoteError("C07 verification permits two attempts for each job")
        return super().resume(max_rows=BUDGETS[2])

    def verify(self):
        with self._writer():
            return self._verify_and_export()

    def _verify_and_export(self):
        job = self.status()
        if job["attempt"] != 2 or job["state"] != "COMPLETED":
            raise RemoteError("C07 verification requires the completed second attempt")
        bundle = (self.root / "bundle.json").read_bytes()
        if sha256(bundle) != job["bundle_sha256"] or bundle != json_bytes(source_bundle(manifest())):
            raise RemoteError("C07 verification requires the original reviewed worker and media bundle")
        first = self.root / "result-a1.zip"
        last = self._verified_path(job)
        partial, _, prior_rows = self._validated(first, dict(job, attempt=1, resume_from=None))
        final, _, rows = self._validated(last, job)
        if (final["parent_checkpoint_sha256"] != partial["checkpoint_sha256"]
                or final["engine_job_id"] != partial["engine_job_id"] or rows[:2] != prior_rows):
            raise RemoteError("C07 resume did not preserve the verified partial checkpoint")
        if (any(row["status"] != "completed" or row["errors"] for row in rows[:5])
                or rows[4]["source_used"] != "thumbnail"
                or rows[5]["status"] != "failed" or rows[5]["errors"] != ["NO_DECODABLE_MEDIA"]):
            raise RemoteError("C07 media routing or inference check failed. Inspect the verified rows.json")

        originals = json.loads(self._input(job))["rows"]
        output = self.root / "exports"
        exports = self.export(output)
        checked = check_exports(exports.files, prepare_export_rows(originals, rows))
        report = {
            "status": "passed", "verification_kind": KIND, "fixture_manifest_sha256": MANIFEST_SHA256,
            "job_id": job["job_id"], "engine_job_id": final["engine_job_id"],
            "model_revisions": MODEL_REVISIONS, "bundle_sha256": job["bundle_sha256"],
            "input_sha256": job["input_sha256"], "committed_prefix_preserved": True,
            "attempts": [dict(summary, archive_sha256=sha256(path.read_bytes()))
                         for summary, path in ((partial, first), (final, last))],
            "exports": checked, "remaining_checks": ["production_https_media", "ui_to_remote"],
        }
        _save(self.root / "verification.json", report)
        return report


def export_cells(path):
    if path.suffix == ".csv":
        with path.open(encoding="utf-8-sig", newline="") as stream:
            return list(csv.reader(stream, delimiter=";"))
    workbook = load_workbook(path, read_only=True)
    try:
        if workbook.sheetnames != ["results"]:
            raise ValueError("Unexpected C07 XLSX sheets")
        return list(workbook["results"].values)
    finally:
        workbook.close()


def cells_match(actual, expected, columns=EXPORT_COLUMNS):
    if len(actual) != len(columns):
        return False
    for column, cell in zip(columns, actual):
        value = expected[column]
        if column == "confidence" and value != "":
            try:
                if not math.isclose(float(cell), value, rel_tol=1e-14, abs_tol=0):
                    return False
            except (TypeError, ValueError):
                return False
        elif ("" if cell is None else str(cell)) != str(sanitize_cell(value)):
            return False
    return True


def check_exports(files, buckets, *, columns=EXPORT_COLUMNS):
    names = {
        "personalized_csv": ("Personalized.csv", "personalized"), "fixed_csv": ("Fixed.csv", "fixed"),
        "failed_csv": ("Failed.csv", "failed"), "combined_csv": ("Combined.csv", "combined"),
        "combined_xlsx": ("Combined.xlsx", "combined"),
    }
    if files.keys() != names.keys():
        raise ValueError("Expected the five standard C05 exports")
    report = {}
    for key, (filename, bucket) in names.items():
        path = files[key]
        cells = export_cells(path)
        expected = buckets[bucket]
        if (path.name != filename or not cells or tuple(cells[0]) != columns
                or len(cells) != len(expected) + 1 or not all(
                    cells_match(actual, row, columns) for actual, row in zip(cells[1:], expected)
                )):
            raise ValueError(f"C07 export does not conserve verified data: {filename}")
        report[filename] = {"sha256": sha256(path.read_bytes()), "rows": len(expected)}
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--admin", type=Path, required=True)
    parser.add_argument("action", choices=("prepare", "status", "submit", "poll", "fetch", "resume", "verify"))
    parser.add_argument("job", type=Path)
    args = parser.parse_args()
    try:
        backend = C07Backend(args.job, ProductionConfig.load(args.admin))
        action = "fetch_results" if args.action == "fetch" else args.action
        result = getattr(backend, action)()
    except (RemoteError, OSError, ValueError) as exc:
        parser.exit(1, f"C07: {exc}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
