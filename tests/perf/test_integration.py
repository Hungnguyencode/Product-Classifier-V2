"""Fast engine through the real worker, client verification, Resume and export paths (offline fakes)."""

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from parity import test_final_verification as c07
from product_classifier import production_worker
from product_classifier.engine_v2 import ClassificationEngine, EngineConfig, _connection, _metadata
from product_classifier.fast_v2 import FastClassificationEngine, FastConfig, RouterConfig
from product_classifier.runtime_v2 import Runtime

from .fakes import FakeQwen, helpers, media, row, runtime

ROOT = Path(__file__).resolve().parents[2]


class FastKaggle(c07.OfflineKaggle):
    """Same offline Kaggle harness, but the worker builds the opt-in fast engine."""

    built = 0

    def __init__(self, folder, monkeypatch):
        FastKaggle.built = 0
        super().__init__(folder, monkeypatch)
        monkeypatch.setenv("PC_ENGINE", "fast")
        monkeypatch.setattr(production_worker, "make_engine", self.fast_engine)

    def fast_engine(self, *args, **kwargs):
        def generate(_, context, **_kwargs):
            self.inferences.append(context)
            return (c07.verdict("PER", evidence=("personal_text",)) if "personal-text print" in context
                    else c07.verdict())

        FastKaggle.built += 1
        assert "runtime_factory" not in kwargs
        worker = c07.model(generate)
        worker.generate_batch = lambda images, contexts, **kw: [generate(None, c, **kw) for c in contexts]
        return FastClassificationEngine(*args, **kwargs, runtime_factory=lambda _c: Runtime((worker,), c07.helpers(), (0,)))


def test_worker_two_attempts_resume_verify_and_export_with_the_fast_engine(tmp_path, monkeypatch):
    # The client verifies fast-engine checkpoints with the frozen engine's signature: same result as V2 path.
    monkeypatch.setattr(c07, "OfflineKaggle", FastKaggle)
    c07.test_c07_two_attempts_through_c05_worker_and_five_exports(tmp_path, monkeypatch)
    assert FastKaggle.built == 2  # Both attempts really ran on the fast engine.


def test_opt_in_defaults_to_the_frozen_engine():
    source = (ROOT / "src/product_classifier/production_worker.py").read_text(encoding="utf-8")
    assert 'os.environ.get("PC_ENGINE", "v2").strip() == "fast"' in source and "else ClassificationEngine(" in source


@pytest.mark.parametrize("tests", [["tests/parity/test_modal_background.py", "tests/parity/test_large_media_recovery.py",
                                    "tests/parity/test_modal_serialization.py"]])
def test_modal_background_pause_resume_and_failed_recovery_suites_pass_with_the_fast_engine(tests):
    env = dict(os.environ, PC_ENGINE="fast")
    done = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *tests], cwd=ROOT,
                          env=env, capture_output=True, text=True, timeout=280)
    assert done.returncode == 0, done.stdout[-1500:]


def finish(engine, job):
    while engine.status(job)["state"] in ("STARTING", "RUNNING"):
        time.sleep(0.01)


def test_engine_and_decision_policy_are_recorded_and_mixed_policies_are_refused(tmp_path):
    config = EngineConfig(media_revision="sha")
    fast = FastClassificationEngine(tmp_path, load_row=media, config=config,
                                    runtime_factory=lambda _: runtime(FakeQwen(batched=True)))
    job = fast.start([row(f"fix {i}") for i in range(6)], max_rows=2)
    finish(fast, job)
    with _connection(tmp_path / job) as db:
        meta = _metadata(db)
    record = meta["engines"][0]
    assert record["kind"] == "fast" and record["engine_version"] == "fast-v2-1"
    assert record["decision_policy"] == "model-only" and record["policy_version"]
    # Resuming under the same policy keeps one record; a different engine appears in the history, not silently.
    fast.resume(job)
    finish(fast, job)
    with _connection(tmp_path / job) as db:
        assert len(_metadata(db)["engines"]) == 1
    # A different decision policy must not continue the same job.
    other = job
    with _connection(tmp_path / other) as db, db:
        meta = _metadata(db)
        meta["engines"][0]["decision_policy"] = "router-active:deadbeef"
        db.execute("UPDATE job SET meta = ?", (json.dumps(meta),))
    with pytest.raises(ValueError, match="decision policy"):
        fast.resume(other)


def test_active_router_changes_the_signature_so_the_client_check_rejects_mixing(tmp_path):
    cal = {"validated": True, "calibration_set": "c", "test_set": "t", "fix_precision": 0.999, "routed_count": 500,
           "approved_by": "PO"}
    frozen = ClassificationEngine(tmp_path, load_row=media).signature
    hybrid = FastClassificationEngine(tmp_path, load_row=media,
                                      fast=FastConfig(router=RouterConfig(mode="active", calibration=cal)))
    assert hybrid.signature != frozen and hybrid.decision_policy.startswith("router-active:")


def test_modal_image_environment_is_unchanged_unless_fast_is_requested():
    source = (ROOT / "src/product_classifier/modal_app_entry.py").read_text(encoding="utf-8")
    rules = (ROOT / "src/product_classifier/deploy_config.py").read_text(encoding="utf-8")
    # Section 19 appended named profiles (pure data: complete variable sets) after the rules; the text checks below
    # concern the image rules only. Profile values are checked against these rules in test_release_candidate.
    rules = rules.split("# --- Named deployment profiles", 1)[0]
    # Section 18 moved the rules into deploy_config (shared with the Desktop's digest). Every PC_* key is still added
    # only when PC_ENGINE == "fast" (behaviour is also checked end to end by
    # test_precision_integration.test_desktop_fast_settings_reach_the_worker_image).
    assert '_FAST = deploy_config.wants_fast(os.environ)' in source
    assert 'return str(environ.get("PC_ENGINE", "")).strip() == "fast"' in rules
    assert rules.count("if not wants_fast(environ):" + chr(10) + "        return {}") == 2  # choices() and image_environment().
    assert 'FAST_IMAGE_ENV = deploy_config.image_environment(os.environ)' in source
    assert source.count("**FAST_IMAGE_ENV,") == 1 and source.count("**CONFIG_IMAGE_ENV,") == 1
    assert rules.count('"PC_ENGINE": "fast"') == 1 and '"PC_FAST_BATCH"' in rules
    assert "NUMERIC_ALLOWED = frozenset(str(n) for n in range(1, 33))" in rules  # Only a validated 1..32 batch size.


def test_parallel_weight_verification_checks_every_file_and_propagates_a_mismatch(tmp_path, monkeypatch):
    from product_classifier import production_worker

    revision = "a" * 40
    snapshot = tmp_path / "models--x" / "snapshots" / revision
    snapshot.mkdir(parents=True)
    names = [f"w{i}.safetensors" for i in range(5)]
    for name in names:
        (snapshot / name).write_bytes(b"x")
    seen = []

    def check(path, blobs, shared):
        seen.append(path.name)
        if path.name == "w3.safetensors":
            raise ValueError("Model cache checksum mismatch")

    monkeypatch.setattr(production_worker, "_verify_hf_file", check)
    with pytest.raises(ValueError, match="checksum"):
        production_worker._verify_hf_snapshot(snapshot, revision, workers=2)
    assert "w3.safetensors" in seen
    seen.clear()
    monkeypatch.setattr(production_worker, "_verify_hf_file", lambda path, b, s: seen.append(path.name))
    production_worker._verify_hf_snapshot(snapshot, revision, workers=3)
    assert sorted(seen) == names  # Nothing skipped.
