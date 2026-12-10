"""ClassifierV2 with per-helper locks, persistent evidence cache and an optional conservative router.

``classify`` mirrors ``ClassifierV2.classify`` step for step (same result dict, error codes, review flag,
first-PER-wins rule, OOM and cache semantics); with the router off it is output-identical, which
tests/perf/test_fast_parity.py asserts against the frozen implementation.
"""

import time
from threading import Lock

from ..classifier import image_key
from ..classifier_v2 import ClassifierV2, hard_case, reported_confidence
from ..policy_v2 import context
from ..profile_v2 import trace_span
from ..quality_v21 import RECOVERY_CODES
from .router import Router, RouterConfig


class FastClassifierV2(ClassifierV2):
    def __init__(self, helpers, *, persistent=None, router=None, **kwargs):
        super().__init__(helpers, **kwargs)
        # Each helper session stays serialized (YuNet mutates its input size), but different helpers overlap
        # across rows instead of one global lock around OCR + face + CLIP.
        self._locks = {"ocr": Lock(), "face": Lock(), "clip": Lock()}
        self.persistent = persistent
        self.router = router if router is not None else Router(RouterConfig())

    def _features(self, key, image, fields):
        if self.persistent is not None:
            cached = self.persistent.get(key)
            if cached is not None:
                return (*cached, ())
        with self._locks["ocr"], trace_span(self.profile, "rapidocr", **fields):
            ocr = self.ocr.read(image)
        with self._locks["face"], trace_span(self.profile, "yunet", **fields):
            faces = self.face.count(image)
        with self._locks["clip"], trace_span(self.profile, "clip", **fields):
            scores, clip, margin = self.clip.score(image)
        errors = []
        if ocr.startswith("[OCR_ERROR]"):
            errors.append("OCR_ERROR")
            ocr = ""
        if faces == -1:
            errors.append("FACE_ERROR")
        if clip.startswith("error:") or clip == "unavailable":
            errors.append("CLIP_ERROR")
            clip = "unavailable"
        ranked = sorted((scores or {}).values(), reverse=True)
        gap = round(ranked[0] - ranked[1], 4) if len(ranked) > 1 else None
        if not errors and self.persistent is not None:
            self.persistent.put(key, (ocr, faces, clip, margin, gap))  # Never persist a failure.
        return ocr, faces, clip, margin, gap, tuple(errors)

    def _decide(self, qwen, image, row, index, source, features, helper_errors, model_context, fields):
        ocr, faces, clip, margin, gap = features
        router = self.router
        if router.active:
            verdict = router.route(row, source, ocr, faces, clip, margin, gap, helper_errors)
            if verdict is not None:
                return verdict, ()
        result = self._infer(qwen, image, model_context, fields)
        if router.shadow:
            router.observe(index, row, source, ocr, faces, clip, margin, gap, helper_errors, result)
        return result

    def classify(self, index, row, loaded, qwen, *, cuda_index=None):
        errors = ["MEDIA_ERROR"] if loaded["errors"] else []
        chosen = None
        chosen_source = "none"
        review = False
        hard = set()
        metrics = {"features_seconds": 0.0, "inference_seconds": 0.0}
        for artwork_index, artwork in enumerate(loaded["artworks"]):
            image, source = artwork["image"], artwork["source"]
            fields = {"row_index": index, "artwork_index": artwork_index, "cuda_index": cuda_index}
            with trace_span(self.profile, "image_key", **fields):
                key = image_key(image)
            tick = time.perf_counter()
            *features, helper_errors = self.features.resolve(
                key, lambda: self._features(key, image, fields), lambda entry: not entry[-1],
            )
            metrics["features_seconds"] += time.perf_counter() - tick
            errors.extend(helper_errors)
            ocr, faces, clip, margin, _ = features
            model_context = context(row, source, ocr, faces, clip, margin)
            tick = time.perf_counter()
            candidate, model_errors = self.classifications.resolve(
                (key, model_context),
                lambda: self._decide(qwen, image, row, index, source, features, helper_errors, model_context, fields),
                lambda entry: not helper_errors and not (set(entry[1]) - RECOVERY_CODES),
            )
            metrics["inference_seconds"] += time.perf_counter() - tick
            errors.extend(model_errors)
            if candidate is None:
                continue
            review = review or candidate.needs_review
            if hard_case(candidate, source, ocr, faces, margin):
                hard.add(candidate.classification)
            if chosen is None or candidate.classification == "PER":
                chosen, chosen_source = candidate, source
            if candidate.classification == "PER":
                break
        if chosen is None:
            errors.append("NO_VALID_INFERENCE" if loaded["artworks"] else "NO_DECODABLE_MEDIA")
        needs_review = (chosen is None or review or chosen.classification in hard
                        or bool(set(errors) - RECOVERY_CODES))
        result = {
            "row_index": index, "status": "completed" if chosen else "failed",
            "classification": chosen.classification if chosen else None,
            "confidence": reported_confidence(chosen, needs_review),
            "needs_review": needs_review,
            "reason": ", ".join(chosen.evidence) if chosen and chosen.evidence else "",
            "source_used": chosen_source, "errors": list(dict.fromkeys(errors)),
        }
        return result, metrics
