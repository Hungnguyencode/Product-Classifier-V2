import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from PIL import Image

from product_classifier.classifier import V1Classifier

from .test_adapters import reference_policy


class SyntheticOOM(Exception):
    pass


def artwork(color, *, source="design", page=1):
    return {"image": Image.new("RGB", (3, 2), (color, 0, 0)),
            "source": source, "url": f"{source}-fixture-{color}", "page": page}


def classifier_pair(predictions, *, missing_helpers=False):
    def qwen_for():
        trace = []

        def infer(img, row, ocr, faces, top, margin, thumbnail, image_limit=768):
            color = img.getpixel((0, 0))[0]
            trace.append((color, row, ocr, faces, top, margin, thumbnail, image_limit))
            value = predictions[color]
            if isinstance(value, tuple):
                value = value[image_limit == 512]
            if isinstance(value, Exception):
                raise value
            if isinstance(value, str):
                return None, value
            return dict(value), json.dumps(value)

        return trace, SimpleNamespace(infer=infer, oom_error=SyntheticOOM, empty_cache=Mock())

    old_calls, old_qwen = qwen_for()
    new_calls, new_qwen = qwen_for()

    def ocr(img):
        return "synthetic-" + str(img.getpixel((0, 0))[0])

    def face(img):
        return 1 if img.getpixel((0, 0))[0] >= 10 else 0

    def clip(img):
        margin = {10: 0.03, 11: 0.0301, 12: 0.0299}.get(img.getpixel((0, 0))[0], 0.0)
        return {}, "stub scene", margin

    kwargs = {} if missing_helpers else dict(ocr=SimpleNamespace(read=ocr), face=SimpleNamespace(count=face),
                                             clip=SimpleNamespace(score=clip))
    engine = V1Classifier(new_qwen, **kwargs)
    available = None if missing_helpers else object()
    reference = reference_policy(
        torch=SimpleNamespace(cuda=SimpleNamespace(OutOfMemoryError=SyntheticOOM, empty_cache=old_qwen.empty_cache)),
        ocr_engine=available, face_model=available, clip_model=available,
    )
    overrides = dict(qwen_inference=old_qwen.infer)
    if not missing_helpers:
        overrides.update(get_ocr_text=ocr, get_face_count=face, get_clip_results=clip)
    reference.update(overrides)
    return engine, reference, (new_calls, old_calls), (new_qwen.empty_cache, old_qwen.empty_cache)


def prediction(label, confidence, reason, **evidence):
    return dict(label=label, confidence=confidence, reason=reason, **evidence)


FIX = prediction("fixed", 0.9, "fixed evidence", exception="none")
PER = prediction("personalized", 0.88, "personalized evidence", visible_personal_names=["Synthetic name"])
UNCERTAIN = prediction("uncertain", 0.44, "ambiguous evidence")


@pytest.mark.parametrize("colors,predictions,missing,decode_errors", [
    ([], {}, False, ["synthetic 404"]),
    ([0, 1, 2], {0: FIX, 1: PER}, False, []),
    ([10, 11], {10: "no JSON", 11: RuntimeError("synthetic inference failure")}, False, []),
    ([0, 10], {0: FIX, 10: "broken JSON"}, False, []),
    ([0, 11], {0: FIX, 11: "broken JSON"}, False, []),
    ([0, 12], {0: FIX, 12: "broken JSON"}, False, ["synthetic decode fail"]),
    ([11, 1, 2], {11: "broken JSON", 1: PER}, False, []),
    ([0, 11], {0: UNCERTAIN, 11: prediction("uncertain", 0.8, "higher confidence photo")}, False, []),
    ([0, 1], {0: FIX, 1: dict(FIX, reason="tied confidence")}, False, []),
    ([0], {0: dict(FIX, confidence=0.76)}, False, []),
    ([0], {0: dict(FIX, confidence=0.7599)}, False, []),
    ([0], {0: dict(FIX, real_human_photo="false")}, False, []),
    ([0], {0: FIX}, True, []),
    ([0], {0: (SyntheticOOM("first OOM"), FIX)}, False, []),
    ([0], {0: (SyntheticOOM("first OOM"), SyntheticOOM("second OOM"))}, False, []),
    ([0], {0: (SyntheticOOM("first OOM"), "no JSON after retry")}, False, []),
], ids=[
    "no-media", "early-per", "all-qwen-errors", "mixed-at-margin", "mixed-above-margin",
    "mixed-below-margin", "mixed-early-per", "uncertain-min-confidence", "fixed-tie",
    "threshold", "subthreshold-rounding", "fixed-conflict", "missing-helpers",
    "oom-recovery", "oom-twice", "oom-then-malformed",
])
def test_complete_row_results(colors, predictions, missing, decode_errors):
    engine, reference, calls, clears = classifier_pair(predictions, missing_helpers=missing)
    fetched = {"artworks": [artwork(color, page=i + 1) for i, color in enumerate(colors)], "errors": decode_errors}
    row = {"title": "synthetic title"}
    # Keep the complete structured fields and evidence in the comparison.
    assert engine.combine_row(row, fetched) == reference["combine_row"](row, fetched)
    assert calls[0] == calls[1]
    assert clears[0].call_args_list == clears[1].call_args_list
    assert engine.image_cache == reference["image_cache"]


@pytest.mark.parametrize("source_first", ["thumbnail", "design"])
def test_cache_context_and_artwork_metadata(source_first):
    engine, reference, calls, _ = classifier_pair({0: FIX})
    source_next = "design" if source_first == "thumbnail" else "thumbnail"
    for source, title, prod, page in ((source_first, "first title", "type A", 1),
                                     (source_next, "second title", "type B", 4)):
        item = artwork(0, source=source, page=page)
        got = engine.combine_row(dict(title=title, product_type=prod), dict(artworks=[item], errors=[]))
        expected = reference["combine_row"](dict(title=title, product_type=prod), dict(artworks=[item], errors=[]))
        assert got == expected
    assert len(calls[0]) == len(calls[1]) == 1
    assert calls[0] == calls[1]
