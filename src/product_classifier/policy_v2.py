"""V2 model policy, kept separate from the frozen V1 prompt and parser."""

import hashlib
import json
import math
import re
from dataclasses import dataclass

SYSTEM_PROMPT = """Classify the printable artwork as PER or FIX. Return one JSON object only.
PER means the artwork contains a personal photograph or clear personalization. A personal photograph can show someone from behind or without a visible face. Independent evidence includes a specific person's printed name, a family name or details, a commemorative collage, or a personalized subject. An illustration can be PER when it contains independent personalization. Printed artwork can be personal without needing changes.
Everyday photo style, memory collages, and cutout people or pets are contextual clues. A personal pet or subject cutout needs evidence of personalization. Stock pet photos, realistic art, cars, houses, or ambiguous names need context. Do not infer personalization simply because an image looks realistic or contains a person or an animal.
FIX includes commercial graphics, patterns, generic typography, landscapes, and fixed fan or decorative artwork when supported. Religious, tarot, or illustrated style does not override independent personalization. Do not infer identity or public-figure status from faces or names. For a product thumbnail, inspect the printed area and ignore models, props, and background.
Use the image as primary evidence. Title, OCR, face count, and CLIP are context and do not establish the label by themselves. If evidence remains ambiguous, give your best PER/FIX assessment and set needs_review=true. Do not require editable evidence or placeholders.
Return {"classification":"PER"|"FIX","confidence":0.0,"needs_review":true|false,"evidence":["personal_photo"|"personal_text"|"personal_collage"|"personal_subject"|"commercial_art"|"generic_design"|"ambiguous"]}."""
POLICY_VERSION = "v2-po-direction-1"
PROMPT_SHA256 = hashlib.sha256(SYSTEM_PROMPT.encode()).hexdigest()
EVIDENCE_CODES = (
    "personal_photo", "personal_text", "personal_collage", "personal_subject",
    "commercial_art", "generic_design", "ambiguous",
)


@dataclass(frozen=True)
class Assessment:
    classification: str
    confidence: float
    needs_review: bool
    evidence: tuple[str, ...]


def context(row, source, ocr, faces, clip_top, clip_margin):
    return (
        f"Product context only: title={row['title'][:180]!r}, type={row['product_type'][:90]!r}.\n"
        f"Artwork source: {source}. OCR clues={ocr[:900]!r}. Face detector boxes={faces}. "
        f"CLIP scene={clip_top!r}, photographic-vs-art margin={clip_margin}. Classify the printable area."
    )


def parse_assessment(raw):
    if not isinstance(raw, str):
        return None
    text = re.sub(r"<think>.*?</think>", "", raw, flags=re.S).strip()
    fence = re.fullmatch(r"\x60{3}(?:json)?\s*(.*?)\s*\x60{3}", text, flags=re.I | re.S)
    if fence:
        text = fence[1]
    try:
        data = json.loads(text)
        label = data["classification"]
        confidence = data["confidence"]
        review = data["needs_review"]
        evidence = data["evidence"]
    except (ValueError, KeyError, TypeError):
        return None
    if (label not in ("PER", "FIX") or type(confidence) not in (float, int) or not 0 <= confidence <= 1
            or not math.isfinite(confidence) or type(review) is not bool or not isinstance(evidence, list)
            or any(code not in EVIDENCE_CODES for code in evidence)):
        return None
    return Assessment(label, float(confidence), review or "ambiguous" in evidence, tuple(dict.fromkeys(evidence)))
