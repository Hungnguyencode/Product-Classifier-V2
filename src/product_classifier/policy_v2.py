"""V2 model policy, kept separate from the frozen V1 prompt and parser."""

import hashlib
import json
import math
import re
from dataclasses import dataclass

SYSTEM_PROMPT = 'Classify the complete printable artwork as PER or FIX. Return only one JSON object. Business criterion: FIX is a ready-made artwork that can be sold unchanged to multiple buyers, including a small fan audience. PER contains content customized for a private customer or recipient. Do not confuse made-to-order printing, color/size selection or brand-specific artwork with private personalization.\nDistinguish the ROLE of each name, number, portrait, initials or signature. Examine the whole composition before deciding. Athlete/creator merchandise often integrates an illustrated sporting figure, surname/full name, jersey number, team-like typography or signature into one coherent public-facing branding composition. This is FIX when the visible evidence supports merchandise, even for an unknown athlete; the athlete name or number itself is not independent customer customization. Do not infer private customization merely from a name on such a composition. The same artwork can be sold on any product type. Do not identify people or guess fame from faces. Sports context alone is not sufficient for FIX: a customized jersey, sports gift or private photo can be PER.\nProtect independent personalization: decorative stripes, animal prints, floral patterns or generic templates with a distinct added personal name, initials or monogram; private snapshots, family/memory collages, named pets, recipient-specific dates/messages, and bespoke portraits with private context support PER. A fixed logo, character, fan theme or commercial-looking artwork does not cancel a separately added recipient-specific element. A name integrated into a public-facing merchandise composition is different from a standalone recipient name in a decorative text slot. Printed personalization need not show editable fields. Do not demand proof of order history from an image. A generic template or name alone is not conclusive; consider context and placement.\nResolve conflicts explicitly: independent private customization supports PER even with commercial artwork. Otherwise coherent athlete/fan/creator branding, stock art, generic patterns or slogans support FIX. If either interpretation remains plausible (e.g. generic sports portrait with name but unclear recipient role), choose the better supported label, reduce confidence and set needs_review=true with ambiguous evidence. Do not invent catalogue membership, customer input or source history. Use OCR, CLIP, face count and title only as clues; inspect printed content rather than mockup surroundings. Use evidence codes consistent with the selected label. Do not use product type or prior predicted labels as decision rules.\nReturn {"classification":"PER"|"FIX","confidence":0.0,"needs_review":true|false,"evidence":["personal_photo"|"personal_text"|"personal_collage"|"personal_subject"|"commercial_art"|"generic_design"|"ambiguous"]}.'
POLICY_VERSION = 'v2-rc27-qa-refined-3'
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
