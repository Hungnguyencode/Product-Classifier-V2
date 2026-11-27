"""Targeted B2 prompt, bundle and evaluator regressions."""

import json
import sys
import tarfile

import pytest

from product_classifier.quality_v21 import CANDIDATES
from product_classifier.remote_artifacts import json_bytes, sha256
from tests.parity.test_quality_benchmark import cohort, create_media
from verification.c08 import attempt_ledger, gpu_bundle, gpu_worker
from verification.c09.kaggle_bootstrap import stage_and_verify
from verification.c10.evaluate import gates, transitions


def test_only_b2_prompt_changes_and_existing_candidate_hashes_remain():
    assert {key: CANDIDATES[key].identity["prompt"] for key in ("A", "B", "C")} == {
        "A": "775a6ae0eaa48b97b9db948eadc6e30d745e587637b413fbd1716e53690a506e",
        "B": "906b4f33859ea67834be987b960b27acef1424e590de467a4d2cb66971f7cf6c",
        "C": "5b4cc0c25781231b9aacddbc88c875d0dabbebbc98f8abbe3623bced7d400e5d",
    }
    b, b2 = (CANDIDATES[key] for key in ("B", "B2"))
    assert b2.identity["version"] == "v2.1-b2-1"
    assert b2.identity["prompt"] == "6bae29c69b0e7c225f18aad2e9734cb289d726a76415519fbb19ad5d9f094e58"
    assert "A name, illustrated athlete or number alone is inconclusive" in b2.prompt
    assert "personal group photograph can support PER without accompanying text" in b2.prompt
    for phrase in ("pet photo or cutout plausibly used as a keepsake", "hands, faces or example imagery on a mockup"):
        assert phrase in b.prompt and phrase in b2.prompt
    assert {key: b2.identity[key] for key in ("preprocessing", "parser")} == {
        key: b.identity[key] for key in ("preprocessing", "parser")
    }


def test_b2_full_bundle_binds_ledger_and_stages_tar_and_directory(tmp_path, monkeypatch, capsys, cohort):
    media_dir = tmp_path / "media"
    media_dir.mkdir()
    seeds = cohort["entries"]
    cohort["entries"] = [dict(seeds[i % len(seeds)], job_row_index=i,
                              original_row_index=i, sample_id=f"fixture-{i}") for i in range(600)]
    snapshot = create_media(media_dir, cohort)
    media_sha = sha256(json_bytes(snapshot))
    approval = {"version": 1, "provider": "kaggle", "provider_permitted": True, "run_approval_ref": "fixture",
                "data_approval_ref": "fixture", "cohort_sha256": "cohort", "media_sha256": media_sha,
                "transfer": ["rows", "media", "checkpoints", "predictions"]}
    root = tmp_path / "bundle"
    packed = gpu_bundle.pack(cohort, "cohort", snapshot, media_sha, media_dir, approval, root, candidate="B2")
    manifest = root / "bundle.json"
    bundle = json.loads(manifest.read_bytes())
    assert packed["rows"] == 600 and bundle["candidate_policy"] == CANDIDATES["B2"].identity
    assert "weight" not in (root / "input.json").read_text(encoding="utf-8")
    assert not (root / "attempt-ledger.json").exists()
    archive = tmp_path / "bundle.tar"
    with tarfile.open(archive, "w") as tar:
        tar.add(root, arcname=".")
    for index, source in enumerate((root, archive)):
        staged = stage_and_verify(source, tmp_path / f"staged-{index}", packed["bundle_sha256"])
        assert staged["row_count"] == 600
    monkeypatch.setattr(sys, "argv", ["ledger", "--bundle", str(manifest), "reserve", "v2-B2", "--max-rows", "600"])
    attempt_ledger.main()
    ticket = json.loads(capsys.readouterr().out)
    assert ticket["candidate_policy"] == bundle["candidate_policy"] and ticket["max_rows"] == 600
    with pytest.raises(ValueError, match="ticket and bound full-cohort bundle"):
        gpu_worker.attempt(root, packed["bundle_sha256"], "v2", tmp_path / ticket["output"], 600,
                           ticket=dict(ticket, candidate="B"))
    with pytest.raises(ValueError, match="ticket and bound full-cohort bundle"):
        gpu_worker.attempt(root, packed["bundle_sha256"], "v2", tmp_path / ticket["output"], 599,
                           ticket=ticket)


def test_final_gate_boundaries_and_a11_transition_counts():
    def metrics(f1, precision=0.95, recall=0.55, accuracy=0.8, coverage=0.94):
        return {"weighted": {"conditional": {"f1": f1, "precision": precision},
                             "all_cohort": {"recall": recall, "accuracy": accuracy}},
                "raw": {"coverage": coverage}}

    baseline, eligible = metrics(0.7092245358), metrics(0.71)
    assert all(gates(baseline, eligible, 5).values()) and all(gates(baseline, eligible, 7).values())
    for proposed in (metrics(0.70922454), metrics(0.71, precision=0.94999), metrics(0.71, recall=0.54),
                     metrics(0.71, accuracy=0.79), metrics(0.71, coverage=0.93)):
        assert not all(gates(baseline, proposed, 6).values())
    assert not all(gates(baseline, eligible, 7.01).values())
    truth = ["PER"] * 81 + ["FIX"]
    rows = [{"weight": 2}] * len(truth)
    v2 = [{"classification": label} for label in (["PER"] * 29 + ["FIX"] * 51 + ["PER", "FIX"])]
    b = [{"classification": label} for label in (["FIX"] * 80 + ["PER", "FIX"])]
    b2 = [{"classification": "PER"}] + b[1:29] + [{"classification": "PER"}] + b[30:80] + [
        {"classification": "FIX"}, {"classification": "PER"},
    ]
    results = transitions(rows, truth, v2, b, b2)
    assert results["b_regressions"]["recovered"]["weight"] == 2
    assert results["persistent_false_negatives"]["recovered"]["rows"] == 1
    assert results["new_false_positives_vs_b"]["rows"] == 1
    assert results["new_false_negatives_vs_b"]["rows"] == 1
