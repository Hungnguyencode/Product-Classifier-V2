"""The forced JSON start: it must not choose a label, loosen the parser or apply to any other prompt."""
from contextlib import nullcontext
from types import SimpleNamespace

import numpy as np
import pytest

from product_classifier.fast_v2.batching import BatchedQwenV2Adapter, upgrade_worker
from product_classifier.policy_v2 import SYSTEM_PROMPT, parse_assessment
from product_classifier.runtime_v2 import RESPONSE_PREFIX, QwenV2Adapter, start_answer

PREFIX_IDS = [101, 102, 103]
torch = SimpleNamespace(
    tensor=lambda data, dtype=None, device=None: np.array(data, dtype=dtype).view(Tensor),
    cat=lambda parts, dim: np.concatenate(parts, axis=dim).view(Tensor),
    cuda=SimpleNamespace(device=lambda _d: nullcontext()), inference_mode=nullcontext,
)


class Tensor(np.ndarray):
    device = "cpu"


class Tokenizer:
    padding_side, eos_token_id = "right", 1

    def __call__(self, text, add_special_tokens):
        assert text == RESPONSE_PREFIX and add_special_tokens is False
        return {"input_ids": PREFIX_IDS}


class Inputs(dict):
    def to(self, _device):
        return self


class Processor:
    def __init__(self, completion):
        self.tokenizer, self.completion = Tokenizer(), completion

    def apply_chat_template(self, conversations, **_):
        rows = 1 if isinstance(conversations[0], dict) else len(conversations)  # One chat, or a batch.
        return Inputs(input_ids=torch.tensor([[0, 5, 6]] * rows), attention_mask=torch.tensor([[0, 1, 1]] * rows),
                      pixel_values=torch.tensor([[0.5]]))

    def batch_decode(self, generated, **_):
        return [self.completion] * len(generated)


class Model:
    def generate(self, **kwargs):
        self.seen = kwargs
        ids = kwargs["input_ids"]
        return np.concatenate([ids, np.full((len(ids), 1), 1)], axis=1).view(Tensor)


def image():
    return SimpleNamespace(copy=lambda: SimpleNamespace(thumbnail=lambda *a, **k: None))


def test_prefix_stops_before_the_label_so_the_model_still_chooses_it():
    assert RESPONSE_PREFIX == '{"classification":"'
    assert "PER" not in RESPONSE_PREFIX and "FIX" not in RESPONSE_PREFIX
    assert '{"classification":' in SYSTEM_PROMPT  # The same field name the policy asks for.
    for label in ("PER", "FIX"):
        answer = RESPONSE_PREFIX + label + '","confidence":0.9,"needs_review":false,"evidence":["commercial_art"]}'
        assert parse_assessment(answer).classification == label


@pytest.mark.parametrize("completion", ["Based on the visual evidence, FIX.", 'OTHER","confidence":1}', "", 'PER"'])
def test_prefix_does_not_make_a_bad_completion_valid(completion):
    assert parse_assessment(RESPONSE_PREFIX + completion) is None


def test_start_answer_extends_every_row_and_leaves_other_inputs_alone():
    inputs = Processor("").apply_chat_template([None, None])
    pixels = inputs["pixel_values"]
    start_answer(torch, inputs, Tokenizer(), RESPONSE_PREFIX)
    assert inputs["input_ids"].tolist() == [[0, 5, 6, *PREFIX_IDS]] * 2
    assert inputs["attention_mask"].tolist() == [[0, 1, 1, 1, 1, 1]] * 2  # Left padding stays masked.
    assert inputs["pixel_values"] is pixels


def test_start_answer_with_no_prefix_is_a_no_op():
    inputs = {"input_ids": object()}
    assert start_answer(None, inputs, None, "") is inputs


@pytest.mark.parametrize("cls", [QwenV2Adapter, BatchedQwenV2Adapter])
def test_generation_continues_the_prefix_and_returns_a_complete_answer(cls):
    completion = 'FIX","confidence":0.9,"needs_review":false,"evidence":["commercial_art"]}'
    model = Model()
    adapter = cls(Processor(completion), model, torch, 0)
    out = adapter.generate(image(), "context", image_limit=768)
    assert out == RESPONSE_PREFIX + completion and parse_assessment(out).classification == "FIX"
    assert model.seen["input_ids"].tolist() == [[0, 5, 6, *PREFIX_IDS]]
    assert model.seen["max_new_tokens"] == 220  # The token budget is unchanged.


def test_batched_answers_are_all_complete():
    model = Model()
    adapter = BatchedQwenV2Adapter(Processor("x"), model, torch, 0)
    assert adapter.generate_batch([image()] * 3, ["a", "b", "c"], image_limit=768) == [RESPONSE_PREFIX + "x"] * 3
    assert model.seen["input_ids"].tolist() == [[0, 5, 6, *PREFIX_IDS]] * 3


@pytest.mark.parametrize("cls", [QwenV2Adapter, BatchedQwenV2Adapter])
def test_another_prompt_is_not_forced(cls):
    model = Model()
    adapter = cls(Processor("free text"), model, torch, 0)
    adapter.system_prompt = "an experimental prompt"
    assert adapter.generate(image(), "context", image_limit=768) == "free text"
    assert model.seen["input_ids"].tolist() == [[0, 5, 6]]


def test_upgraded_worker_keeps_the_prefix_setting():
    base = QwenV2Adapter("processor", "model", SimpleNamespace(), 0)
    assert upgrade_worker(base).forced_start() == RESPONSE_PREFIX
    base.response_prefix = ""
    assert upgrade_worker(base).forced_start() == ""
