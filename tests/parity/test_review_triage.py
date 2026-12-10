"""RC.27 review triage: hard cases are flagged and capped; labels and FAILED handling are untouched.

Fixtures are synthetic. They mirror failure patterns seen in AI-assisted QA (catalogue merchandise predicted PER,
a template echo of confidence 0.0, personal photos predicted FIX); they are not human-verified ground truth.
"""

import json

import pytest
from PIL import Image

from product_classifier.classifier_v2 import REVIEW_CONFIDENCE_CEILING, ClassifierV2
from product_classifier.fast_v2.classifier import FastClassifierV2

ROW = {"provider": "p", "title": "t", "product_type": "other", "size": "", "thumbnail": "", "designs": "d"}


class Helpers:
    def __init__(self, ocr="", faces=0, margin=-0.1):
        self.values = ocr, faces, margin

    def read(self, image):
        return self.values[0]

    def count(self, image):
        return self.values[1]

    def score(self, image):
        return {}, "typography", self.values[2]


class Qwen:
    oom_error = MemoryError

    def __init__(self, *answers):
        self.answers = list(answers)

    def generate(self, image, model_context, *, image_limit):
        return self.answers.pop(0)


def answer(label, evidence, confidence=0.95, review=False):
    return json.dumps({"classification": label, "confidence": confidence, "needs_review": review,
                       "evidence": evidence})


def run(kind, qwen, *, sources=("design",), media_errors=(), **helpers):
    stub = Helpers(**helpers)
    artworks = [{"image": Image.new("RGB", (8, 8), (index * 40, 0, 0)), "source": source}
                for index, source in enumerate(sources)]
    classifier = kind((stub, stub, stub))
    return classifier.classify(0, ROW, {"artworks": artworks, "errors": list(media_errors)}, qwen)[0]


@pytest.fixture(params=[ClassifierV2, FastClassifierV2], ids=["frozen", "fast"])
def kind(request):
    return request.param


@pytest.mark.parametrize("label,evidence,helpers", [
    ("PER", ["personal_text"], {}),  # Catalogue-style "Mom 12" merchandise predicted PER.
    ("PER", ["personal_text", "personal_subject"], {}),
    ("PER", ["commercial_art"], {}),  # Evidence contradicts the label.
    ("FIX", ["personal_photo"], {}),
    ("FIX", [], {}),
    ("FIX", ["commercial_art"], {"faces": 2, "margin": 0.2}),  # Photograph of faces, no printed text.
])
def test_hard_cases_are_flagged_capped_and_keep_their_label(kind, label, evidence, helpers):
    result = run(kind, Qwen(answer(label, evidence)), **helpers)
    assert (result["classification"], result["needs_review"], result["confidence"]) == (
        label, True, REVIEW_CONFIDENCE_CEILING)


@pytest.mark.parametrize("label,evidence,helpers", [
    ("PER", ["personal_photo"], {}),
    ("PER", ["personal_collage", "personal_text"], {}),
    ("FIX", ["commercial_art"], {}),
    ("FIX", ["commercial_art"], {"faces": 1, "margin": 0.2, "ocr": "TEAM 44"}),  # Athlete merchandise with text.
    ("FIX", ["generic_design"], {"faces": 1, "margin": 0.01}),  # Illustration below the photo threshold.
])
def test_clear_cases_keep_the_model_confidence(kind, label, evidence, helpers):
    result = run(kind, Qwen(answer(label, evidence)), **helpers)
    assert (result["classification"], result["needs_review"], result["confidence"]) == (label, False, 0.95)


def test_mockup_models_on_a_thumbnail_are_not_flagged(kind):
    result = run(kind, Qwen(answer("FIX", ["commercial_art"])), sources=("thumbnail",), faces=1, margin=0.2)
    assert not result["needs_review"]


def test_echoed_zero_confidence_and_model_review_are_never_reported_high(kind):
    echoed = run(kind, Qwen(answer("PER", ["personal_photo"], confidence=0.0)))
    assert echoed["needs_review"] and echoed["confidence"] == 0.0
    asked = run(kind, Qwen(answer("FIX", ["commercial_art"], review=True)))
    assert asked["needs_review"] and asked["confidence"] == REVIEW_CONFIDENCE_CEILING
    partial = run(kind, Qwen(answer("FIX", ["commercial_art"])), media_errors=("x",))
    assert partial["classification"] == "FIX" and partial["confidence"] == REVIEW_CONFIDENCE_CEILING


def test_a_flagged_fix_artwork_does_not_flag_a_clear_per_product(kind):
    qwen = Qwen(answer("FIX", []), answer("PER", ["personal_photo"]))
    result = run(kind, qwen, sources=("design", "design"))
    assert (result["classification"], result["needs_review"], result["confidence"]) == ("PER", False, 0.95)


def test_failed_rows_have_no_label_and_no_confidence(kind):
    result = run(kind, Qwen("not json"))
    assert (result["status"], result["classification"], result["confidence"], result["needs_review"]) == (
        "failed", None, None, True)
