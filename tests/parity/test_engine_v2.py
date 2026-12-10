import json
import sqlite3
import sys
import time
from dataclasses import replace
from threading import Barrier, Event, Lock
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from product_classifier.classifier_v2 import ClassifierV2
from product_classifier.engine_v2 import ClassificationEngine, EngineConfig
from product_classifier.io import prepare_export_rows
from product_classifier.policy_v2 import parse_assessment
from product_classifier.runtime_v2 import Runtime, RuntimeConfig, load_runtime, select_devices
from verification.c04.benchmark import differences


class OutOfMemory(RuntimeError):
    pass


def model(side_effect=None):
    return SimpleNamespace(oom_error=OutOfMemory, empty_cache=Mock(),
                           generate=Mock(side_effect=side_effect, return_value=verdict()))


def verdict(label="FIX", *, review=False, evidence=("generic_design",)):
    return json.dumps({"classification": label, "confidence": 0.8, "needs_review": review, "evidence": evidence})


def row(title="fixture", *, product_type="print"):
    return dict(provider="", title=title, product_type=product_type, size="", thumbnail="", designs="fixture")


def art(token=b"pixel", source="design"):
    image = SimpleNamespace(size=(1, 1), tobytes=lambda: token)
    return {"image": image, "source": source}


def fetch(*artworks, errors=()):
    return {"artworks": artworks, "errors": errors}


def helpers(*, ocr="synthetic text", faces=1, clip="portrait"):
    return (SimpleNamespace(read=Mock(return_value=ocr)), SimpleNamespace(count=Mock(return_value=faces)),
            SimpleNamespace(score=Mock(return_value=({}, clip, 0.8))))


@pytest.mark.parametrize("payload", [
    [], {"classification": "uncertain", "confidence": 0.4, "needs_review": True, "evidence": []},
    {"classification": "PER", "confidence": True, "needs_review": False, "evidence": []},
    {"classification": "PER", "confidence": float("nan"), "needs_review": False, "evidence": []},
    {"classification": "FIX", "confidence": 0.5, "needs_review": "true", "evidence": []},
    {"classification": "FIX", "confidence": 0.5, "needs_review": True, "evidence": ["raw text"]},
])
def test_invalid_assessments_remain_technical(payload):
    assert parse_assessment(json.dumps(payload)) is None
    assert parse_assessment("incomplete data") is None


@pytest.mark.parametrize("label,evidence", [
    ("PER", "personal_photo"), ("PER", "personal_text"), ("PER", "personal_collage"),
    ("PER", "personal_subject"), ("FIX", "commercial_art"), ("FIX", "generic_design"),
    ("PER", "ambiguous"), ("FIX", "ambiguous"),
])
def test_evidence_does_not_replace_valid_model_label(label, evidence):
    classifier = ClassifierV2(helpers(faces=0))
    worker = model(lambda *args, **kwargs: verdict(label, evidence=(evidence,)))
    result, _ = classifier.classify(0, row(), fetch(art()), worker)
    assert result["classification"] == label
    # RC.27 triage: PER resting only on a name or subject is also sent to review (test_review_triage.py).
    assert result["needs_review"] is (evidence in ("ambiguous", "personal_text", "personal_subject"))
    assert result["reason"] == evidence


def test_failed_model_cannot_promote_fixed_and_any_valid_per_wins():
    classifier = ClassifierV2(helpers())
    worker = model(["{bad OCR name", verdict(), verdict("PER", evidence=("personal_photo",))])
    result, _ = classifier.classify(0, row(), fetch(art()), worker)
    assert (result["status"], result["classification"]) == ("failed", None)
    assert result["errors"] == ["QWEN_INVALID_OUTPUT", "NO_VALID_INFERENCE"]
    mixed = model([verdict(), RuntimeError("secret detail")])
    result, _ = classifier.classify(1, row("mixed"), fetch(art(), art(b"other")), mixed)
    assert result["classification"] == "FIX" and result["needs_review"]
    assert result["errors"] == ["QWEN_ERROR"]
    result, _ = classifier.classify(2, row(), fetch(art(), art(b"other"), art(b"unseen")), worker)
    assert result["classification"] == "PER"
    assert worker.generate.call_count == 3
    assert "secret" not in str(result)


def test_image_features_shared_but_classifications_are_context_specific():
    adapters = helpers()
    classifier = ClassifierV2(adapters)
    worker = model()
    for i, (title, ptype, source) in enumerate([
        ("first", "print", "design"), ("first", "print", "design"),
        ("second", "print", "design"), ("second", "shirt", "design"), ("second", "shirt", "thumbnail"),
    ]):
        classifier.classify(i, row(title, product_type=ptype), fetch(art(source=source)), worker)
    assert all(getattr(item, method).call_count == 1
               for item, method in zip(adapters, ("read", "count", "score")))
    assert worker.generate.call_count == 4


def test_recovered_oom_is_reported_and_not_cached():
    classifier = ClassifierV2(helpers())
    worker = model([OutOfMemory("private"), verdict(), verdict()])
    first, _ = classifier.classify(0, row(), fetch(art()), worker)
    second, _ = classifier.classify(1, row(), fetch(art()), worker)
    assert first["errors"] == ["QWEN_OOM_RECOVERED"] and first["classification"] == "FIX"
    assert second["errors"] == []
    assert [call.kwargs["image_limit"] for call in worker.generate.call_args_list] == [768, 512, 768]
    worker.empty_cache.assert_called_once()


def wait_for_job(engine, job, expected=None, timeout=6):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        state = engine.status(job)
        if state["state"] == expected or expected is None and state["state"] not in ("STARTING", "RUNNING"):
            return state
        time.sleep(0.01)
    pytest.fail(f"Job did not reach expected state: {state['state']}")


def test_dual_workers_overlap_and_media_window_is_bounded(tmp_path):
    both = Barrier(2, timeout=4)
    entered = Event()
    release = Event()
    lock = Lock()
    loaded = []
    used = []

    def worker(device):
        def generate(*args, **kwargs):
            with lock:
                used.append(device)
                first_call = used.count(device) == 1
            if first_call:
                both.wait()
                entered.set()
                if not release.wait(4):
                    raise RuntimeError("Test release timed out")
            return verdict()
        return model(generate)

    def media(index, _):
        loaded.append(index)
        return fetch(art(bytes([index])))

    runtime = Runtime((worker(0), worker(1)), helpers(), (0, 1))
    engine = ClassificationEngine(tmp_path, load_row=media, runtime_factory=lambda _: runtime,
                                  config=EngineConfig(RuntimeConfig(qwen_devices=(0, 1)), max_in_flight=3))
    job = engine.start([row(str(i)) for i in range(8)])
    try:
        assert entered.wait(5)
        assert len(loaded) <= 3
        assert engine.status(job)["state"] == "RUNNING"
        assert engine.status(job)["processed"] == 0
        with pytest.raises(RuntimeError, match="owns"):
            engine.resume(job)
    finally:
        release.set()
    status = wait_for_job(engine, job)
    assert status["state"] == "COMPLETED"
    assert status["devices"] == [0, 1]
    assert status["processed"] == len(used) == 8
    assert [item["row_index"] for item in engine.results(job)] == list(range(8))


def test_resume_persists_results_and_refuses_changed_input_or_configuration(tmp_path):
    indices = []

    def media(index, _):
        indices.append(index)
        if index == 0:
            raise RuntimeError("fixture media failure")
        return fetch(art(bytes([index])))

    def runtime(_):
        return Runtime((model(),), helpers(), (0,))

    config = EngineConfig(media_revision="fixture-sha")
    engine = ClassificationEngine(tmp_path, load_row=media, config=config, runtime_factory=runtime)
    rows = [row("same title")] * 5
    job = engine.start(rows, max_rows=2)
    state = wait_for_job(engine, job)
    assert (state["state"], state["processed"], state["pending"]) == ("INTERRUPTED", 2, 3)
    first = engine.results(job)
    assert first[0]["status"] == "failed" and first[0]["classification"] is None
    changed = ClassificationEngine(tmp_path, load_row=media, config=replace(config, media_revision="changed"),
                                   runtime_factory=runtime)
    with pytest.raises(ValueError, match="fingerprint"):
        changed.resume(job)

    reopened = ClassificationEngine(tmp_path, load_row=media, config=config, runtime_factory=runtime)
    with sqlite3.connect(tmp_path / job / "job.sqlite3") as db:
        meta = json.loads(db.execute("SELECT meta FROM job").fetchone()[0])
        meta["state"] = "RUNNING"
        db.execute("UPDATE job SET meta = ?", (json.dumps(meta),))
    assert reopened.status(job)["state"] == "INTERRUPTED"  # Orphan state with no live writer.
    assert reopened.resume(job) == job
    state = wait_for_job(reopened, job)
    assert state["counts"] == {"PER": 0, "FIX": 4, "failed": 1}
    assert sorted(indices) == list(range(5))
    assert reopened.results(job)[:2] == first
    exported = prepare_export_rows(rows, reopened.results(job))
    assert len(exported["fixed"]) == 4 and len(exported["failed"]) == 1
    reopened.resume(job)
    assert len(indices) == 5
    with sqlite3.connect(tmp_path / job / "job.sqlite3") as db:
        db.execute("UPDATE job SET input = '[]'")
    with pytest.raises(ValueError, match="fingerprint"):
        reopened.resume(job)


def test_runtime_falls_back_for_missing_gpu_and_secondary_oom(monkeypatch):
    config = RuntimeConfig(qwen_devices=(0, 1))
    assert select_devices(config, 1) == (0,)
    with pytest.raises(RuntimeError):
        select_devices(replace(config, allow_single_fallback=False), 1)
    with pytest.raises(RuntimeError):
        select_devices(config, 0)

    from contextlib import nullcontext
    from product_classifier import runtime_v2

    torch = SimpleNamespace(cuda=SimpleNamespace(
        is_available=lambda: True, device_count=lambda: 2, device=lambda _index: nullcontext(),
        OutOfMemoryError=OutOfMemory, empty_cache=Mock(), synchronize=Mock(),
    ))
    monkeypatch.setitem(sys.modules, "torch", torch)
    loader = Mock(side_effect=[model(), OutOfMemory()])
    monkeypatch.setattr(runtime_v2, "_load_qwen", loader)
    monkeypatch.setattr(runtime_v2, "load_helpers", lambda *_: helpers())
    runtime = load_runtime(config)
    assert runtime.devices == (0,) and runtime.fallback == "secondary_oom"
    assert [call.args[1] for call in loader.call_args_list] == [0, 1]
    torch.cuda.empty_cache.assert_called_once()


def test_benchmark_pairs_rows_and_distinguishes_review():
    a = {"rows": [dict(row_index=3, status="completed", classification="FIX", needs_review=True)]}
    b = {"rows": [dict(row_index=3, status="completed", classification="PER", needs_review=False)]}
    assert differences(a, b) == [{
        "row_index": 3, "changes": {"classification": ["FIX", "PER"], "needs_review": [True, False]},
    }]
    with pytest.raises(ValueError, match="rows"):
        differences(a, {"rows": []})
