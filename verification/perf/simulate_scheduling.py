"""SIMULATED scheduling comparison (sleep-based fakes). It validates pipeline overlap and batching logic only.

The latencies below are assumptions, not measurements. It says nothing about real T4 throughput or quality.
"""

import argparse
import json
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

from product_classifier.engine_v2 import ClassificationEngine, EngineConfig
from product_classifier.fast_v2 import FastClassificationEngine, FastConfig
from product_classifier.runtime_v2 import Runtime

VERDICT = json.dumps({"classification": "FIX", "confidence": 0.8, "needs_review": False, "evidence": ["generic_design"]})


class OOM(RuntimeError):
    pass


def build(args, batched):
    def pause(seconds):
        def inner(*_a, **_k):
            time.sleep(seconds)
        return inner

    class Qwen:
        oom_error = OOM

        def empty_cache(self):
            pass

        def generate(self, image, context, *, image_limit):
            time.sleep(args.qwen_single)
            return VERDICT

        if batched:
            def generate_batch(self, images, contexts, *, image_limit):
                time.sleep(args.qwen_single + (len(contexts) - 1) * args.qwen_marginal)
                return [VERDICT] * len(contexts)

    ocr = SimpleNamespace(read=lambda image: time.sleep(args.ocr) or "")
    face = SimpleNamespace(count=lambda image: time.sleep(0.001) or 0)
    clip = SimpleNamespace(score=lambda image: time.sleep(args.clip) or ({}, "portrait", 0.5))
    return Runtime((Qwen(),), (ocr, face, clip), (0,))


def run(args, fast):
    def load(index, _row):
        time.sleep(args.media)
        image = SimpleNamespace(size=(1, 1), tobytes=lambda: index.to_bytes(4, "big"))
        return {"artworks": [{"image": image, "source": "design"}], "errors": []}

    rows = [dict(provider="", title=f"t{i}", product_type="p", size="", thumbnail="", designs="d") for i in range(args.rows)]
    with tempfile.TemporaryDirectory() as folder:
        factory = lambda _c: build(args, fast)
        engine = (FastClassificationEngine(Path(folder), load_row=load, runtime_factory=factory,
                                           fast=FastConfig(batch_size=args.batch))
                  if fast else ClassificationEngine(Path(folder), load_row=load, runtime_factory=factory))
        tick = time.perf_counter()
        job = engine.start(rows)
        while engine.status(job)["state"] in ("STARTING", "RUNNING"):
            time.sleep(0.01)
        return time.perf_counter() - tick, engine.status(job)["processed"]


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    for name, default in (("rows", 80), ("batch", 8), ("media", 0.02), ("ocr", 0.03), ("clip", 0.01),
                          ("qwen_single", 0.15), ("qwen_marginal", 0.03)):
        cli.add_argument(f"--{name.replace('_', '-')}", type=type(default), default=default, dest=name)
    args = cli.parse_args()
    (v2, n1), (fast, n2) = run(args, False), run(args, True)
    print(json.dumps({"SIMULATED": True, "assumptions": vars(args), "v2_seconds": round(v2, 2),
                      "fast_seconds": round(fast, 2), "speedup": round(v2 / fast, 2), "rows": [n1, n2]}))
