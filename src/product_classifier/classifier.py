"""Frozen V1 image cache and product aggregation."""

import hashlib
import json
from pathlib import Path

from .config import V1Config


def image_key(img):
    return hashlib.sha256((str(img.size) + "|").encode() + img.tobytes()).hexdigest()


def failed_result(reason, errors, *, source="none", details=()):
    return {
        "status": "failed", "classification": "", "confidence": 0.0,
        "reason": reason, "review_required": True, "source_used": source,
        "image_count_checked": len(details), "face_count": sum(max(0, d["face_count"]) for d in details),
        "ocr_text": " || ".join(d["ocr_text"] for d in details)[:2200],
        "visible_personal_names": "", "exception": "unclear", "clip_top": "",
        "details": list(details), "errors": errors,
    }


class V1Classifier:
    def __init__(self, qwen, *, config=V1Config(), ocr=None, face=None, clip=None):
        self.qwen = qwen
        self.config = config
        self.ocr = ocr
        self.face = face
        self.clip = clip
        self.image_cache = {}

    @classmethod
    def load(cls, output_dir, *, config=V1Config(), device_index=0):
        """Initialize the four model adapters when called explicitly."""
        from .evidence import load_helpers
        from .qwen import QwenAdapter

        output_dir = Path(output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
        qwen = QwenAdapter.load(image_side=config.qwen_image_side, device_index=device_index)
        ocr, face, clip = load_helpers(output_dir, qwen.torch)
        return cls(qwen, config=config, ocr=ocr, face=face, clip=clip)

    def classify_image(self, artwork, row):
        img = artwork["image"]
        key = image_key(img)
        cached = self.image_cache.get(key)
        if cached is not None and not cached.get("error"):
            return dict(cached, cache_hit=True, source=artwork["source"], url=artwork["url"], page=artwork["page"])

        ocr_text = self.ocr.read(img) if self.ocr is not None else ""
        faces = self.face.count(img) if self.face is not None else -1
        _, top, delta = self.clip.score(img) if self.clip is not None else ({}, "unavailable", 0.0)
        args = (img, row, ocr_text, faces, top, delta, artwork["source"] == "thumbnail")
        error = ""
        try:
            parsed, raw = self.qwen.infer(*args, image_limit=self.config.qwen_image_side)
        except self.qwen.oom_error:
            self.qwen.empty_cache()
            try:
                parsed, raw = self.qwen.infer(*args, image_limit=512)
            except Exception as exc:
                parsed, raw = None, ""
                error = "Qwen OOM retry failed: " + str(exc)[:180]
        except Exception as exc:
            parsed, raw = None, ""
            error = "Qwen error: " + str(exc)[:180]

        if parsed is None:
            parsed = {"label": "uncertain", "confidence": 0.0, "reason": "Qwen returned non-JSON or failed"}
            if not error:
                error = "Invalid Qwen JSON: " + raw[:220]
        detail = {
            "img_sha256": key, "label": parsed["label"], "confidence": float(parsed["confidence"]),
            "real_human_photo": bool(parsed.get("real_human_photo", False)),
            "personal_name_in_artwork": bool(parsed.get("personal_name_in_artwork", False)),
            "exception": str(parsed.get("exception", "unclear")),
            "visible_personal_names": parsed.get("visible_personal_names", []),
            "reason": str(parsed.get("reason", ""))[:600], "face_count": faces, "ocr_text": ocr_text,
            "clip_top": top, "clip_photo_minus_art": delta,
            "source": artwork["source"], "url": artwork["url"], "page": artwork["page"],
            "cache_hit": False, "error": error,
        }
        if not error:
            self.image_cache[key] = dict(detail)
        return detail

    def combine_row(self, row, fetched):
        if not fetched["artworks"]:
            return failed_result("Cannot retrieve/decode design or thumbnail", fetched["errors"])
        details = []
        for artwork in fetched["artworks"]:
            detail = self.classify_image(artwork, row)
            details.append(detail)
            if detail["label"] == "personalized":
                break
        errors = fetched["errors"] + [d["error"] for d in details if d["error"]]
        if not any(not d["error"] for d in details):
            return failed_result("Qwen failed or returned invalid JSON for all accessible images", errors,
                                 source=details[0]["source"], details=details)

        personalized = [d for d in details if d["label"] == "personalized"]
        uncertain = [d for d in details if d["label"] == "uncertain"]
        if personalized:
            label, selected = "personalized", personalized[0]
        elif uncertain:
            # V1 includes erroneous uncertain details when at least one image succeeded.
            likely_photo = any(d["face_count"] > 0 and d["clip_photo_minus_art"] > 0.03 for d in uncertain)
            label = "personalized" if likely_photo else "fixed"
            selected = min(uncertain, key=lambda d: d["confidence"])
        else:
            label = "fixed"
            selected = min(details, key=lambda d: d["confidence"])
        confidence = float(selected["confidence"])
        thumbnail = any(d["source"] == "thumbnail" for d in details)
        conflict = any(
            d["label"] == "fixed" and (d["real_human_photo"] or d["personal_name_in_artwork"])
            and d["exception"] in ("none", "unclear")
            for d in details
        )
        review = bool(uncertain or fetched["errors"] or thumbnail or conflict
                      or confidence < self.config.min_accept_confidence
                      or self.ocr is None or self.face is None or self.clip is None
                      or any(d["error"] for d in details))
        names = [
            name for d in details if isinstance(d["visible_personal_names"], list)
            for name in d["visible_personal_names"]
        ]
        return {
            "status": "classified", "classification": label, "confidence": round(confidence, 3),
            "reason": selected["reason"], "review_required": review,
            "source_used": "thumbnail" if thumbnail else "design",
            "image_count_checked": len(details), "face_count": sum(max(0, d["face_count"]) for d in details),
            "ocr_text": " || ".join(d["ocr_text"] for d in details)[:2200],
            "visible_personal_names": json.dumps(names, ensure_ascii=False),
            "exception": selected["exception"], "clip_top": selected["clip_top"],
            "details": details, "errors": errors,
        }
