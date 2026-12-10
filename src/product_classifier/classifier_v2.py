"""Two independent caches and V2 classification with technical error isolation."""

import time
from collections import OrderedDict
from concurrent.futures import Future
from threading import Lock

from .classifier import image_key
from .policy_v2 import context, parse_assessment
from .profile_v2 import trace_span
from .quality_v21 import RECOVERY_CODES, parse_candidate

# Review triage for Policy C. It only raises needs_review and lowers the reported confidence; it never changes a
# label. The model's self-reported confidence is 0.95 on most rows, so it cannot single out hard cases by itself.
REVIEW_CONFIDENCE_CEILING = 0.6  # A ceiling for flagged rows, not a calibrated probability.


def hard_case(candidate, source, ocr, faces, margin):
    """True when the model's own output or the helper evidence says a person should check this artwork."""
    evidence = set(candidate.evidence)
    if candidate.confidence < 0.5:  # A binary choice below chance: the schema example's 0.0 was echoed back.
        return True
    if candidate.classification == "PER":
        # Without a personal photo or collage, PER rests on a name or subject: merchandise and teamwear look alike.
        return not evidence & {"personal_photo", "personal_collage"}
    if not evidence & {"commercial_art", "generic_design"}:  # FIX whose evidence does not support FIX.
        return True
    # A photograph of a face with no printed text, labelled FIX (V1's photo threshold). Thumbnails show models.
    return source == "design" and not ocr.strip() and faces > 0 and margin is not None and margin > 0.03


def reported_confidence(chosen, needs_review):
    if chosen is None:
        return None
    return min(chosen.confidence, REVIEW_CONFIDENCE_CEILING) if needs_review else chosen.confidence


class BoundedCache:
    """Bound stored entries and coalesce simultaneous work for the same key."""

    def __init__(self, capacity):
        self.capacity = capacity
        self._values = OrderedDict()
        self._pending = {}
        self._lock = Lock()

    def resolve(self, key, compute, cache_if):
        if self.capacity == 0:
            return compute()
        with self._lock:
            if key in self._values:
                self._values.move_to_end(key)
                return self._values[key]
            current = self._pending.get(key)
            if current is None:
                current = self._pending[key] = Future()
                own = True
            else:
                own = False
        if not own:
            value = current.result()
            return value if cache_if(value) else compute()
        try:
            value = compute()
            with self._lock:
                if cache_if(value):
                    self._values[key] = value
                    if len(self._values) > self.capacity:
                        self._values.popitem(last=False)
            current.set_result(value)
            return value
        except BaseException as exc:
            current.set_exception(exc)
            raise
        finally:
            with self._lock:
                del self._pending[key]


class ClassifierV2:
    def __init__(self, helpers, *, feature_cache_size=256, classification_cache_size=256, profile=None, candidate=None):
        self.ocr, self.face, self.clip = helpers
        self.features = BoundedCache(feature_cache_size)
        self.classifications = BoundedCache(classification_cache_size)
        self._helper_lock = Lock()
        self.profile = profile
        self.candidate = candidate

    def _parse(self, raw):
        if self.candidate is not None:
            return parse_candidate(raw)
        parsed = parse_assessment(raw)
        return parsed, () if parsed else ("QWEN_INVALID_OUTPUT",)

    def _image_features(self, image, fields):
        # A shared YuNet mutates its input size. Keep shared helper sessions serialized.
        with trace_span(self.profile, "helper_lock_wait", **fields):
            self._helper_lock.acquire()
        try:
            with trace_span(self.profile, "rapidocr", **fields):
                ocr = self.ocr.read(image)
            with trace_span(self.profile, "yunet", **fields):
                faces = self.face.count(image)
            with trace_span(self.profile, "clip", **fields):
                _, clip, margin = self.clip.score(image)
        finally:
            self._helper_lock.release()
        errors = []
        if ocr.startswith("[OCR_ERROR]"):
            errors.append("OCR_ERROR")
            ocr = ""
        if faces == -1:
            errors.append("FACE_ERROR")
        if clip.startswith("error:") or clip == "unavailable":
            errors.append("CLIP_ERROR")
            clip = "unavailable"
        return ocr, faces, clip, margin, tuple(errors)

    def _infer(self, qwen, image, model_context, fields):
        try:
            with trace_span(self.profile, "qwen_generate", **fields, image_limit=768):
                raw = qwen.generate(image, model_context, image_limit=768)
        except qwen.oom_error:
            qwen.empty_cache()
            try:
                with trace_span(self.profile, "qwen_generate", **fields, image_limit=512):
                    raw = qwen.generate(image, model_context, image_limit=512)
            except Exception:
                return None, ("QWEN_RETRY_ERROR",)
            # A recovered OOM used a different image resolution. Do not memoize it.
            parsed, codes = self._parse(raw)
            return parsed, (("QWEN_OOM_RECOVERED",) if parsed else ("QWEN_OOM",)) + codes
        except Exception:
            return None, ("QWEN_ERROR",)
        return self._parse(raw)

    def classify(self, index, row, loaded, qwen, *, cuda_index=None):
        errors = ["MEDIA_ERROR"] if loaded["errors"] else []
        chosen = None
        chosen_source = "none"
        review = False
        hard = set()  # Labels for which at least one artwork was a hard case.
        metrics = {"features_seconds": 0.0, "inference_seconds": 0.0}
        for artwork_index, artwork in enumerate(loaded["artworks"]):
            image, source = artwork["image"], artwork["source"]
            fields = {"row_index": index, "artwork_index": artwork_index, "cuda_index": cuda_index}
            with trace_span(self.profile, "image_key", **fields):
                key = image_key(image)
            tick = time.perf_counter()
            ocr, faces, clip, margin, helper_errors = self.features.resolve(
                key, lambda: self._image_features(image, fields), lambda entry: not entry[-1],
            )
            metrics["features_seconds"] += time.perf_counter() - tick
            errors.extend(helper_errors)
            model_context = context(row, source, ocr, faces, clip, margin)
            tick = time.perf_counter()
            # This cache is scoped to the immutable policy and model config of a single run.
            candidate, model_errors = self.classifications.resolve(
                (key, model_context), lambda: self._infer(qwen, image, model_context, fields),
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
