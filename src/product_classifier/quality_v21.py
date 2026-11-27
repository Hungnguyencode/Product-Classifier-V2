"""Opt-in V2.1 research candidates. Frozen V2 remains the production default."""

import hashlib
import json
import math
import re
from dataclasses import dataclass
from types import MappingProxyType

from .media import MediaLoader
from .policy_v2 import Assessment, EVIDENCE_CODES, SYSTEM_PROMPT

TARGETED = """
Look for distinct customer-specific details in the printed design even when the surrounding design is generic: a recipient or family name on an ornament or religious background, a personal sign-off in a letter, birth details (name, date, time, measurements), or a specific address or commemorative date in a personal context. Distinguish a recipient or household name from an artist's signature, brand, sponsor, fictional character, fandom reference, or example name in a commercial design. Use OCR to locate and corroborate text in the printable area.
Everyday photographs can show personal situations through candid framing, familiar settings, recurring subjects across a memory collage, or a pet photo or cutout plausibly used as a keepsake. Faces are not required. Prefer converging cues over realism alone. Stock photography, generic commercial illustration, religious artwork without independent personalization, and hands, faces or example imagery on a mockup are not customer-specific evidence."""

EXPLORATORY = """
For this experimental assessment, consider an individual or family photograph rendered in oil or watercolor, or a composed multi-pet portrait, only where the artwork has meaningful evidence of a customer-specific source: for example, distinctive subjects in an identifiable personal event or a coherent grouping with individualized details consistent with supplied reference photos. A painting effect, realistic rendering, a single realistic pet or the number of animals alone is insufficient. Preserve the existing treatment of ambiguous monograms, memes, unsigned poetry and blank templates."""

B2_TARGETED = TARGETED.replace(
    "Distinguish a recipient or household name from an artist's signature, brand, sponsor, fictional character, fandom reference, or example name in a commercial design.",
    "An illustrated design can contain customer-specific text: look for a recipient's name or surname, "
    "a name paired with a jersey number in a personalized team design, or a gift inscription addressed to someone. "
    "A name, illustrated athlete or number alone is inconclusive. Use its role in the design to distinguish "
    "customer-specific text from a generic placeholder, artist's signature, brand, sponsor, clearly licensed "
    "fictional character, fandom reference, generic commercial artwork or stock product mockup.",
).replace(
    "Prefer converging cues over realism alone.",
    "A clearly customer-specific everyday, family or personal group photograph can support PER without "
    "accompanying text. Distinguish it from generic stock, advertising, editorial, commercial or mockup imagery. "
    "Realism or multiple faces alone are inconclusive.",
)

RECOVERY_CODES = frozenset({"QWEN_JSON_WRAPPED", "QWEN_EVIDENCE_ALIAS", "QWEN_EVIDENCE_OMITTED"})
ALIASES = MappingProxyType({"commercial_artwork": "commercial_art", "personal_name": "personal_text",
                            "family_name": "personal_text"})
ALPHA_VERSION = "neutral-alpha-contrast-1"
PARSER_VERSION = "bounded-json-recovery-1"


@dataclass(frozen=True)
class Candidate:
    key: str
    prompt: str

    @property
    def identity(self):
        return {"version": f"v2.1-{self.key.lower()}-1", "prompt": hashlib.sha256(self.prompt.encode()).hexdigest(),
                "preprocessing": ALPHA_VERSION, "parser": PARSER_VERSION}


CANDIDATES = MappingProxyType({
    "A": Candidate("A", SYSTEM_PROMPT),
    "B": Candidate("B", SYSTEM_PROMPT + "\n" + TARGETED),
    "C": Candidate("C", SYSTEM_PROMPT + "\n" + TARGETED + "\n" + EXPLORATORY),
    "B2": Candidate("B2", SYSTEM_PROMPT + "\n" + B2_TARGETED),
})


def neutral_background(rgba):
    """Use white for dark foreground and gray for bright or mixed foreground."""
    sample = rgba
    # Pixel counts stay bounded while retaining thin marks in the sampled artwork.
    if sample.width * sample.height > 262144:
        from PIL import Image

        scale = 512 / max(rgba.size)
        sample = rgba.resize(tuple(max(1, round(side * scale)) for side in rgba.size), Image.Resampling.BOX)
    low, high = 0, 0
    pixels = sample.get_flattened_data() if hasattr(sample, "get_flattened_data") else sample.getdata()
    for r, g, b, alpha in pixels:
        if alpha < 24:
            continue
        luma = (299 * r + 587 * g + 114 * b) // 1000
        low += alpha if luma <= 72 else 0
        high += alpha if luma >= 192 else 0
    if not high:
        return 255
    return 119 if low >= high * 0.10 else 40


class CandidateMediaLoader(MediaLoader):
    def image_to_rgb(self, img):
        from PIL import Image, ImageOps

        if "A" not in img.getbands() and "transparency" not in img.info:
            return super().image_to_rgb(img)
        rgba = ImageOps.exif_transpose(img).convert("RGBA")
        if rgba.getchannel("A").getextrema()[0] == 255:
            return super().image_to_rgb(img)
        gray = neutral_background(rgba)
        canvas = Image.new("RGBA", rgba.size, (gray, gray, gray, 255))
        canvas.alpha_composite(rgba)
        return super().image_to_rgb(canvas.convert("RGB"))


def unique_fields(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate JSON field")
    return result


def harmless_wrapper(before, after):
    prefix = (
        r"(?:sure[,!.]?\s*)?(?:(?:here(?:'s| is)\s+(?:(?:the|my)\s+)?)?"
        r"(?:json\s+)?(?:result|answer|response|output|json)(?:\s+(?:object|response))?[:.!]?\s*)?"
        r"(?:`{3}(?:json)?\s*)?"
    )
    suffix = r"(?:`{3}\s*)?(?:(?:done|end of response|hope this helps)[.!]?)?"
    return re.fullmatch(prefix, before, re.I) and re.fullmatch(suffix, after, re.I)


def parse_candidate(raw):
    """Return a classification and fixed diagnostic codes without retaining output text."""
    invalid = (None, ("QWEN_INVALID_OUTPUT",))
    if not isinstance(raw, str) or len(raw) > 8192:
        return invalid
    text = re.sub(r"^\s*<think>.*?</think>", "", raw, count=1, flags=re.S).strip()
    start = text.find("{")
    if start < 0:
        return invalid
    try:
        obj, end = json.JSONDecoder(object_pairs_hook=unique_fields).raw_decode(text, start)
    except (ValueError, RecursionError):
        return invalid
    before, after = text[:start].strip(), text[end:].strip()
    if not harmless_wrapper(before, after) or ("```" in before) != ("```" in after):
        return invalid
    if not isinstance(obj, dict) or obj.keys() - {"classification", "confidence", "needs_review", "evidence"}:
        return invalid
    label, confidence, review = (obj.get(field) for field in ("classification", "confidence", "needs_review"))
    evidence = obj.get("evidence", [])
    if (label not in ("PER", "FIX") or type(confidence) not in (float, int) or not 0 <= confidence <= 1
            or not math.isfinite(confidence) or type(review) is not bool or not isinstance(evidence, list)
            or len(evidence) > 32 or any(not isinstance(item, str) for item in evidence)):
        return invalid
    diagnostics = {"QWEN_JSON_WRAPPED"} if before or after else set()
    if "evidence" not in obj:
        diagnostics.add("QWEN_EVIDENCE_OMITTED")
    codes = []
    for item in evidence:
        code = ALIASES.get(item, item)
        if code != item:
            diagnostics.add("QWEN_EVIDENCE_ALIAS")
        if code in EVIDENCE_CODES:
            codes.append(code)
        else:
            diagnostics.add("QWEN_EVIDENCE_OMITTED")
    return (Assessment(label, float(confidence), review or "ambiguous" in codes
                       or "QWEN_EVIDENCE_OMITTED" in diagnostics, tuple(dict.fromkeys(codes))),
            tuple(sorted(diagnostics)))
