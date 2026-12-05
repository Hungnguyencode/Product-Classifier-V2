"""CPU-only media arms: real network + real RecoveryMedia policies, emulated Qwen/helpers.

Isolates media scheduling from GPU speed. Qwen is emulated with the measured T4 batch latency (about 2 s + 0.7 s per
sample at batch 12), so the inference stage still overlaps the media stage as in the worker. Labels are meaningless
here; media outcome, Recovery success and failure reasons are real.
"""

import hashlib
import json
import threading
import time
from pathlib import Path
import tempfile

from product_classifier import production_media
from product_classifier.runtime_v2 import Runtime

from verification.perf.media_bench import media_arm

VERDICT = json.dumps({"classification": "FIX", "confidence": 0.5, "needs_review": True, "evidence": ["ambiguous"]})


class EmulatedQwen:
    oom_error = MemoryError
    system_prompt = "emulated"

    def __init__(self, base=2.0, per_sample=0.7):
        self.base, self.per_sample = base, per_sample

    def empty_cache(self):
        pass

    def generate(self, image, context, *, image_limit):
        return self.generate_batch([image], [context], image_limit=image_limit)[0]

    def generate_batch(self, images, contexts, *, image_limit):
        time.sleep(self.base + self.per_sample * len(contexts))
        return [VERDICT] * len(contexts)


class _Ocr:
    def read(self, image):
        return ""


class _Face:
    def count(self, image):
        return 0


class _Clip:
    def score(self, image):
        return {"photo": 0.5, "art": 0.5}, "photo", 0.0


_ORIGINAL_CONNECT = production_media._PublicHTTPS.connect


def _instrument_connect(stats):
    original = _ORIGINAL_CONNECT
    lock = threading.Lock()

    def connect(self):
        tick = time.perf_counter()
        try:
            return original(self)
        finally:
            with lock:
                stats["connects"] += 1
                stats["connect_seconds"] += time.perf_counter() - tick

    production_media._PublicHTTPS.connect = connect


def run_media_plan(payload, plan, on_arm=None):
    rows, hosts = payload["rows"], set(payload["hosts"])
    sha = hashlib.sha256(json.dumps(rows, sort_keys=True).encode()).hexdigest()
    work = Path(tempfile.mkdtemp(prefix="pc-media-"))
    runtime = Runtime((EmulatedQwen(),), (_Ocr(), _Face(), _Clip()), (0,))
    report = {"arms": {}, "order": [arm["name"] for arm in plan["arms"]]}
    for arm in plan["arms"]:
        connect = {"connects": 0, "connect_seconds": 0.0}
        _instrument_connect(connect)
        tick = time.perf_counter()
        try:
            out = media_arm(arm["name"], rows, hosts, runtime, sha, work, media_workers=arm["loaders"],
                            adaptive=arm.get("gate") is not None, gate_mode=arm.get("gate") or "fixed",
                            host_limit=arm.get("host_cap", 4), dedup_bytes=arm.get("dedup_bytes", 0),
                            first_pass=0, normal_seconds=arm.get("normal_seconds", 300),
                            retry_seconds=arm.get("retry_seconds", 900))
            out["connect"] = connect
            out["arm_seconds"] = time.perf_counter() - tick
            report["arms"][arm["name"]] = out
        except Exception as exc:
            report["arms"][arm["name"]] = {"error": f"{type(exc).__name__}: {str(exc)[:200]}"}
        finally:
            production_media._PublicHTTPS.connect = _ORIGINAL_CONNECT
        if on_arm is not None:
            on_arm(report)
    return report
