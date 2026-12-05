"""verification.perf.rc26_acceptance on synthetic jobs only (no customer data, job or network)."""

import hashlib
import json
import zipfile

import pytest

from product_classifier.io import export_results
from verification.perf import rc26_acceptance as acceptance

FIELDS = ("provider", "title", "product_type", "size", "thumbnail", "designs")


def _row(title):
    return {"provider": "p", "title": title, "product_type": "t", "size": "", "thumbnail": "",
            "designs": f"https://h/{title}.png"}


def _job(folder, inputs, outcomes, job_id):
    """A local job folder shaped like the Desktop's (job.json, input.json, result-a1.zip, exports/)."""
    folder.mkdir(parents=True)
    rows = [{"row_index": i, "status": "failed" if o == "FAILED" else "completed",
             "classification": None if o == "FAILED" else o, "confidence": None if o == "FAILED" else 0.9,
             "needs_review": o == "FAILED", "reason": "", "errors": ["MEDIA_ERROR"] if o == "FAILED" else [],
             "source_used": "none" if o == "FAILED" else "design"} for i, o in enumerate(outcomes)]
    counts = {"PER": outcomes.count("PER"), "FIX": outcomes.count("FIX"), "failed": outcomes.count("FAILED")}
    (folder / "input.json").write_text(json.dumps({"rows": inputs}), encoding="utf-8")
    archive = folder / "result-a1.zip"
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr("rows.json", json.dumps(rows))
        bundle.writestr("summary.json", json.dumps({"counts": counts, "job_id": job_id, "input_sha256": "in",
                                                    "processed": len(inputs)}))
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    (folder / "job.json").write_text(json.dumps({
        "attempt": 1, "state": "COMPLETED", "row_count": len(inputs), "job_id": job_id, "input_sha256": "in",
        "modal_artifact_sha256": digest, "result": {"counts": counts, "elapsed_seconds": 1.0}}), encoding="utf-8")
    export_results(inputs, rows, folder / "exports")
    (folder / "exports" / ".export_manifest.json").write_text(
        json.dumps({"archive_sha256": digest, "job_id": job_id}), encoding="utf-8")
    return folder


def _pair(tmp_path, recovery_inputs=None):
    inputs = [_row("a"), _row("=b"), _row("c"), _row("d")]
    full = _job(tmp_path / "full", inputs, ["PER", "FAILED", "FIX", "FAILED"], "full")
    recovery_inputs = recovery_inputs or [inputs[1], inputs[3]]
    recovery = _job(tmp_path / "rec", recovery_inputs, ["FIX", "FAILED"], "rec")
    return acceptance.load(str(full)), acceptance.load(str(recovery))


def test_merges_recovery_only_onto_the_failed_original_rows(tmp_path):
    full, recovery = _pair(tmp_path)
    assert acceptance.integrity(full)[0] == [] and acceptance.integrity(recovery)[0] == []
    mapping, defects = acceptance.reconcile(full, recovery)
    assert defects == [] and mapping == {0: 1, 1: 3}
    merged, changed = acceptance.merge(full, recovery, mapping)
    assert changed == 1 and [acceptance.outcome(merged[i]) for i in range(4)] == ["PER", "FIX", "FIX", "FAILED"]
    assert merged[1]["row_index"] == 1  # Recovery position 0 lands on original row 1.
    assert acceptance.check_exports(full)[0] == []  # Including the sanitized "=b" formula cell.


def test_rejects_a_recovery_input_that_is_not_the_failed_rows(tmp_path):
    full, recovery = _pair(tmp_path, recovery_inputs=[_row("=b"), _row("c")])  # "c" was classified.
    assert acceptance.reconcile(full, recovery)[1] == ["identity_mismatch"]
    with pytest.raises(ValueError):
        acceptance.merge(full, recovery, {0: 1, 1: 2})  # Never overwrite a classified row.


def test_detects_duplicated_rows_and_tampered_exports(tmp_path):
    full, _ = _pair(tmp_path)
    full["rows"][3] = dict(full["rows"][2])  # row_index 2 twice, 3 missing.
    assert "row_index_set" in acceptance.integrity(full)[0]
    full, _ = _pair(tmp_path / "x")
    path = tmp_path / "x" / "full" / "exports" / "Fixed.csv"
    path.write_text(path.read_text(encoding="utf-8-sig").replace("FIX", "PER"), encoding="utf-8-sig")
    assert acceptance.check_exports(full)[0] == ["Fixed.csv:content"]
