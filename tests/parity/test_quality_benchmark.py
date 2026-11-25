import csv
import io
import sys
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from openpyxl import Workbook
from PIL import Image

from product_classifier.config import SOURCE_FIELDS
from product_classifier.remote_artifacts import sha256
from product_classifier.runtime_v2 import Runtime
from tests.parity.test_engine_v2 import helpers, model, verdict
from verification.c08 import cohort as preparation
from verification.c08 import local_run
from verification.c08.media_snapshot import SnapshotMedia, freeze, template
from verification.c08.scoring import evaluate, historical_report, labels_for


def write_csv(path, fields, rows):
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, delimiter=";")
        writer.writeheader()
        writer.writerows(rows)


def inputs(tmp_path, monkeypatch):
    root = tmp_path / preparation.ROOT
    rows = [dict(zip(SOURCE_FIELDS, ("P", f"synthetic-{index}", "Mug", "007", "",
                                     "https://test.invalid/a|https://test.invalid/b"))) for index in range(3882)]
    write_csv(root, SOURCE_FIELDS, rows)
    for name, (status, classified, business) in preparation.FINAL.items():
        positions = {"PER": range(200), "FIX": range(200, 3882), None: range(0)}[business]
        write_csv(tmp_path / name, ["row_index", "status", "classification", *SOURCE_FIELDS], (
            dict(rows[i], row_index=i, status=status, classification=classified) for i in positions
        ))

    paths = {}
    for key in ("original", "reviewed"):
        book = Workbook()
        blind = book.active
        blind.title = "Blind_600"
        blind.append(["Sample ID", "row_index", "Provider", "HUMAN LABEL", "Design URL gốc"])
        scoring = book.create_sheet("Scoring")
        scoring.append(["Sample ID", "row_index", "Provider", "AI LABEL", "HUMAN LABEL", "WEIGHT", "MATCH"])
        for pos, i in enumerate(reversed(range(600))):
            prediction = "PER" if i < 200 else "FIX"
            human = "FIX" if key == "reviewed" and pos == 0 else "PER"
            url = rows[i]["designs"].split("|")[0] if pos == 0 else rows[i]["designs"]
            blind.append([f"S-{i}", i, "P", human, url])
            scoring.append([f"S-{i}", i, "P", prediction, human, 1 if i < 200 else 3682 / 400, "STALE"])
        paths[key] = tmp_path / f"{key}.xlsx"
        book.save(paths[key])
        book.close()
    monkeypatch.setattr(preparation, "WORKBOOK_HASHES", {key: sha256(path.read_bytes()) for key, path in paths.items()})
    return root, paths, rows


def test_prepare_full_join_preserves_source_fields_and_ignores_match(tmp_path, monkeypatch):
    root, paths, rows = inputs(tmp_path, monkeypatch)
    cohort = preparation.prepare(root, paths["original"], paths["reviewed"], tmp_path)
    first = cohort["entries"][0]
    assert first["job_row_index"] == 0 and first["original_row_index"] == 599
    assert first["source"] == rows[599] and first["source"]["size"] == "007"
    assert first["original_human"] == "PER" and first["proposed_human"] == "FIX"
    assert cohort["strict_design_subsets"] == 1
    report = historical_report(cohort)
    assert report["adjudication"]["primary_label_set"] == "original"
    assert report["historical_v1"]["original"]["raw"]["confusion"] == dict(TP=200, FP=0, FN=400, TN=0)
    assert report["historical_v1"]["proposed_sensitivity"]["raw"]["confusion"] == dict(TP=200, FP=0, FN=399, TN=1)
    with paths["reviewed"].open("ab") as handle:
        handle.write(b"changed")
    with pytest.raises(ValueError, match="workbook SHA-256"):
        preparation.prepare(root, paths["original"], paths["reviewed"], tmp_path)


@pytest.fixture
def cohort():
    entries = [
        dict(job_row_index=i, original_row_index=99 - i, sample_id=f"S{i}", weight=weight,
             original_human=human, proposed_human=("FIX" if i == 0 else human), historical_v1=history,
             source=dict(zip(SOURCE_FIELDS, (provider, f"fixture-{i}", "Mug", "M", thumb, design))))
        for i, (weight, human, history, provider, thumb, design) in enumerate((
            (3, "PER", "FIX", "p1", "https://test.invalid/thumb", "https://test.invalid/missing"),
            (1, "FIX", "PER", "p2", "", "https://test.invalid/a"),
            (5, "PER", "PER", "p1", "", ""),
        ))
    ]
    return {"entries": entries, "strict_design_subsets": 0, "source_sha256": {"workbooks": {"original": "hash"}},
            "proposed_changes": [dict(sample_id="S0", original_row_index=99, original="PER", proposed="FIX")]}


def wire_run(cohort, engine, labels):
    return dict(engine=engine, cohort_sha256="cohort", media_sha256="media", commit="commit",
                environment={"gpu": 0}, model_revisions={"qwen": "rev"}, source_sha256="source",
                timing={"wall_seconds": 5}, rows=[
                    dict(job_row_index=i, original_row_index=entry["original_row_index"],
                         sample_id=entry["sample_id"], classification=label, errors=["MEDIA_ERROR"] if label is None else [],
                         status="completed" if label else "failed")
                    for i, (entry, label) in enumerate(zip(cohort["entries"], labels))
                ])


def test_evaluate_weighted_abstentions_pairing_transitions_and_mapping(cohort):
    v1 = wire_run(cohort, "v1", ("FIX", "PER", "PER"))
    v2 = wire_run(cohort, "v2", ("PER", "FIX", None))
    report = evaluate(cohort, "cohort", v1, v2)
    original = report["label_sets"]["original"]
    weighted = original["v2"]["weighted"]
    assert weighted["coverage"] == weighted["all_cohort"]["accuracy"] == 4 / 9
    assert weighted["conditional"]["accuracy"] == 1
    assert weighted["all_cohort"]["recall"] == 3 / 8 and weighted["failed_by_human"] == {"PER": 5, "FIX": 0}
    assert original["paired_classified"]["excluded_either_failed"] == 1
    assert original["paired_classified"]["v1"]["raw"]["total"] == 2
    assert original["providers"]["p1"]["v2"]["raw"]["coverage"] == 0.5
    assert report["runs"]["v1"]["timing"]["wall_seconds"] == 5
    assert report["technical_errors"]["v2"] == {"MEDIA_ERROR": 1}
    assert {(entry["from"], entry["to"]) for entry in original["error_transitions"]} == {
        ("false_negative", "correct"), ("false_positive", "correct"), ("correct", "failed"),
    }
    with pytest.raises(ValueError, match="same frozen cohort"):
        evaluate(cohort, "cohort", v1, dict(v2, media_sha256="different"))
    with pytest.raises(ValueError, match="account for every row"):
        evaluate(cohort, "cohort", v1, dict(v2, rows=v2["rows"][1:]))
    with pytest.raises(ValueError, match="Invalid or duplicate"):
        evaluate(cohort, "cohort", v1, dict(v2, rows=[dict(v2["rows"][0], original_row_index=98), *v2["rows"][1:]]))


def test_adjudication_is_explicit_and_does_not_replace_original(cohort):
    proposed = cohort["proposed_changes"][0]
    approved = dict(workbook_sha256=cohort["source_sha256"]["workbooks"], po_reference="test fixture",
                    decisions=[dict(proposed, rationale="fixture decision", decision="apply_proposal")])
    sets, state = labels_for(cohort, approved)
    assert state["primary_label_set"] == "adjudicated"
    assert sets["original"][0] == "PER" and sets["adjudicated"][0] == "FIX"
    with pytest.raises(ValueError, match="explicit decisions"):
        labels_for(cohort, dict(approved, decisions=[]))
    with pytest.raises(ValueError, match="identify the source workbook"):
        labels_for(cohort, dict(approved, workbook_sha256={}))


def create_media(tmp_path, cohort):
    for i, color in enumerate(("blue", "red"), start=1):
        buffer = io.BytesIO()
        Image.new("RGB", (8, 8), color).save(buffer, format="PNG")
        (tmp_path / f"image-{i}.png").write_bytes(buffer.getvalue())
    draft = template(cohort, "cohort")
    draft["approval_ref"] = "test fixture"
    draft["entries"] = {
        "m00001": {"status": "unavailable", "reason": "not_found"},
        "m00002": {"status": "available", "file": "image-1.png", "content_type": "image/png"},
        "m00003": {"status": "available", "file": "image-2.png", "content_type": "image/png"},
    }
    return draft, freeze(cohort, "cohort", draft, tmp_path)


def test_media_snapshot_validates_all_entries_local_paths_and_content(tmp_path, cohort):
    draft, frozen = create_media(tmp_path, cohort)
    media = SnapshotMedia(cohort, "cohort", frozen, tmp_path)
    fetched = media.load_row(0, cohort["entries"][0]["source"])
    assert fetched["artworks"][0]["source"] == "thumbnail" and fetched["errors"]
    assert media.coverage["unique_unavailable_by_reason"] == {"not_found": 1}
    changed = deepcopy(draft)
    del changed["entries"]["m00001"]
    with pytest.raises(ValueError, match="explicit entry"):
        freeze(cohort, "cohort", changed, tmp_path)
    changed = deepcopy(draft)
    changed["entries"]["m00002"]["file"] = "../image-1.png"
    with pytest.raises(ValueError, match="stay inside"):
        freeze(cohort, "cohort", changed, tmp_path)
    (tmp_path / "image-1.png").write_bytes(b"changed")
    with pytest.raises(ValueError, match="frozen SHA-256"):
        SnapshotMedia(cohort, "cohort", frozen, tmp_path)
    with pytest.raises(ValueError, match="changed after snapshot"):
        media.fetch("https://test.invalid/thumb")
    with pytest.raises(ValueError, match="during inference"):
        media.assert_unchanged_during_run()


def test_local_run_reuses_real_engine_code_with_fixture_adapters(tmp_path, monkeypatch, cohort):
    _, frozen = create_media(tmp_path, cohort)
    media = SnapshotMedia(cohort, "cohort", frozen, tmp_path)
    torch = SimpleNamespace(cuda=SimpleNamespace(synchronize=Mock()))
    monkeypatch.setitem(sys.modules, "torch", torch)
    monkeypatch.setattr(local_run, "environment", lambda _: {"gpu": 0, "packages": {}})
    monkeypatch.setattr(local_run, "source_identity", lambda: ("commit", "source"))
    monkeypatch.setenv("HF_HUB_OFFLINE", "0")
    monkeypatch.setenv("TRANSFORMERS_OFFLINE", "0")

    def runtime(config, legacy):
        assert config.qwen_devices == (0,)
        assert config.clip_device == config.rapidocr_device == config.yunet_device == "cpu"
        qwen = SimpleNamespace(oom_error=MemoryError, infer=lambda *a, **kw: (
            {"label": "fixed", "confidence": 0.9}, "",
        )) if legacy else model(lambda *a, **kw: verdict())
        return Runtime((qwen,), helpers(), (0,), None)

    monkeypatch.setattr(local_run, "load_runtime", runtime)
    first, second = [local_run.run_arm(engine, cohort, "cohort", media, "media", tmp_path, tmp_path)
                     for engine in ("v1", "v2")]
    report = evaluate(cohort, "cohort", first, second)
    for result in (first, second):
        assert [row["classification"] for row in result["rows"]] == ["FIX", "FIX", None]
        assert result["rows"][0]["source_used"] == "thumbnail"
        assert result["rows"][0]["errors"] == ["MEDIA_ERROR"]
        assert result["rows"][2]["errors"] == ["NO_DECODABLE_MEDIA"]
        assert result["timing"]["processing_seconds"] > 0
    assert report["label_sets"]["original"]["paired_classified"]["v1"]["raw"]["total"] == 2
