import csv
import io
import json
import subprocess
import sys
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from openpyxl import Workbook
from PIL import Image

from product_classifier.config import SOURCE_FIELDS
from product_classifier.production_artifacts import inspect_checkpoint
from product_classifier.production_media import MediaAccessError, MediaResponseError
from product_classifier.remote_artifacts import json_bytes, sha256
from product_classifier.runtime_v2 import MODEL_REVISIONS, Runtime
from tests.parity.test_engine_v2 import helpers, model, verdict
from verification.c08 import cohort as preparation
from verification.c08 import attempt_ledger, gpu_bundle, gpu_worker, local_run, media_snapshot
from verification.c08.benchmark import read_document, verify_gpu_import
from verification.c08.predictions import POLICIES
from verification.c08.media_snapshot import SnapshotMedia, freeze, reference_report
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
    report = historical_report(cohort, po_manifest(cohort))
    assert report["adjudication"]["primary_label_set"] == "po_confirmed"
    assert report["historical_v1"]["original"]["raw"]["confusion"] == dict(TP=200, FP=0, FN=400, TN=0)
    assert report["historical_v1"]["proposed_sensitivity"]["raw"]["confusion"] == dict(TP=200, FP=0, FN=399, TN=1)
    assert report["historical_v1"]["po_confirmed"]["raw"]["confusion"] == dict(TP=200, FP=0, FN=400, TN=0)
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
                environment={"gpu": 0}, model_revisions=MODEL_REVISIONS, source_sha256="source",
                policy=POLICIES[engine], chunk_boundaries=[len(labels)],
                timing={"wall_seconds": 5}, rows=[
                    dict(job_row_index=i, original_row_index=entry["original_row_index"],
                         sample_id=entry["sample_id"], classification=label, media_cohort="full_designs_available",
                         errors=["NO_VALID_INFERENCE"] if label is None else [],
                         status="completed" if label else "failed")
                    for i, (entry, label) in enumerate(zip(cohort["entries"], labels))
                ])


def po_manifest(cohort, *, extra=()):
    return dict(version=1, label_set_id="po-test-v1", workbook_sha256=cohort["source_sha256"]["workbooks"],
                po_reference="test confirmation",
                decisions=[dict(entry, final=entry["original"]) for entry in cohort["proposed_changes"]] + list(extra))


def test_evaluate_weighted_abstentions_pairing_transitions_and_mapping(cohort):
    v1 = wire_run(cohort, "v1", ("FIX", "PER", "PER"))
    v2 = wire_run(cohort, "v2", ("PER", "FIX", None))
    labels = po_manifest(cohort)
    report = evaluate(cohort, "cohort", v1, v2, labels)
    original = report["label_sets"]["original"]
    weighted = original["v2"]["weighted"]
    assert weighted["coverage"] == weighted["all_cohort"]["accuracy"] == 4 / 9
    assert weighted["conditional"]["accuracy"] == 1
    assert weighted["all_cohort"]["recall"] == 3 / 8 and weighted["failed_by_human"] == {"PER": 5, "FIX": 0}
    assert original["paired_classified"]["excluded_either_failed"] == 1
    assert original["paired_classified"]["v1"]["raw"]["total"] == 2
    assert original["providers"]["p1"]["v2"]["raw"]["coverage"] == 0.5
    assert report["runs"]["v1"]["timing"]["wall_seconds"] == 5
    assert report["technical_errors"]["v2"] == {"completed": {}, "failed": {"NO_VALID_INFERENCE": 1}}
    assert original["paired_classified"]["excluded"]["either"] == {
        "rows": 1, "weight": 5, "human_labels": {"PER": {"rows": 1, "weight": 5}, "FIX": {"rows": 0, "weight": 0}},
    }
    assert {(entry["from"], entry["to"]) for entry in original["error_transitions"]} == {
        ("false_negative", "correct"), ("false_positive", "correct"), ("correct", "inference_or_runtime_error"),
    }
    with pytest.raises(ValueError, match="same frozen cohort"):
        evaluate(cohort, "cohort", v1, dict(v2, media_sha256="different"), labels)
    with pytest.raises(ValueError, match="account for every row"):
        evaluate(cohort, "cohort", v1, dict(v2, rows=v2["rows"][1:]), labels)
    with pytest.raises(ValueError, match="Invalid or duplicate"):
        evaluate(cohort, "cohort", v1, dict(v2, rows=[dict(v2["rows"][0], original_row_index=98), *v2["rows"][1:]]),
                 labels)


def test_evaluation_requires_pins_policies_chunks_and_shared_decoded_media(cohort):
    v1 = wire_run(cohort, "v1", ("FIX", "FIX", None))
    v2 = wire_run(cohort, "v2", ("PER", "FIX", None))
    labels = po_manifest(cohort)
    for run in (v1, v2):
        run["rows"][0]["media_cohort"] = "degraded_media_or_thumbnail"
        run["rows"][2].update(media_cohort="no_decodable_media", errors=["NO_DECODABLE_MEDIA"])
    report = evaluate(cohort, "cohort", v1, v2, labels)
    replay = report["label_sets"]["original"]
    assert replay["v2"]["raw"]["total"] == 3
    assert replay["failed_by_cause"]["v2"]["media_unavailable"]["weight"] == 5
    assert sum(group["v2"]["raw"]["total"] for group in replay["media_cohorts"].values()) == 3
    historical = report["historical_v1_vs_v2"]["original"]["media_cohorts"]["no_decodable_media"]
    assert historical["v1"]["raw"]["classified"] == 1 and historical["v2"]["raw"]["failed"] == 1
    with pytest.raises(ValueError, match="pinned models"):
        evaluate(cohort, "cohort", dict(v1, model_revisions={"qwen": "wrong"}),
                 dict(v2, model_revisions={"qwen": "wrong"}), labels)
    with pytest.raises(ValueError, match="V2 predictions"):
        evaluate(cohort, "cohort", v1, dict(v2, policy=POLICIES["v1"]), labels)
    with pytest.raises(ValueError, match="committed chunk boundaries"):
        evaluate(cohort, "cohort", v1, dict(v2, chunk_boundaries=[1, 3]), labels)
    v2["rows"][0]["media_cohort"] = "full_designs_available"
    with pytest.raises(ValueError, match="disagree on decoded media"):
        evaluate(cohort, "cohort", v1, v2, labels)


def test_adjudication_is_explicit_and_does_not_replace_original(cohort):
    approved = po_manifest(cohort, extra=(
        dict(sample_id="S2", original_row_index=97, original="PER", proposed="PER", final="FIX"),
    ))
    sets, state = labels_for(cohort, approved)
    assert state["primary_label_set"] == "po_confirmed"
    assert sets["original"] == ["PER", "FIX", "PER"]
    assert sets["proposed_sensitivity"] == ["FIX", "FIX", "PER"]
    assert sets["po_confirmed"] == ["PER", "FIX", "FIX"]
    assert state["changes_from_original"] == 1 and state["decisions_recorded"] == 2
    with pytest.raises(ValueError, match="explicit decisions"):
        labels_for(cohort, dict(approved, decisions=[]))
    with pytest.raises(ValueError, match="workbook hashes"):
        labels_for(cohort, dict(approved, workbook_sha256={}))
    wrong_index = dict(approved["decisions"][1], original_row_index=98)
    with pytest.raises(ValueError, match="Invalid or duplicate"):
        labels_for(cohort, dict(approved, decisions=[approved["decisions"][0], wrong_index]))
    report = historical_report(cohort, approved)["historical_v1"]
    assert report["proposed_sensitivity"]["raw"]["confusion"] != report["po_confirmed"]["raw"]["confusion"]


def scope():
    return {"version": 1, "cohort_sha256": "cohort", "approval_ref": "test fixture", "scope_note": "test images",
            "eligible": "all_cohort_refs"}


def create_media(tmp_path, cohort):
    for i, color in enumerate(("blue", "red"), start=2):
        buffer = io.BytesIO()
        Image.new("RGB", (8, 8), color).save(buffer, format="PNG")
        (tmp_path / f"m{i:05d}.png").write_bytes(buffer.getvalue())
    return freeze(cohort, "cohort", scope(), tmp_path)


def test_media_snapshot_validates_all_entries_local_paths_and_content(tmp_path, cohort):
    frozen = create_media(tmp_path, cohort)
    media = SnapshotMedia(cohort, "cohort", frozen, tmp_path)
    fetched = media.load_row(0, cohort["entries"][0]["source"])
    assert fetched["artworks"][0]["source"] == "thumbnail" and fetched["errors"]
    assert media.coverage["unique_unavailable_by_reason"] == {"not_found": 1}
    changed = deepcopy(frozen)
    del changed["entries"]["m00001"]
    with pytest.raises(ValueError, match="record for every media"):
        SnapshotMedia(cohort, "cohort", changed, tmp_path)
    with pytest.raises(ValueError, match="stay inside"):
        freeze(cohort, "cohort", dict(scope(), file_overrides={"m00002": "../image.png"}), tmp_path)
    (tmp_path / "m00002.png").write_bytes(b"changed")
    with pytest.raises(ValueError, match="frozen SHA-256"):
        SnapshotMedia(cohort, "cohort", frozen, tmp_path)
    with pytest.raises(ValueError, match="changed after snapshot"):
        media.fetch("https://test.invalid/thumb")
    with pytest.raises(ValueError, match="during inference"):
        media.assert_unchanged_during_run()


def test_batch_scope_records_missing_corrupt_and_inaccessible(tmp_path, monkeypatch, cohort):
    (tmp_path / "m00001.png").write_bytes(b"invalid PNG")
    (tmp_path / "m00003.png").mkdir()
    report = reference_report(cohort, "cohort")
    assert list(report["references"]) == ["m00001", "m00002", "m00003"]
    frozen = freeze(cohort, "cohort", scope(), tmp_path)
    media = SnapshotMedia(cohort, "cohort", frozen, tmp_path)
    assert media.coverage["unique_available"] == 0
    assert media.coverage["unique_unavailable_by_reason"] == {"corrupt": 1, "not_found": 1, "access_denied": 1}
    real_read = media_snapshot.file_bytes
    monkeypatch.setattr(media_snapshot, "file_bytes", Mock(side_effect=real_read))
    with pytest.raises(ValueError, match="approval reference"):
        freeze(cohort, "cohort", dict(scope(), approval_ref=""), tmp_path)
    media_snapshot.file_bytes.assert_not_called()


def test_batch_scope_excludes_bytes_and_accepts_only_authorized_overrides(tmp_path, monkeypatch, cohort):
    frozen_all = create_media(tmp_path, cohort)
    (tmp_path / "approved-cache.png").write_bytes((tmp_path / "m00003.png").read_bytes())
    check = Mock(wraps=media_snapshot.file_bytes)
    monkeypatch.setattr(media_snapshot, "file_bytes", check)
    limited = dict(scope(), eligible=["m00001", "m00002"], exceptions={"m00002": "not_authorized"},
                   file_overrides={"m00001": "approved-cache.png"})
    frozen = freeze(cohort, "cohort", limited, tmp_path)
    check.assert_called_once_with(tmp_path, "approved-cache.png")
    assert frozen["entries"]["m00001"]["status"] == "available"
    assert frozen["entries"]["m00002"]["reason"] == frozen["entries"]["m00003"]["reason"] == "not_authorized"
    with pytest.raises(ValueError, match="outside eligible"):
        freeze(cohort, "cohort", dict(limited, file_overrides={"m00002": "m00003.png"}), tmp_path)
    with pytest.raises(ValueError, match="another cohort media ID"):
        freeze(cohort, "cohort", dict(limited, file_overrides={"m00001": "m00003.png"}), tmp_path)
    frozen["entries"]["m00003"] = frozen_all["entries"]["m00003"]
    with pytest.raises(ValueError, match="excluded from the approved scope"):
        SnapshotMedia(cohort, "cohort", frozen, tmp_path)


def test_local_run_reuses_real_engine_code_with_fixture_adapters(tmp_path, monkeypatch, cohort):
    frozen = create_media(tmp_path, cohort)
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
    report = evaluate(cohort, "cohort", first, second, po_manifest(cohort))
    for result in (first, second):
        assert [row["classification"] for row in result["rows"]] == ["FIX", "FIX", None]
        assert result["rows"][0]["source_used"] == "thumbnail"
        assert result["rows"][0]["errors"] == ["MEDIA_ERROR"]
        assert result["rows"][2]["errors"] == ["NO_DECODABLE_MEDIA"]
        assert result["timing"]["processing_seconds"] > 0
    assert report["label_sets"]["original"]["paired_classified"]["v1"]["raw"]["total"] == 2


def test_authorized_download_reuses_deduplicated_cache_and_keeps_offline_default(tmp_path, monkeypatch, cohort):
    cohort["entries"][2]["source"]["designs"] = cohort["entries"][0]["source"]["designs"]
    create_media(tmp_path, cohort)
    transport = Mock()
    transport.fetch.return_value = ((tmp_path / "m00002.png").read_bytes(), "image/png")
    factory = Mock(return_value=transport)
    monkeypatch.setattr(media_snapshot, "ApprovedMedia", factory)
    approved = dict(scope(), fetch_approval_ref="fixture approval", fetch_hosts=["test.invalid"])
    freeze(cohort, "cohort", approved, tmp_path)
    factory.assert_not_called()
    with pytest.raises(ValueError, match="source approval"):
        freeze(cohort, "cohort", scope(), tmp_path, fetch_missing=True)
    result = freeze(cohort, "cohort", approved, tmp_path, fetch_missing=True)
    assert result["entries"]["m00001"]["status"] == "available"
    transport.fetch.assert_called_once_with("https://test.invalid/missing")
    transport.fetch.reset_mock()
    assert freeze(cohort, "cohort", approved, tmp_path, fetch_missing=True) == result
    transport.fetch.assert_not_called()
    (tmp_path / "m00001.asset").unlink()
    result = freeze(cohort, "cohort", dict(approved, fetch_hosts=["other.invalid"]), tmp_path, fetch_missing=True)
    assert result["entries"]["m00001"]["reason"] == "not_authorized"
    transport.fetch.assert_not_called()
    transport.fetch.return_value = (b"not an image", "image/png")
    result = freeze(cohort, "cohort", approved, tmp_path, fetch_missing=True)
    assert result["entries"]["m00001"]["reason"] == "corrupt" and not (tmp_path / "m00001.asset").exists()


def test_download_diagnostics_and_atomic_cache_publication(tmp_path, monkeypatch, cohort):
    create_media(tmp_path, cohort)
    transport = Mock()
    approved = dict(scope(), fetch_approval_ref="fixture approval", fetch_hosts=["test.invalid"])
    monkeypatch.setattr(media_snapshot, "ApprovedMedia", lambda *_: transport)
    for error, reason in ((MediaResponseError("not_found", "gone"), "not_found"),
                          (MediaResponseError("too_large", "oversized"), "too_large"),
                          (MediaResponseError("access_denied", "forbidden"), "access_denied"),
                          (MediaAccessError("redirect blocked"), "not_authorized"),
                          (TimeoutError(), "timeout")):
        transport.fetch.side_effect = error
        result = freeze(cohort, "cohort", approved, tmp_path, fetch_missing=True)
        assert result["entries"]["m00001"] == {"status": "unavailable", "reason": reason}
    transport.fetch.side_effect = None
    payload = (tmp_path / "m00002.png").read_bytes()
    transport.fetch.return_value = (payload, "image/png")

    def interrupt(source, target):
        assert source.read_bytes() == payload and not target.exists()
        raise OSError("simulated interruption before publication")

    monkeypatch.setattr(media_snapshot.os, "replace", interrupt)
    with pytest.raises(OSError, match="interruption"):
        freeze(cohort, "cohort", approved, tmp_path, fetch_missing=True)
    assert not (tmp_path / "m00001.asset").exists()
    assert not list(tmp_path.glob(".c08-download-*"))


def test_gpu_kit_verified_label_free_pack_native_resume_and_local_evaluation(tmp_path, monkeypatch, cohort):
    media_dir = tmp_path / "media"
    media_dir.mkdir()
    frozen = create_media(media_dir, cohort)
    media_hash = sha256(json_bytes(frozen))
    approval = dict(version=1, provider="kaggle", provider_permitted=True, run_approval_ref="fixture run",
                    data_approval_ref="fixture data", cohort_sha256="cohort", media_sha256=media_hash,
                    transfer=["rows", "media", "checkpoints", "predictions"])
    root = tmp_path / "bundle"
    with pytest.raises(ValueError, match="Explicit Kaggle"):
        gpu_bundle.pack(cohort, "cohort", frozen, media_hash, media_dir, dict(approval, provider_permitted=False), root)
    assert not root.exists()
    empty = freeze(cohort, "cohort", dict(scope(), eligible=[]), media_dir)
    empty_hash = sha256(json_bytes(empty))
    with pytest.raises(ValueError, match="no available media"):
        gpu_bundle.pack(cohort, "cohort", empty, empty_hash, media_dir, dict(approval, media_sha256=empty_hash), root)
    assert not root.exists()
    bundle = gpu_bundle.pack(cohort, "cohort", frozen, media_hash, media_dir, approval, root)
    digest = bundle["bundle_sha256"]
    assert bundle["media_files"] == 2
    data = (root / "input.json").read_text()
    assert all(word not in data for word in ("weight", "original_human", "historical_v1", "test.invalid/"))
    assert len(json.loads(data)["entries"]) == 3
    assert "gpu_worker" not in data and not (root / "verification/c08/scoring.py").exists()
    command = subprocess.run([sys.executable, "-E", "run.py", "--help"], cwd=root, check=True, capture_output=True)
    assert b"--ticket" in command.stdout
    with pytest.raises(ValueError, match="bundle SHA-256"):
        gpu_worker.load_bundle(root, "bad")
    blob = next((root / "blobs").iterdir())
    intact = blob.read_bytes()
    blob.write_bytes(b"changed")
    with pytest.raises(ValueError, match="frozen SHA-256"):
        gpu_worker.load_bundle(root, digest)
    blob.write_bytes(intact)

    torch = SimpleNamespace(cuda=SimpleNamespace(synchronize=Mock()))
    monkeypatch.setitem(sys.modules, "torch", torch)
    monkeypatch.setenv("HF_HUB_OFFLINE", "0")
    monkeypatch.setenv("TRANSFORMERS_OFFLINE", "0")
    monkeypatch.setattr(gpu_worker, "prepare_runtime", lambda *_: {"fixture": True})
    monkeypatch.setattr(gpu_worker, "environment", lambda *_, **__: {"gpu": 0})
    calls = []

    def runtime(config, legacy):
        def infer(*_args, **_kwargs):
            calls.append(legacy)
            return ({"label": "fixed", "confidence": 0.9}, "") if legacy else verdict()
        qwen = SimpleNamespace(oom_error=MemoryError, infer=infer) if legacy else model(infer)
        return Runtime((qwen,), helpers(), (0,))

    monkeypatch.setattr(gpu_worker, "load_runtime", runtime)
    # Exercise checkpoint publication with a WAL-backed V2 database.
    from product_classifier import engine_v2

    original_connection = engine_v2._connection
    wal_folders = set()

    def wal_connection(folder):
        db = original_connection(folder)
        if folder not in wal_folders:
            db.execute("PRAGMA journal_mode=WAL")
            wal_folders.add(folder)
        return db

    monkeypatch.setattr(engine_v2, "_connection", wal_connection)
    ledger = {"bundle_sha256": digest, "row_count": 3, "max_rows": 2,
              "arms": {arm: {"pending": None, "accepted": []} for arm in ("v1", "v2")}}
    finals = []
    for arm in ("v1", "v2"):
        ticket = attempt_ledger.reserve(ledger, arm, 2)
        with pytest.raises(ValueError, match="outstanding attempt"):
            attempt_ledger.reserve(ledger, arm)
        first = tmp_path / ticket["output"]
        summary = gpu_worker.attempt(root, digest, arm, first, 2, ticket=ticket)
        assert summary["status"] == "PARTIAL" and summary["processed"] == 2
        assert summary["predictions_sha256"] is None
        assert not (first / "predictions.json").exists()
        attempt_ledger.accept(ledger, arm, first, summary["attempt_sha256"])
        with pytest.raises(ValueError, match="row budget"):
            attempt_ledger.reserve(ledger, arm, 1)
        ticket = attempt_ledger.reserve(ledger, arm)
        last = tmp_path / ticket["output"]
        with pytest.raises(ValueError, match="latest parent"):
            gpu_worker.attempt(root, digest, arm, last, 2, resume=first, resume_sha256=summary["attempt_sha256"],
                               ticket=dict(ticket, parent_checkpoint_sha256="obsolete"))
        with pytest.raises(ValueError, match="latest verified checkpoint"):
            attempt_ledger.accept(ledger, arm, first, summary["attempt_sha256"])
        with pytest.raises(ValueError, match="Resume attempt SHA-256"):
            gpu_worker.attempt(root, digest, arm, last, 2, resume=first, resume_sha256="invalid")
        checkpoint = next(first.glob("checkpoint.*"))
        data = checkpoint.read_bytes()
        if arm == "v2":
            sources = [row["source"] for row in json.loads((root / "input.json").read_bytes())["entries"]]
            assert len(inspect_checkpoint(checkpoint, {"qwen_devices": [0], "input_sha256": media_hash},
                                          sources, "PARTIAL")[1]) == 2
            with pytest.raises(ValueError, match="execution fingerprint"):
                inspect_checkpoint(checkpoint, {"qwen_devices": [0], "input_sha256": "alias-input-hash"},
                                   sources, "PARTIAL")
        checkpoint.write_bytes(data + b"changed")
        with pytest.raises(ValueError, match="matching partial checkpoint"):
            gpu_worker.attempt(root, digest, arm, last, 2, resume=first, resume_sha256=summary["attempt_sha256"])
        checkpoint.write_bytes(data)
        summary2 = gpu_worker.attempt(root, digest, arm, last, 2, resume=first,
                                      resume_sha256=summary["attempt_sha256"], ticket=ticket)
        assert summary2["status"] == "COMPLETED" and summary2["new_rows"] == 1
        assert attempt_ledger.accept(ledger, arm, last, summary2["attempt_sha256"])["processed"] == 3
        data = (last / "predictions.json").read_bytes()
        assert summary2["predictions_sha256"] == sha256(data)
        final, _ = read_document(last / "predictions.json", summary2["predictions_sha256"])
        assert final["chunk_boundaries"] == [2, 3]
        assert len(final["timing"]["setup_by_attempt"]) == 2
        with pytest.raises(ValueError, match="SHA-256 mismatch"):
            read_document(last / "predictions.json", "corrupt")
        finals.append(final)
    assert calls == [True, True, False, False]
    manifest = root / "bundle.json"
    verify_gpu_import(*finals, manifest)
    with pytest.raises(ValueError, match="require --gpu-bundle"):
        verify_gpu_import(*finals, None)
    tampered = [dict(result, input_sha256="wrong-input-for-both") for result in finals]
    with pytest.raises(ValueError, match="do not match the original local bundle"):
        verify_gpu_import(*tampered, manifest)
    result = evaluate(cohort, "cohort", *finals, po_manifest(cohort))
    assert result["label_sets"]["po_confirmed"]["v2"]["raw"]["failed"] == 1
    assert result["historical_v1_vs_v2"]["po_confirmed"]["v1"]["raw"]["coverage"] == 1
    assert result["runs"]["v2"]["timing"]["inference_seconds"] > 0
