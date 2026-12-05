"""verification.perf.qa_audit on synthetic data only (no customer workbook, job or network)."""

import json
import zipfile

import pytest

from verification.perf import qa_audit


def _workbook(path, rows):
    openpyxl = pytest.importorskip("openpyxl")
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.title = "Blind_600"
    sheet.append(["Sample ID", "row_index", "Provider", "Product title", "HUMAN LABEL", "Design URL gốc",
                  "Thumbnail URL gốc"])
    for sample, title, label, design in rows:
        sheet.append([sample, 0, "p", title, label, design, ""])
    book.save(path)


def _job(folder, rows):
    folder.mkdir()
    (folder / "input.json").write_text(json.dumps({"rows": [
        {"title": t, "designs": d, "thumbnail": "", "provider": "p", "product_type": "x", "size": ""}
        for t, d, _, _ in rows]}), encoding="utf-8")
    results = [{"row_index": i, "status": "completed" if label else "failed", "classification": label,
                "confidence": 0.9 if label else None, "needs_review": not label, "reason": "", "errors": [],
                "source_used": "design"} for i, (_, _, label, _) in enumerate(rows)]
    with zipfile.ZipFile(folder / "result-a1.zip", "w") as archive:
        archive.writestr("rows.json", json.dumps(results))


LABELS = [("S001", "alpha", "PER", "https://h/a.png"), ("S002", "beta", "FIX", "https://h/b.png"),
          ("S003", "gamma", "PER", "https://h/a.png"),  # Shares a design with S001: same split side.
          ("S004", "delta", "FIX", "https://h/d.png"), ("S023", "excluded", "PER", "https://h/x.png")]


def test_maps_by_exact_key_never_by_position_and_scores_without_leakage(tmp_path, capsys):
    _workbook(tmp_path / "labels.xlsx", LABELS)
    # Job rows in a different order, one extra row, the excluded sample present: position must not matter.
    _job(tmp_path / "a", [("delta", "https://h/d.png", "FIX", 0), ("extra", "https://h/e.png", "PER", 0),
                          ("alpha", "https://h/a.png", "PER", 0), ("gamma", "https://h/a.png", "FIX", 0),
                          ("beta", "https://h/b.png", None, 0), ("excluded", "https://h/x.png", "FIX", 0)])
    _job(tmp_path / "b", [("alpha", "https://h/a.png", "PER", 0), ("gamma", "https://h/a.png", "PER", 0),
                          ("beta", "https://h/b.png", "FIX", 0), ("delta", "https://h/d.png", "FIX", 0)])
    assert qa_audit.main(["--labels", str(tmp_path / "labels.xlsx"), "--jobs-dir", str(tmp_path),
                          "--job", "a", "--job", "b"]) == 0
    out = capsys.readouterr().out
    report = json.loads(out)
    assert report["labels"] == 4  # S023 excluded (pending PO).
    truth = qa_audit.load_labels(tmp_path / "labels.xlsx")
    split, _ = qa_audit.group_split(truth)
    assert split["S001"] == split["S003"]  # Template leakage guard.
    a = report["jobs"]["a"]["all"]
    assert report["jobs"]["a"]["mapped"] == 4 and a["coverage"] == 0.75
    assert a["confusion"] == {"PER->PER": 1, "PER->FIX": 1, "FIX->PER": 0, "FIX->FIX": 1}
    assert report["jobs"]["b"]["all"]["macro_f1"] == 1.0
    assert report["paired"]["a vs b"] == {"only_first_correct": 0, "only_second_correct": 2, "p_value": 0.5}
    for text in ("alpha", "gamma", "https://h", "excluded"):
        assert text not in out  # Aggregates only.


def test_ambiguous_duplicate_keys_are_not_scored(tmp_path):
    _workbook(tmp_path / "labels.xlsx", LABELS[:1])
    _job(tmp_path / "a", [("alpha", "https://h/a.png", "PER", 0), ("alpha", "https://h/a.png", "FIX", 0)])
    truth = qa_audit.load_labels(tmp_path / "labels.xlsx")
    assert qa_audit.predictions(truth, qa_audit.load_job(tmp_path / "a")) == {}


def test_rejects_non_business_labels(tmp_path):
    _workbook(tmp_path / "labels.xlsx", [("S001", "alpha", "MAYBE", "https://h/a.png")])
    with pytest.raises(ValueError):
        qa_audit.load_labels(tmp_path / "labels.xlsx")


def test_reads_the_current_attempt_archive_not_the_lexicographic_last(tmp_path):
    """Regression: ``sorted(glob)[-1]`` picked result-a99.zip over result-a186.zip (a 2,946-row partial attempt)."""
    rows = [("alpha", "https://h/a.png", "PER", 0)]
    _job(tmp_path / "a", rows)
    folder = tmp_path / "a"
    (folder / "result-a1.zip").rename(folder / "result-a186.zip")
    with zipfile.ZipFile(folder / "result-a99.zip", "w") as archive:
        archive.writestr("rows.json", json.dumps([]))  # Older, partial attempt.
    assert qa_audit.result_archive(folder).endswith("result-a186.zip")  # Numeric order without job.json.
    (folder / "job.json").write_text(json.dumps({"attempt": 186}), encoding="utf-8")
    assert qa_audit.result_archive(folder).endswith("result-a186.zip")
    assert len(qa_audit.load_job(folder)[qa_audit.key("alpha", "https://h/a.png", "")]) == 1
    (folder / "job.json").write_text(json.dumps({"attempt": 187}), encoding="utf-8")
    with pytest.raises(ValueError):
        qa_audit.result_archive(folder)  # The current attempt's archive is missing: never fall back silently.
