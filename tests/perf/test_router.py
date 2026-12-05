import json
import time

import pytest

from product_classifier.engine_v2 import ClassificationEngine, EngineConfig
from product_classifier.fast_v2 import FastClassificationEngine, FastConfig, RouterConfig, RouterError
from product_classifier.fast_v2.classifier import FastClassifierV2
from product_classifier.fast_v2.router import Router

from .fakes import FakeQwen, art, fetch, helpers, media, row, runtime

CALIBRATION = {"validated": True, "calibration_set": "cal-2026-12", "test_set": "test-2026-12", "fix_precision": 0.995,
               "routed_count": 400, "approved_by": "PO"}
PATTERN = dict(ocr="", faces=0, clip="typography", margin=-0.3, scores={"typography": 0.9, "photo_no_person": 0.5})


def active(**kw):
    return RouterConfig(mode="active", calibration=CALIBRATION, **kw)


def classify(config, rows=None, *, title="geometric pattern", source="design", **helper_kwargs):
    worker = FakeQwen()
    classifier = FastClassifierV2(helpers(**{**PATTERN, **helper_kwargs}), router=Router(config))
    result, _ = classifier.classify(0, row(title), fetch(art(b"p", source)), worker)
    return result, worker, classifier


def test_router_is_off_by_default_and_never_changes_output():
    off, worker, _ = classify(RouterConfig())
    assert len(worker.calls) == 1 and off["classification"] == "FIX"


def test_active_requires_a_validated_heldout_calibration():
    for bad in (None, {}, {**CALIBRATION, "validated": False}, {**CALIBRATION, "test_set": CALIBRATION["calibration_set"]},
                {**CALIBRATION, "fix_precision": 0.9}, {**CALIBRATION, "routed_count": 5},
                {**CALIBRATION, "approved_by": ""}):
        with pytest.raises(RouterError):
            RouterConfig(mode="active", calibration=bad)
    assert RouterConfig(mode="active", calibration=CALIBRATION).mode == "active"
    with pytest.raises(RouterError):
        RouterConfig(mode="turbo")


def test_active_skips_qwen_only_for_a_provably_decorative_design():
    result, worker, _ = classify(active())
    assert worker.calls == [] and result["classification"] == "FIX" and result["status"] == "completed"
    assert result["errors"] == [] and result["needs_review"] is True and result["reason"] == "generic_design"


@pytest.mark.parametrize("override", [
    dict(faces=1), dict(faces=-1), dict(ocr="JOHN 2024"), dict(clip="photo_no_person"), dict(margin=0.4),
    dict(scores={"typography": 0.5, "photo_no_person": 0.49}), dict(scores=None), dict(source="thumbnail"),
    dict(title="Personalized pattern"), dict(title="Family name tee"),
    dict(ocr="[OCR_ERROR] x"), dict(clip="error: x"),
])
def test_every_guard_hands_the_artwork_back_to_qwen(override):
    result, worker, _ = classify(active(), **override)
    assert len(worker.calls) == 1  # Qwen stayed the arbiter.


def test_router_can_never_emit_per_and_never_turns_failed_media_into_fix():
    router = Router(active())
    verdict, _ = router.evaluate(row(), "design", "", 0, "typography", -0.3, 0.4, ())
    assert verdict.classification == "FIX"
    for clip in ("photo_real_person", "photo_group", "photo_portrait", "tarot", "religious", "landscape_art"):
        verdict, _ = router.evaluate(row(), "design", "", 0, clip, -0.3, 0.4, ())
        assert verdict is None
    classifier = FastClassifierV2(helpers(**PATTERN), router=router)
    result, worker = classifier.classify(0, row(), fetch(errors=["Design URL failed"]), FakeQwen())[0], None
    assert result["status"] == "failed" and result["classification"] is None
    assert "NO_DECODABLE_MEDIA" in result["errors"]


def test_shadow_records_agreement_without_changing_a_single_result():
    rows = [row(f"{'per' if i % 4 == 0 else 'fix'} pattern {i}") for i in range(12)]
    outputs = {}
    for mode in ("off", "shadow"):
        classifier = FastClassifierV2(helpers(**PATTERN), router=Router(RouterConfig(mode=mode)))
        outputs[mode] = [classifier.classify(i, r, fetch(art(bytes([i]))), FakeQwen())[0] for i, r in enumerate(rows)]
    assert outputs["off"] == outputs["shadow"]
    router = classifier.router
    assert router.counts["shadow_agree"] + router.counts["shadow_disagree"] == 12
    assert len(router.samples) == 12 and {"ocr_chars", "gap", "qwen"} <= set(router.samples[0])
    assert all("ocr" not in key or key == "ocr_chars" for key in router.samples[0])  # No OCR text leaves the worker.


def test_active_forks_the_fingerprint_and_shadow_does_not(tmp_path):
    base = ClassificationEngine(tmp_path, load_row=media).signature
    sign = lambda router: FastClassificationEngine(tmp_path, load_row=media, fast=FastConfig(router=router)).signature
    assert sign(RouterConfig(mode="shadow")) == base
    assert sign(active()) != base
    # A job produced by an active router cannot be resumed by the frozen engine (and vice versa).
    assert sign(active()) != sign(active(max_ocr_chars=5))


def test_engine_writes_shadow_samples_beside_the_checkpoint(tmp_path):
    engine = FastClassificationEngine(
        tmp_path, load_row=media, config=EngineConfig(media_revision="sha"),
        runtime_factory=lambda _: runtime(FakeQwen(batched=True), **PATTERN),
        fast=FastConfig(router=RouterConfig(mode="shadow")))
    job = engine.start([row(f"fix {i}") for i in range(6)])
    while engine.status(job)["state"] in ("STARTING", "RUNNING"):
        time.sleep(0.01)
    lines = (engine.root / job / "router_shadow.jsonl").read_text().splitlines()
    assert len(lines) == 6 and json.loads(lines[0])["router"] in {"routed_fix", "title_hint", "clip_class", "weak_clip"}
