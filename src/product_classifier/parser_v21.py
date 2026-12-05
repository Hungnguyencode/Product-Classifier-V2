"""Parser V2.1-strict: a PO-gated policy proposal, NOT used by any worker path (production keeps ``parse_assessment``).

Evidence (PERFORMANCE_OPTIMIZATION.md 13.5): every observed ``QWEN_INVALID_OUTPUT`` (18/18) was a well-formed V2
JSON object whose only defect was an evidence code outside the closed V2 vocabulary (``religious_art`` ...).

Contract:
* Backward compatible: any output V2 accepts gives the identical ``Assessment`` and no diagnostic.
* The single extra acceptance is out-of-vocabulary evidence. Those codes are dropped (never mapped or aliased),
  the model's own PER/FIX label is kept unchanged (no relabel, no FIX default), ``needs_review`` is forced true and
  the explicit diagnostic ``QWEN_EVIDENCE_UNKNOWN`` is returned for the row's error list.
* Strict schema on that recovery path: exactly the four V2 fields, no duplicate keys, correct types (bool is not a
  number), finite confidence in [0, 1], 1-8 evidence items that look like codes, no prose or second object; only
  the wrappers V2 already tolerates (one ``<think>`` block, one json code fence).
* Versioned: ``POLICY`` changes the policy identity, so a job's ``engine_signature`` changes and V2 checkpoints and
  V2.1 checkpoints can never be resumed into, or silently mixed with, each other.
"""

import hashlib
import json
import math
import re

from .policy_v2 import EVIDENCE_CODES, POLICY_VERSION, PROMPT_SHA256, Assessment, parse_assessment

PARSER_VERSION = "v21-strict-1"
POLICY = {"version": f"{POLICY_VERSION}+parser-{PARSER_VERSION}", "prompt": PROMPT_SHA256, "parser": PARSER_VERSION}
UNKNOWN_EVIDENCE = "QWEN_EVIDENCE_UNKNOWN"
INVALID = "QWEN_INVALID_OUTPUT"
FIELDS = frozenset({"classification", "confidence", "needs_review", "evidence"})
CODE = re.compile(r"[a-z][a-z0-9_]{0,63}")
MAX_OUTPUT = 4096
MAX_EVIDENCE = 8


def _unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate JSON field")
    return result


def _reject_constant(name):
    raise ValueError(f"Non-finite JSON constant {name}")


def _strict_object(raw):
    if not isinstance(raw, str) or len(raw) > MAX_OUTPUT:
        return None
    text = re.sub(r"^\s*<think>.*?</think>", "", raw, count=1, flags=re.S).strip()
    fence = re.fullmatch(r"\x60{3}(?:json)?\s*(.*?)\s*\x60{3}", text, flags=re.I | re.S)
    if fence:
        text = fence[1]
    try:
        # json.loads rejects trailing prose or a second object; parse_constant rejects NaN/Infinity.
        data = json.loads(text, object_pairs_hook=_unique, parse_constant=_reject_constant)
    except (ValueError, RecursionError):
        return None
    return data if isinstance(data, dict) and data.keys() == FIELDS else None


def parse_assessment_v21(raw):
    """Return ``(Assessment | None, diagnostics)``. Diagnostics are fixed codes; model text is never retained."""
    parsed = parse_assessment(raw)
    if parsed is not None:
        return parsed, ()
    data = _strict_object(raw)
    if data is None:
        return None, (INVALID,)
    label, confidence, review, evidence = (data[name] for name in ("classification", "confidence",
                                                                   "needs_review", "evidence"))
    if (label not in ("PER", "FIX") or type(confidence) not in (int, float) or not math.isfinite(confidence)
            or not 0 <= confidence <= 1 or type(review) is not bool or type(evidence) is not list
            or not 1 <= len(evidence) <= MAX_EVIDENCE
            or any(type(code) is not str or not CODE.fullmatch(code) for code in evidence)):
        return None, (INVALID,)
    known = tuple(dict.fromkeys(code for code in evidence if code in EVIDENCE_CODES))
    if len(known) == len(evidence):  # Only reachable for inputs V2 itself rejected for another reason.
        return None, (INVALID,)
    return Assessment(label, float(confidence), True, known), (UNKNOWN_EVIDENCE,)


def policy_identity():
    """Identity to pin in the engine signature if the PO enables this parser (see module docstring)."""
    return dict(POLICY, sha256=hashlib.sha256(json.dumps(POLICY, sort_keys=True).encode()).hexdigest())
