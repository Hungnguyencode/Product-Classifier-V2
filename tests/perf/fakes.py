"""Synthetic fixtures for the performance layer. No model, GPU, network or customer data."""

import json
import time
from threading import Lock
from types import SimpleNamespace
from unittest.mock import Mock

from product_classifier.runtime_v2 import Runtime


class OutOfMemory(RuntimeError):
    pass


def verdict(label="FIX", *, review=False, evidence=("generic_design",)):
    return json.dumps({"classification": label, "confidence": 0.8, "needs_review": review, "evidence": list(evidence)})


def row(title="fixture", product_type="print"):
    return dict(provider="", title=title, product_type=product_type, size="", thumbnail="", designs="fixture")


def art(token=b"pixel", source="design"):
    return {"image": SimpleNamespace(size=(1, 1), tobytes=lambda: token), "source": source}


def fetch(*artworks, errors=()):
    return {"artworks": list(artworks), "errors": list(errors)}


def helpers(*, ocr="synthetic text", faces=1, clip="portrait", margin=0.8, scores=None):
    return (SimpleNamespace(read=Mock(return_value=ocr)), SimpleNamespace(count=Mock(return_value=faces)),
            SimpleNamespace(score=Mock(return_value=(scores or {}, clip, margin))))


def respond(context, image_limit):
    """Deterministic fake model keyed on the product title inside the context."""
    if "boom" in context:
        raise RuntimeError("private detail")
    if "oom" in context and image_limit == 768:
        raise OutOfMemory("private")
    if "bad" in context:
        return "{not json"
    return verdict("PER", evidence=("personal_photo",)) if "per" in context else verdict()


class FakeQwen:
    """Single-sample worker. Subclass-free: add ``batched=True`` for a generate_batch implementation."""

    oom_error = OutOfMemory

    def __init__(self, *, batched=False, batch_limit=None, delay=0.0):
        self.calls, self.batch_sizes, self.lock = [], [], Lock()
        self.empty_cache = Mock()
        self.delay, self.batch_limit = delay, batch_limit
        if batched:
            self.generate_batch = self._generate_batch

    def generate(self, image, context, *, image_limit):
        with self.lock:
            self.calls.append((context, image_limit))
        if self.delay:
            time.sleep(self.delay)
        return respond(context, image_limit)

    def _generate_batch(self, images, contexts, *, image_limit):
        with self.lock:
            self.batch_sizes.append(len(contexts))
            self.calls.extend((context, image_limit) for context in contexts)
        if self.batch_limit is not None and len(contexts) > self.batch_limit:
            raise OutOfMemory("batch too large")
        if any("poison" in context for context in contexts) and len(contexts) > 1:
            raise RuntimeError("one poisoned sample breaks the padded batch")
        if self.delay:
            time.sleep(self.delay)
        return [respond(context, image_limit) for context in contexts]


def runtime(worker=None, **kwargs):
    return Runtime((worker or FakeQwen(),), helpers(**kwargs), (0,))


def media(index, _row):
    return fetch(art(index.to_bytes(4, "big")))
