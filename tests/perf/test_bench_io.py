"""Chunked media transport, the output recorder around the real fast engine, and the total-cap guard."""
import base64
from contextlib import nullcontext
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

from product_classifier.engine_v2 import EngineConfig
from product_classifier.fast_v2 import FastClassificationEngine, FastConfig, batching
from product_classifier.fast_v2.classifier import FastClassifierV2
from product_classifier.runtime_v2 import RESPONSE_PREFIX, Runtime
from verification.perf import bench_io, rc27_bench

from .fakes import helpers, media, row
from .test_integration import finish
from .test_response_prefix import PREFIX_IDS, Processor, torch


@pytest.fixture(autouse=True)
def transformers_stub(monkeypatch):
    """The capture imports transformers' processor list; the CPU test environment has no transformers."""
    import importlib.util
    import sys
    from types import ModuleType

    if importlib.util.find_spec("transformers") is None:
        monkeypatch.setitem(sys.modules, "transformers", ModuleType("transformers"))
        sys.modules["transformers"].LogitsProcessorList = list


class Queue:
    def __init__(self):
        self.parts = {}

    def put(self, value, partition=None):
        assert len(value) <= 1024 * 1024
        self.parts.setdefault(partition, []).append(value)

    def get_many(self, n, partition=None, timeout=None):
        got, self.parts[partition] = self.parts[partition][:n], self.parts[partition][n:]
        return got


def entry(url, data):
    return url, base64.b64encode(data), "image/png"


def test_media_round_trips_through_small_chunks_and_partitions(monkeypatch):
    monkeypatch.setattr(bench_io, "CHUNK", 7)
    monkeypatch.setattr(bench_io, "PARTITION_BYTES", 100)
    originals = {f"https://example.invalid/{i}": bytes([i]) * size for i, size in enumerate((0, 5, 90, 250, 33))}
    queue = Queue()
    manifest = bench_io.send_media(queue, (entry(url, data) for url, data in originals.items()))
    assert len(queue.parts) > 1
    assert bench_io.receive_media(queue, manifest) == {u: (d, "image/png") for u, d in originals.items()}


@pytest.mark.parametrize("damage", ["drop", "change"])
def test_lost_or_damaged_media_stops_the_run(damage):
    queue = Queue()
    manifest = bench_io.send_media(queue, [entry("u", b"payload")])
    if damage == "drop":
        queue.parts["p0"].clear()
    else:
        queue.parts["p0"][0] = b"Payload"
    with pytest.raises(RuntimeError):
        bench_io.receive_media(queue, manifest)


class Model:
    def generate(self, **kwargs):
        ids = kwargs["input_ids"]
        return np.concatenate([ids, np.tile([7, 8, 1], (len(ids), 1))], axis=1).view(type(ids))


class Adapter(batching.BatchedQwenV2Adapter):
    """The fake media has no pixels: give the real adapter a real image."""

    def generate_batch(self, images, contexts, **kwargs):
        return super().generate_batch([Image.new("RGB", (8, 8))] * len(images), contexts, **kwargs)


def test_recorder_links_every_output_to_its_rows_without_changing_results(tmp_path):
    completion = 'FIX","confidence":0.9,"needs_review":false,"evidence":["commercial_art"]}'
    cuda = SimpleNamespace(device=lambda _d: nullcontext(), OutOfMemoryError=MemoryError, empty_cache=lambda: None)
    shim = SimpleNamespace(**{**vars(torch), "cuda": cuda})
    adapter = Adapter(Processor(completion), Model(), shim, 0)
    rows = [row(f"fix {i}") for i in range(5)]
    original = batching.BatchedQwenV2Adapter.generate_batch
    recorder = bench_io.Recorder(batching, batching.BatchedQwenV2Adapter, FastClassifierV2)
    with recorder:
        engine = FastClassificationEngine(tmp_path, load_row=media, config=EngineConfig(media_revision="sha"),
                                          fast=FastConfig(batch_size=4),
                                          runtime_factory=lambda _: Runtime((adapter,), helpers(), (0,)))
        job = engine.start(rows)
        finish(engine, job)
        records = recorder.take()
        assert recorder.take() == []
    assert batching.BatchedQwenV2Adapter.generate_batch is original and "generate_batch" in vars(batching.BatchedQwenV2Adapter)
    assert [r["classification"] for r in engine.results(job)] == ["FIX"] * 5
    assert {position for r in records for position in r["rows"]} == set(range(5))
    for record in records:
        assert record["raw"] == RESPONSE_PREFIX + completion and record["stop"] == "end_token"
        assert record["output_tokens"] == 3 and record["prompt_tokens"] == 2 + len(PREFIX_IDS)
        assert record["batch_seconds"] >= 0 and record["batch_size"] >= 1
    out = rc27_bench._outputs(records)
    assert out["invalid"] == 0 and out["starting_with_forced_json"] == len(records)


def test_earlier_charges_count_against_the_total_cap(tmp_path):
    worst = rc27_bench.worst_case_usd(rc27_bench.STARTUP_SECONDS, rc27_bench.TIMEOUT_MINUTES)
    assert worst <= rc27_bench.MAX_BUDGET_USD == 0.25 and 0.4667 + worst <= rc27_bench.TOTAL_CAP_USD
    with pytest.raises(SystemExit, match="STOP"):
        rc27_bench.main([str(tmp_path / "s.json"), str(tmp_path / "work"), "--prior-usd", "0.50", "--yes"])
    with pytest.raises(SystemExit, match="outside the repository"):
        rc27_bench.main([str(tmp_path / "s.json"), "runtime/work", "--prior-usd", "0.3", "--yes"])


class Scores:
    """Logits stand-in: ``float().softmax(-1)[:, ids].tolist()`` as the capture uses it."""

    def __init__(self, rows):
        self.rows = rows

    def float(self):
        return self

    def softmax(self, _dim):
        return self

    def __getitem__(self, key):
        _, columns = key
        return Scores([[row[c] for c in columns] for row in self.rows])

    def tolist(self):
        return self.rows


class ScoringModel(Model):
    def generate(self, **kwargs):
        for processor in kwargs.get("logits_processor", []):
            processor(kwargs["input_ids"], Scores([[0.7, 0.2, 0.1]] * len(kwargs["input_ids"])))
        return super().generate(**kwargs)


def test_label_probabilities_are_kept_without_changing_outputs(tmp_path):
    completion = 'PER","confidence":0.9,"needs_review":false,"evidence":["personal_text"]}'
    cuda = SimpleNamespace(device=lambda _d: nullcontext(), OutOfMemoryError=MemoryError, empty_cache=lambda: None)
    model = ScoringModel()
    adapter = Adapter(Processor(completion), model, SimpleNamespace(**{**vars(torch), "cuda": cuda}), 0)
    recorder = bench_io.Recorder(batching, batching.BatchedQwenV2Adapter, FastClassifierV2)
    recorder._label_ids = (0, 1)
    with recorder:
        engine = FastClassificationEngine(tmp_path, load_row=media, config=EngineConfig(media_revision="sha"),
                                          fast=FastConfig(batch_size=4),
                                          runtime_factory=lambda _: Runtime((adapter,), helpers(), (0,)))
        job = engine.start([row(f"per {i}") for i in range(3)])
        finish(engine, job)
        records = recorder.take()
    assert records and all(r["label_probability"] == {"PER": 0.7, "FIX": 0.2} for r in records)
    assert all(r["raw"] == RESPONSE_PREFIX + completion for r in records)
    assert "generate" not in vars(model)  # The model is back to its own method.


def test_label_token_ids_follow_the_prefix_boundary():
    vocabulary = {RESPONSE_PREFIX: [11, 12, 13], "PER": [21], "FIX": [22], '","': [31]}

    class Tokenizer:
        def __call__(self, text, add_special_tokens):
            ids = []
            while text:
                piece = next(p for p in sorted(vocabulary, key=len, reverse=True) if text.startswith(p))
                ids += vocabulary[piece]
                text = text[len(piece):]
            return {"input_ids": ids}

    assert bench_io.label_token_ids(Tokenizer()) == (21, 22)
