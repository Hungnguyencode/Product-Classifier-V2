"""Opt-in Qwen precision loader: NF4 stays the production loader; fp16/bf16 load the same pinned snapshot offline."""

import sys
import types

import pytest

from product_classifier.fast_v2 import precision


class FakeCuda:
    def __init__(self, major):
        self.major = major

    def get_device_capability(self, device):
        return (self.major, 5)

    def device(self, device):
        import contextlib
        return contextlib.nullcontext()


def fake_torch(major):
    return types.SimpleNamespace(cuda=FakeCuda(major), float16="fp16", bfloat16="bf16")


@pytest.fixture
def transformers(monkeypatch):
    calls = []

    class Model:
        def eval(self):
            return self

    class Auto:
        @staticmethod
        def from_pretrained(*args, **kwargs):
            calls.append(("model", args, kwargs))
            return Model()

    class Processor:
        @staticmethod
        def from_pretrained(*args, **kwargs):
            calls.append(("processor", args, kwargs))
            return "processor"

    module = types.SimpleNamespace(AutoModelForImageTextToText=Auto, AutoProcessor=Processor)
    monkeypatch.setitem(sys.modules, "transformers", module)
    return calls


def test_unknown_precision_is_refused():
    with pytest.raises(ValueError):
        precision.load_qwen(fake_torch(8), 0, "int8")


def test_nf4_uses_the_unchanged_production_loader(monkeypatch):
    seen = []
    monkeypatch.setattr(precision, "_load_qwen", lambda torch, device, adapter: seen.append(device) or "nf4-worker")
    assert precision.load_qwen(fake_torch(7), 0, "nf4") == "nf4-worker" and seen == [0]


def test_bf16_needs_ampere(transformers):
    with pytest.raises(RuntimeError, match="Ampere"):
        precision.load_qwen(fake_torch(7), 0, "bf16")
    assert transformers == []  # Refused before touching any weights.


@pytest.mark.parametrize("name, dtype", [("fp16", "fp16"), ("bf16", "bf16")])
def test_unquantized_loads_are_pinned_offline_and_unquantized(transformers, name, dtype):
    adapter = precision.load_qwen(fake_torch(8), 0, name, adapter=lambda p, m, t, d: (p, m, d))
    model = [c for c in transformers if c[0] == "model"][0][2]
    processor = [c for c in transformers if c[0] == "processor"][0][2]
    assert model["dtype"] == dtype and model["local_files_only"] and model["revision"] == precision.QWEN_REV
    assert "quantization_config" not in model and model["device_map"] == {"": 0}
    assert processor["local_files_only"] and processor["max_pixels"] == 768 ** 2 and processor["min_pixels"] == 224 ** 2
    assert adapter[0] == "processor" and adapter[2] == 0


def test_backend_probe_never_raises(monkeypatch):
    monkeypatch.setitem(sys.modules, "transformers.models.qwen3_5", None)
    assert "error" in precision.linear_attention_backend()
