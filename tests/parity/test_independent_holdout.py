"""Offline H01 coverage including the actual non-600-row remote worker stack."""

import json
import math
import random
import sys
import tarfile
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from openpyxl import load_workbook
from PIL import Image

from product_classifier.config import SOURCE_FIELDS
from product_classifier.policy_v2 import SYSTEM_PROMPT
from product_classifier.quality_v21 import CANDIDATES
from product_classifier.remote_artifacts import json_bytes, sha256
from product_classifier.runtime_v2 import Runtime
from tests.parity.test_engine_v2 import helpers, verdict
from verification.c08 import attempt_ledger, gpu_worker
from verification.c08.benchmark import read_document, write_document
from verification.c08.media_snapshot import SnapshotMedia, freeze, inventory
from verification.c09.kaggle_bootstrap import stage_and_verify
from verification.holdout import prepare
from verification.holdout.acquire import collect
from verification.holdout.amendment import FILE, FREEZE, LEAKAGE, METHOD, prepare_blind, verify_amendment
from verification.holdout.blind import agree, inspect_media, read_labels
from verification.holdout.evaluate import evaluate, intervals, replicate_weights, section
from verification.holdout.sampling import ARMS, frame, sample, validate_design


def product(i, provider, historical, url="", thumb=""):
    source = dict.fromkeys(SOURCE_FIELDS, "")
    source.update(provider=provider, title=f"=fixture {i}", product_type="Poster", size="A4", designs=url, thumbnail=thumb)
    return {"original_row_index": i, "source": source, "historical": historical}


def test_transitive_dedup_leakage_and_weights():
    development = [product(0, "p", "PER", "https://EXAMPLE.test/a")]
    extra = {"0": {"product_ids": ["SKU1"], "byte_hashes": ["a" * 64], "pixel_hashes": ["b" * 64]},
             "3": {"product_ids": ["SKU1"]}, "4": {"byte_hashes": ["a" * 64]},
             "5": {"pixel_hashes": ["b" * 64]}}
    rows = development + [product(1, "p", "PER", "http://example.test/a#x", "https://example.test/bridge"),
                          product(2, "p", "FIX", "https://example.test/bridge"),
                          *(product(i, "p", "PER") for i in range(3, 6)),
                          product(6, "p", "PER", "https://host.test/same"),
                          product(7, "q", "FIX", "https://host.test/same")]
    for i in range(8, 90):
        provider = "spokecustom" if i < 20 else "p" if i % 2 else "q"
        label = "FAILED" if i < 35 else "PER" if i % 3 else "FIX"
        rows.append(product(i, provider, label))
    canonical, audit = frame(rows, development, extra)
    assert audit["duplicate_clusters"] == 1 and audit["nonrepresentative_rows"] == 1
    assert audit["direct_url_overlap_rows"] == 1 and audit["transitive_overlap_rows"] == 1
    allocation = {"PER": 6, "FIX": 8, "FAILED": 10}
    cohort, protocol, reserves = sample(rows, development, extra, seed=123, allocation=allocation)
    assert (cohort, protocol, reserves) == sample(rows, development, extra, seed=123, allocation=allocation)
    assert len(cohort["entries"]) == 24 and protocol["strata"]["FAILED/spokecustom"]["n"] == 5
    assert protocol["population"] == len(canonical)
    assert math.isclose(sum(row["weight"] for row in cohort["entries"]), len(canonical))
    groups = validate_design(cohort["entries"], protocol)
    assert math.isclose(sum(replicate_weights(cohort["entries"], groups, protocol["strata"], random.Random(8))),
                        len(canonical))
    assert {row["original_row_index"] for row in cohort["entries"]}.isdisjoint(range(6))
    assert all(len(reserves[key]) == value["N"] - value["n"] for key, value in protocol["strata"].items())


def cache_for(cohort, digest, root, *, uniform=None):
    root.mkdir()
    urls, _ = inventory(cohort)
    for i, key in enumerate(urls.values()):
        if i < 3:
            color = uniform or (i + 40, 100, 80)
            Image.new("RGB", (6, 7), color).save(root / f"{key}.png")
    return freeze(cohort, digest, {"version": 1, "cohort_sha256": digest, "approval_ref": "fixture",
                                  "scope_note": "synthetic bytes", "eligible": "all_cohort_refs"}, root)


def run_cli(monkeypatch, work, *args):
    monkeypatch.setattr(sys, "argv", ["prepare", "--work", str(work), *map(str, args)])
    prepare.main()


def fill(path, choose):
    book = load_workbook(path)
    ws = book["Nhan"]
    ids = []
    for row in range(2, ws.max_row + 1):
        key = ws.cell(row, 1).value
        ids.append(key)
        ws.cell(row, 5, choose(key))
        ws.cell(row, 6, "fixture rationale")
    book.save(path)
    book.close()
    return ids


@pytest.mark.parametrize(("amended", "reference"), [(False, False), (True, False), (True, True)])
def test_h01_blind_lock_and_native_worker_paired_roundtrip(tmp_path, monkeypatch, capsys, amended, reference):
    work = tmp_path / "holdout"
    work.mkdir()
    old = product(0, "P", "PER", "https://test.invalid/dev")
    dev = {"entries": [dict(old, job_row_index=0, sample_id="dev-only")]}
    dev_path = tmp_path / "dev.json"
    write_document(dev_path, dev)
    dev_sha = read_document(dev_path)[1]
    dev_root = tmp_path / "dev-media"
    dev_snapshot = cache_for(dev, dev_sha, dev_root, uniform=(1, 2, 3))
    dev_media_path = tmp_path / "dev-media.json"
    write_document(dev_media_path, dev_snapshot)
    dev_index_path = tmp_path / "index.json"
    dev_media = SnapshotMedia(dev, dev_sha, dev_snapshot, dev_root)
    write_document(dev_index_path, prepare.media_index(dev, dev_media, {}))
    rows = [old, *(product(i, "P", "FIX", f"https://test.invalid/{i}" if i < 4 else "") for i in range(1, 5))]
    cohort, protocol, _ = sample(rows, [old], {}, seed=42, allocation={"PER": 0, "FIX": 4, "FAILED": 0},
                                 source_sha256={"development": dev_sha, "development_media": read_document(dev_media_path)[1],
                                                "fingerprint_index": read_document(dev_index_path)[1]})
    write_document(work / "cohort.json", cohort)
    write_document(work / "protocol.json", protocol)
    digest = read_document(work / "cohort.json")[1]
    media_dir = tmp_path / "media"
    media = cache_for(cohort, digest, media_dir)
    if amended:
        (media_dir / "m00001.png").write_bytes((dev_root / "m00001.png").read_bytes())
        media = freeze(cohort, digest, media["authorization_scope"], media_dir)
    write_document(work / "media.json", media)
    def strict_blind():
        run_cli(monkeypatch, work, "blind", "--development", dev_path, "--dev-media", dev_media_path,
                "--dev-media-dir", dev_root, "--media-dir", media_dir, "--embed-previews")

    if amended:
        with pytest.raises(SystemExit):
            strict_blind()
        assert "Media overlaps development" in capsys.readouterr().err
        assert not (work / "label-A.xlsx").exists()
        write_document(work / FILE, {"version": 1, "method": METHOD, "replacement": False,
                                    "cohort_sha256": digest, "protocol_sha256": read_document(work / "protocol.json")[1]})
        result = prepare_blind(work, dev_path, dev_media_path, dev_root, media_dir, fingerprint_index=dev_index_path)
        assert result["groups"] == {"confirmed_overlap": 1, "no_detected_overlap": 2, "insufficient_media": 1}
        assert (work / "label-A-package.zip").exists() and (work / "label-B-package.zip").exists()
        saved = (work / LEAKAGE).read_bytes()
        (work / LEAKAGE).write_bytes(saved + b" ")
        with pytest.raises(ValueError, match="changed after freeze"):
            verify_amendment(work)
        (work / LEAKAGE).write_bytes(saved)
    else:
        strict_blind()
    preview, preview_sha = read_document(work / "preview.json")
    absent = next(key for key, refs in preview["rows"].items() if not refs)
    dispute = next(key for key, refs in preview["rows"].items() if refs)
    a = work / "label-A.xlsx"
    b = work / "label-B.xlsx"
    with pytest.raises(ValueError, match="Missing/invalid"):
        read_labels(a, preview["rows"])
    book = load_workbook(a)
    ws = book["Nhan"]
    assert ws["B2"].data_type == "s" and ws["B2"].value.startswith("=")
    assert "weight" not in [cell.value for cell in ws[1]]
    assert len(ws.data_validations.dataValidation) == 1
    assert len(book["Xem nhanh"]._images) == 3
    assert [cell.value for cell in book["Xem nhanh"][1]] == ["Holdout_ID", "Nguon", "Anh xem nhanh"]
    book.close()
    order_a = fill(a, lambda key: "UNABLE_NO_MEDIA" if key == absent else "FIX")
    order_b = fill(b, lambda key: "UNABLE_NO_MEDIA" if key == absent else "PER" if key == dispute else "FIX")
    assert order_a != order_b
    if reference:
        with pytest.raises(ValueError, match="disagree by Holdout_ID"):
            prepare.reference_labels(work)
        fill(a, lambda key: "UNABLE_NO_MEDIA" if key == absent else "PER" if key == dispute else "FIX")
        assert prepare.reference_labels(work, "fixture PO review")["provenance"]["status"] == "single_human_reviewed"
        run_cli(monkeypatch, work, "reference-labels")
        assert not (work / "agreement.json").exists()
    else:
        run_cli(monkeypatch, work, "disagreements")
        assert read_document(work / "agreement.json")[0]["observed_agreement"] == .75
        assert agree(read_labels(a, preview["rows"]), read_labels(b, preview["rows"]))["cohens_kappa"] > 0
        assert fill(work / "adjudication.xlsx", lambda _: "PER") == [dispute]
        run_cli(monkeypatch, work, "adjudicate", "--adjudicator", "fixture third reader")
    assert read_document(work / "labels.json")[0]["preview_sha256"] == preview_sha
    run_cli(monkeypatch, work, "lock")
    docs, lock_sha = prepare.verify_lock(work)
    original = (work / "labels.json").read_bytes()
    (work / "labels.json").write_bytes(original + b" ")
    with pytest.raises(ValueError, match="changed after"):
        prepare.verify_lock(work)
    (work / "labels.json").write_bytes(original)
    if reference:
        with pytest.raises(SystemExit):
            run_cli(monkeypatch, work, "reference-labels", "--po-review-reference", "fixture PO review")
        local = tmp_path / "local-stage"
        run_cli(monkeypatch, work, "pack", "--local-stage", "--media-dir", media_dir, "--out", local)
        local_manifest, local_sha = read_document(local / "bundle.json")
        assert local_manifest["local_stage"] and local_manifest["approval_sha256"] is None
        with pytest.raises(ValueError):
            gpu_worker.load_bundle(local, local_sha)
        monkeypatch.setattr(sys, "argv", ["ledger", "--bundle", str(local / "bundle.json"), "reserve", "v2"])
        with pytest.raises(SystemExit):
            attempt_ledger.main()
        assert "local staging bundle" in capsys.readouterr().err
        assert not (local / "attempt-ledger.json").exists()
    approval = tmp_path / "approval.json"
    write_document(approval, {"version": 1, "provider": "kaggle", "provider_permitted": True,
                              "cohort_sha256": digest, "media_sha256": docs["media.json"][1],
                              "holdout_lock_sha256": lock_sha, "run_approval_ref": "fixture",
                              "data_approval_ref": "fixture", "transfer": ["rows", "media", "checkpoints", "predictions"]})
    bundle_path = tmp_path / "gpu"
    run_cli(monkeypatch, work, "pack", "--approval", approval, "--media-dir", media_dir, "--out", bundle_path)
    bundle, bundle_sha = read_document(bundle_path / "bundle.json")
    assert bundle["row_count"] == 4 and bundle["holdout_lock_sha256"] == lock_sha
    packed = json.loads((bundle_path / "input.json").read_bytes())
    assert all(set(row) == {"sample_id", "original_row_index", "job_row_index", "source"} for row in packed["entries"])
    assert not (bundle_path / "labels.json").exists()
    archive = tmp_path / "bundle.tar"
    with tarfile.open(archive, "w") as tar:
        tar.add(bundle_path, arcname=".")
    stage_and_verify(archive, tmp_path / "staged", bundle_sha)
    stage_and_verify(bundle_path, tmp_path / "unpacked", bundle_sha)

    class Qwen:
        system_prompt = SYSTEM_PROMPT
        oom_error = MemoryError

        def generate(self, *_args, **_kwargs):
            prompts.append(self.system_prompt)
            return verdict("PER" if self.system_prompt == CANDIDATES["B"].prompt else "FIX")

    prompts = []
    monkeypatch.setitem(sys.modules, "torch", SimpleNamespace(cuda=SimpleNamespace(synchronize=Mock())))
    monkeypatch.setenv("HF_HUB_OFFLINE", "0")
    monkeypatch.setenv("TRANSFORMERS_OFFLINE", "0")
    monkeypatch.setattr(gpu_worker, "prepare_runtime", lambda *_: {"fixture": True})
    monkeypatch.setattr(gpu_worker, "environment", lambda *_, **__: {"gpu": 0})
    monkeypatch.setattr(gpu_worker, "load_runtime", lambda *_a, **_k: Runtime((Qwen(),), helpers(), (0,)))
    results = {}
    manifest = bundle_path / "bundle.json"
    monkeypatch.setattr(sys, "argv", ["ledger", "--bundle", str(manifest), "reserve", "v2-B2"])
    with pytest.raises(SystemExit):
        attempt_ledger.main()
    capsys.readouterr()
    for lane in ARMS:
        monkeypatch.setattr(sys, "argv", ["ledger", "--bundle", str(manifest), "reserve", lane])
        attempt_ledger.main()
        ticket = json.loads(capsys.readouterr().out)
        assert ticket["max_rows"] == 4
        out = tmp_path / ticket["output"]
        status = gpu_worker.attempt(bundle_path, bundle_sha, "v2", out, 4, ticket=ticket)
        assert status["status"] == "COMPLETED" and status["processed"] == 4
        monkeypatch.setattr(sys, "argv", ["ledger", "--bundle", str(manifest), "accept", lane, "--output",
                                         str(out), "--sha256", status["attempt_sha256"]])
        attempt_ledger.main()
        capsys.readouterr()
        results[lane] = read_document(out / "predictions.json", status["predictions_sha256"])[0]
    assert len(prompts) == 6 and len(set(prompts)) == 2
    report = evaluate(docs, lock_sha, bundle, bundle_sha, results)
    if reference:
        assert "agreement" not in report
        assert report["label_provenance"]["status"] == "ai_generated_unreviewed"
        assert "unknown_label_bounds" in report["overall"]["v2"]["raw"]
    assert report["unlabelable"] == 1
    assert report["overall"]["v2"]["raw"]["submitted_coverage"] == .75
    assert report["overall"]["v2"]["raw"]["known_label_total"] == 3
    assert report["overall"]["paired_rows"] == 3
    assert report["overall"]["v2-B"]["raw"]["confusion"]["TP"] == 1
    assert report["overall"]["v2"]["raw"]["confusion"]["TP"] == 0
    assert report["intervals"]["B_minus_V2"]["coverage"]["ci95"] == [0, 0]
    if amended:
        assert FREEZE in docs
        assert report["scope"] == "full_operational_sample"
        screened = report["leakage_domains"]["screened_descriptive"]
        assert screened["rows"] == screened["original_weight_mass"] == 2
        assert screened["metrics"]["v2"]["raw"]["submitted"] == 2
    results["v2-B"]["candidate"] = "B2"
    with pytest.raises(ValueError, match="Incompatible"):
        evaluate(docs, lock_sha, bundle, bundle_sha, results)
    results["v2-B"]["candidate"] = "B"
    results["v2-B"]["media_sha256"] = "wrong"
    with pytest.raises(ValueError, match="Incompatible"):
        evaluate(docs, lock_sha, bundle, bundle_sha, results)


def test_post_freeze_byte_and_reencoded_pixel_leakage(tmp_path):
    left = {"entries": [dict(product(0, "P", "PER", "https://test.invalid/first"),
                             job_row_index=0, sample_id="dev")]}
    right = {"entries": [dict(product(1, "P", "PER", "https://test.invalid/other"),
                              job_row_index=0, sample_id="H1")]}
    a, b = tmp_path / "a", tmp_path / "b"
    x, y = (cache_for(cohort, name, root, uniform=(1, 2, 3))
            for cohort, name, root in ((left, "left", a), (right, "right", b)))
    index = prepare.media_index(left, SnapshotMedia(left, "left", x, a), {"1": ["source-SKU"]},
                                {"2": {"byte_hashes": ["a" * 64]}})
    assert index["0"]["byte_hashes"] == [x["entries"]["m00001"]["sha256"]]
    assert index["1"]["product_ids"] == ["source-SKU"] and index["2"]["byte_hashes"] == ["a" * 64]
    with pytest.raises(ValueError, match="overlaps development"):
        inspect_media(right, SnapshotMedia(left, "left", x, a), SnapshotMedia(right, "right", y, b))
    Image.new("RGB", (6, 7), (1, 2, 3)).save(b / "m00001.png", compress_level=0)
    y = freeze(right, "right", y["authorization_scope"], b)
    assert x["entries"]["m00001"]["sha256"] != y["entries"]["m00001"]["sha256"]
    with pytest.raises(ValueError, match="overlaps development"):
        inspect_media(right, SnapshotMedia(left, "left", x, a), SnapshotMedia(right, "right", y, b))


def test_cross_product_duplicates_are_reported_and_excluded_only_from_screened():
    from verification.holdout.blind import leakage_report
    from verification.holdout.evaluate import amended_sections

    rows = [{"sample_id": sample_id, "source": {"designs": url, "thumbnail": ""}, "weight": weight}
            for sample_id, url, weight in (("H1", "a", 3), ("H2", "b", 4), ("H3", "c", 2))]
    dev, media = object(), object()
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr("verification.holdout.blind.fingerprints",
                      lambda source: {} if source is dev else {"a": ("aa", ("px",)), "b": ("bb", ("px",)),
                                                               "c": ("cc", ("other",))})
        report = leakage_report({"entries": rows}, dev, media)
    assert report["counts"] == {"no_detected_overlap": 3}
    assert report["within_holdout_groups"] == [{"kind": "pixel", "sha256": "px", "products": ["H1", "H2"]}]
    predictions = [{"classification": "PER", "errors": []}] * 3
    sections = amended_sections(rows, ["PER"] * 3, [predictions, predictions], report)
    assert sections["screened_descriptive"]["original_weight_mass"] == 2
    assert sections["within_holdout_duplicate"]["original_weight_mass"] == 7


def test_h02_collection_checks_sampling_confirmation_before_access(tmp_path):
    row = dict(product(1, "P", "FIX", "http://test.invalid/legacy"), job_row_index=0, sample_id="H001")
    cohort = {"entries": [row]}
    protocol = {"po_sampling_reference": "fixture-sampling"}
    scope = {"version": 1, "cohort_sha256": "fixture-hash", "approval_ref": "fixture-media",
             "scope_note": "test cache only", "eligible": "all_cohort_refs"}
    with pytest.raises(ValueError, match="written PO confirmation"):
        collect(cohort, protocol, "fixture-hash", scope, tmp_path)
    scope["sampling_confirmation"] = {"reference": "fixture-sampling", "evidence_reference": "fixture-record"}
    scope["fetch_approval_ref"] = "fixture-fetch"
    scope["fetch_hosts"] = ["test.invalid"]
    manifest = collect(cohort, protocol, "fixture-hash", scope, tmp_path, fetch=True)
    assert manifest["entries"]["m00001"] == {"status": "unavailable", "reason": "not_authorized"}
    Image.new("RGB", (5, 5)).save(tmp_path / "m00001.png")
    manifest = collect(cohort, protocol, "fixture-hash", scope, tmp_path, fetch=True)
    assert manifest["entries"]["m00001"]["status"] == "available"


def test_unknown_bounds_and_technical_failures_are_separate():
    rows = [{"weight": 2}, {"weight": 3}, {"weight": 5}]
    labels = ["PER", "FIX", "UNABLE_NO_MEDIA"]
    records = [{"classification": "PER", "errors": []},
               {"classification": None, "errors": ["NO_VALID_INFERENCE"]},
               {"classification": None, "errors": ["NO_DECODABLE_MEDIA"]}]
    report = section(rows, labels, [records, records])
    stats = report["v2-B"]["weighted"]
    assert stats["known_label_total"] == 5 and stats["submitted"] == 10
    assert stats["failed_by_cause"] == {"media_unavailable": 5, "inference_or_runtime_error": 3}
    assert stats["unknown_label_bounds"]["all_cohort"] == {"accuracy": [.2, .2], "recall": [2/7, 1]}


def test_stratified_paired_intervals_are_repeatable_and_non_degenerate():
    old = product(0, "p", "FIX")
    rows = [old, *(product(i, "p", "FIX") for i in range(1, 21))]
    cohort, proto, _ = sample(rows, [old], {}, seed=1, allocation={"PER": 0, "FIX": 5, "FAILED": 0})
    labels = ["PER", "PER", "FIX", "FIX", "FIX"]
    first = [{"classification": label, "errors": []} for label in ("FIX", "FIX", "FIX", "FIX", "PER")]
    second = [{"classification": label, "errors": []} for label in ("PER", "FIX", "FIX", "PER", "PER")]
    args = (cohort["entries"], labels, [first, second], proto)
    report = intervals(*args)
    assert report == intervals(*args)
    delta = report["B_minus_V2"]["conditional.accuracy"]
    assert delta["estimate"] == 0 and delta["valid_replicates"] == 2000
    assert delta["ci95"][0] < 0 < delta["ci95"][1]
