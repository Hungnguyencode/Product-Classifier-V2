"""Conservative deterministic fast path. Disabled by default; Qwen remains the arbiter for everything else.

Policy guard rails (CLASSIFICATION_POLICY.md):
* Only a FIX shortcut exists. Realism, faces or people never establish PER, so there is no PER shortcut.
* Absence of names or faces does not prove FIX: the shortcut fires only for a design CLIP sees as a pure
  decorative/typographic pattern, with no OCR text at all, no face, a clearly non-photographic margin, a
  confident CLIP gap and no personalization hint in the title.
* A failed or partial media/helper result never reaches the router (the caller passes ``helper_errors``).
* Thumbnails always go to Qwen (models, props and backgrounds make the printed area unreliable).

``mode``: ``off`` (default, no effect), ``shadow`` (observe agreement with Qwen only, output unchanged),
``active`` (skip Qwen when every guard holds). ``active`` refuses to start without a validated calibration record.
"""

from dataclasses import asdict, dataclass
from threading import Lock

from ..policy_v2 import Assessment

MODES = ("off", "shadow", "active")
CALIBRATION_KEYS = ("validated", "calibration_set", "test_set", "fix_precision", "routed_count", "approved_by")
BLOCKING_TERMS = ("personalized", "personalised", "custom", "name", "photo", "family", "pet", "memorial",
                  "memory", "birthday", "wedding", "initial", "monogram")


class RouterError(ValueError):
    pass


@dataclass(frozen=True)
class RouterConfig:
    mode: str = "off"
    fix_clip_classes: tuple = ("typography",)
    max_ocr_chars: int = 0
    max_photo_margin: float = -0.05
    min_top_gap: float = 0.03
    fix_confidence: float = 0.9
    needs_review: bool = True
    blocking_terms: tuple = BLOCKING_TERMS
    min_fix_precision: float = 0.99
    min_routed_count: int = 100
    calibration: dict | None = None

    def __post_init__(self):
        if self.mode not in MODES:
            raise RouterError("Router mode must be off, shadow or active")
        if not 0 <= self.fix_confidence <= 1 or self.max_ocr_chars < 0:
            raise RouterError("Invalid router thresholds")
        if self.mode == "active":
            record = self.calibration
            if (not isinstance(record, dict) or any(key not in record for key in CALIBRATION_KEYS)
                    or record["validated"] is not True or not record["approved_by"]
                    or not record["calibration_set"] or not record["test_set"]
                    or record["calibration_set"] == record["test_set"]
                    or not isinstance(record["fix_precision"], (int, float))
                    or record["fix_precision"] < self.min_fix_precision
                    or type(record["routed_count"]) is not int or record["routed_count"] < self.min_routed_count):
                raise RouterError("Active routing requires a validated calibration record measured on a held-out "
                                  "test set that is separate from the calibration set")

    @property
    def identity(self):
        data = asdict(self)
        data.pop("calibration")
        return data


class Router:
    def __init__(self, config=RouterConfig()):
        self.config = config
        self.active = config.mode == "active"
        self.shadow = config.mode == "shadow"
        self._lock = Lock()
        self.counts = {}
        self.samples = []  # Shadow observations for offline calibration, bounded.

    def _count(self, name):
        with self._lock:
            self.counts[name] = self.counts.get(name, 0) + 1

    def evaluate(self, row, source, ocr, faces, clip_top, margin, gap, helper_errors):
        """Return (Assessment | None, reason). None always means: ask Qwen."""
        cfg = self.config
        if helper_errors:
            return None, "helper_error"
        if source != "design":
            return None, "not_design"
        if faces != 0:
            return None, "face_or_face_error"
        if len(ocr.strip()) > cfg.max_ocr_chars:
            return None, "ocr_text"
        if clip_top not in cfg.fix_clip_classes:
            return None, "clip_class"
        if gap is None or gap < cfg.min_top_gap or margin > cfg.max_photo_margin:
            return None, "weak_clip"
        title = f"{row.get('title', '')} {row.get('product_type', '')}".lower()
        if any(term in title for term in cfg.blocking_terms):
            return None, "title_hint"
        return Assessment("FIX", cfg.fix_confidence, cfg.needs_review, ("generic_design",)), "routed_fix"

    def route(self, row, source, ocr, faces, clip_top, margin, gap, helper_errors):
        verdict, reason = self.evaluate(row, source, ocr, faces, clip_top, margin, gap, helper_errors)
        self._count(reason if verdict is None else "routed_fix")
        return verdict

    def observe(self, index, row, source, ocr, faces, clip_top, margin, gap, helper_errors, qwen_result):
        """Shadow mode: record what the router would do beside what Qwen did. Never alters the output."""
        verdict, reason = self.evaluate(row, source, ocr, faces, clip_top, margin, gap, helper_errors)
        candidate, codes = qwen_result
        label = candidate.classification if candidate is not None else None
        outcome = "abstain" if verdict is None else ("agree" if label == "FIX" else "disagree")
        self._count(f"shadow_{outcome}")
        with self._lock:
            if len(self.samples) < 50_000:
                self.samples.append({"row_index": index, "source": source, "ocr_chars": len(ocr), "faces": faces,
                                     "clip_top": clip_top, "margin": margin, "gap": gap, "router": reason,
                                     "qwen": label, "qwen_errors": list(codes)})
