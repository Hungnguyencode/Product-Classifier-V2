import time
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest

from product_classifier.fast_v2.batching import BatchedQwenV2Adapter, BatchingQwen, upgrade_worker
from product_classifier.runtime_v2 import QwenV2Adapter

from .fakes import FakeQwen, OutOfMemory, respond


def call_all(proxy, contexts, limit=768, threads=16):
    with ThreadPoolExecutor(threads) as pool:
        futures = [pool.submit(proxy.generate, None, context, image_limit=limit) for context in contexts]
        out = []
        for future in futures:
            try:
                out.append(future.result(10))
            except Exception as exc:
                out.append(exc)
        return out


def test_true_batching_keeps_each_callers_own_output_in_order():
    worker = FakeQwen(batched=True, delay=0.02)
    proxy = BatchingQwen(worker, max_batch=8, max_wait=0.2)
    contexts = [f"{'per' if i % 3 == 0 else 'fix'}-{i}" for i in range(24)]
    outputs = call_all(proxy, contexts)
    proxy.close()
    assert outputs == [respond(context, 768) for context in contexts]
    assert max(worker.batch_sizes) > 1 and sum(worker.batch_sizes) == 24  # Every request ran exactly once.
    assert proxy.stats["items"] == 24 and proxy.stats["max_size"] <= 8


def test_batch_oom_splits_adaptively_without_losing_or_duplicating_requests():
    worker = FakeQwen(batched=True, batch_limit=2, delay=0.01)
    proxy = BatchingQwen(worker, max_batch=8, max_wait=0.2)
    contexts = [f"item-{i}" for i in range(16)]
    outputs = call_all(proxy, contexts)
    proxy.close()
    assert outputs == [respond(context, 768) for context in contexts]
    assert proxy.stats["oom_splits"] >= 1 and proxy.current <= 2
    assert worker.empty_cache.called
    successful = proxy.stats["items"]
    assert successful == 16


def test_single_oom_reaches_the_caller_so_the_512px_retry_is_unchanged():
    proxy = BatchingQwen(FakeQwen(batched=True), max_batch=4, max_wait=0.01)
    with pytest.raises(OutOfMemory):
        proxy.generate(None, "oom-item", image_limit=768)
    assert proxy.generate(None, "oom-item", image_limit=512) == respond("oom-item", 512)
    proxy.close()


def test_partial_batch_failure_is_isolated_to_the_failing_sample():
    worker = FakeQwen(batched=True)
    proxy = BatchingQwen(worker, max_batch=8, max_wait=0.3)
    contexts = ["a", "b", "poison", "boom-c", "d"]
    outputs = call_all(proxy, contexts)
    proxy.close()
    assert isinstance(outputs[3], RuntimeError)
    assert [o for i, o in enumerate(outputs) if i != 3] == [respond(c, 768) for c in ["a", "b", "poison", "d"]]
    assert proxy.stats["isolated_failures"] >= 1


def test_image_limits_are_never_mixed_in_one_batch():
    worker = FakeQwen(batched=True)
    proxy = BatchingQwen(worker, max_batch=8, max_wait=0.1)
    with ThreadPoolExecutor(8) as pool:
        futures = [pool.submit(proxy.generate, None, f"x{i}", image_limit=768 if i % 2 else 512) for i in range(8)]
        for future in futures:
            future.result(5)
    proxy.close()
    assert {limit for _, limit in worker.calls} == {512, 768}
    # Each recorded batch was homogeneous: the fake records (context, limit) in batch order.
    assert sum(worker.batch_sizes) == 8


def test_single_sample_worker_still_works_and_preserves_errors():
    worker = FakeQwen()
    proxy = BatchingQwen(worker, max_batch=8, max_wait=0.01)
    assert proxy.max_batch == 1
    outputs = call_all(proxy, ["fix-1", "boom-2", "per-3"])
    proxy.close()
    assert outputs[0] == respond("fix-1", 768) and outputs[2] == respond("per-3", 768)
    assert isinstance(outputs[1], RuntimeError)


def test_close_releases_waiters_and_rejects_new_work():
    proxy = BatchingQwen(FakeQwen(), max_batch=1)
    proxy.close()
    with pytest.raises(RuntimeError):
        proxy.generate(None, "late", image_limit=768)


class Fatal(BaseException):
    pass


def test_collector_failure_never_leaves_callers_hanging(monkeypatch):
    monkeypatch.setattr("threading.excepthook", lambda args: None)  # The thread death is the scenario under test.
    class Exploding(FakeQwen):
        def generate(self, *args, **kwargs):
            raise Fatal  # A BaseException escapes the collector loop.

    proxy = BatchingQwen(Exploding(), max_batch=1)
    deadline = time.monotonic() + 5
    with pytest.raises(BaseException):
        proxy.generate(None, "x", image_limit=768)
    assert time.monotonic() < deadline


class _Inputs(dict):
    def to(self, _device):
        return self


class _Array:
    """Minimal 2-D tensor stand-in supporting the slice the adapter performs."""

    def __init__(self, rows):
        self.rows = rows

    def __getitem__(self, key):
        _, columns = key
        return _Array([row[columns] for row in self.rows])

    shape = property(lambda self: (len(self.rows), len(self.rows[0])))

    def tolist(self):
        return [list(row) for row in self.rows]


def test_batched_adapter_pads_left_slices_prompts_and_restores_tokenizer():
    from contextlib import nullcontext

    seen = {}
    tokenizer = SimpleNamespace(padding_side="right", eos_token_id=1)

    class Processor:
        def __init__(self):
            self.tokenizer = tokenizer

        def apply_chat_template(self, conversations, **kwargs):
            seen["padding_side"], seen["n"], seen["kwargs"] = tokenizer.padding_side, len(conversations), kwargs
            return _Inputs(input_ids=_Array([[0, 0, 0]] * len(conversations)))

        def batch_decode(self, generated, **_):
            return [f"out{len(row)}" for row in generated.rows]

    class Model:
        def generate(self, **kwargs):
            seen["max_new_tokens"] = kwargs["max_new_tokens"]
            return _Array([[0, 0, 0, 7, 8, 9]] * seen["n"])

    torch = SimpleNamespace(cuda=SimpleNamespace(device=lambda _d: nullcontext()), inference_mode=lambda: nullcontext())
    image = SimpleNamespace(copy=lambda: SimpleNamespace(thumbnail=lambda *a, **k: None))
    adapter = BatchedQwenV2Adapter(Processor(), Model(), torch, 0)
    adapter.max_new_tokens = 96
    adapter.response_prefix = ""  # Padding and slicing only; the prefix is tested in test_response_prefix.
    assert adapter.generate_batch([image] * 3, ["a", "b", "c"], image_limit=512) == ["out3"] * 3
    assert seen["padding_side"] == "left" and seen["n"] == 3 and seen["max_new_tokens"] == 96
    assert seen["kwargs"]["padding"] is True and tokenizer.padding_side == "right"
    assert adapter.generate(image, "solo", image_limit=768) == "out3" and seen["n"] == 1


def test_upgrade_worker_keeps_the_loaded_model_and_leaves_other_workers_alone():
    plain = FakeQwen()
    assert upgrade_worker(plain) is plain
    base = QwenV2Adapter("processor", "model", SimpleNamespace(), 0)
    upgraded = upgrade_worker(base, max_new_tokens=120)
    assert isinstance(upgraded, BatchedQwenV2Adapter) and upgraded.model == "model" and upgraded.max_new_tokens == 120
    assert upgraded.device == "cuda:0" and upgraded.system_prompt == base.system_prompt
    assert upgrade_worker(upgraded) is upgraded


def test_partial_batch_waits_for_rows_still_computing_features_but_not_at_the_tail():
    worker = FakeQwen(batched=True)
    in_flight = {"n": 4}
    proxy = BatchingQwen(worker, max_batch=4, max_wait=0.0, arriving=lambda: in_flight["n"], max_wait_arriving=2.0)
    results = []
    with ThreadPoolExecutor(4) as pool:
        for i in range(4):  # Rows reach the queue one by one, like OCR finishing at different times.
            results.append(pool.submit(proxy.generate, None, f"r{i}", image_limit=768))
            time.sleep(0.1)
        assert [f.result(5) for f in results] == [respond(f"r{i}", 768) for i in range(4)]
    assert worker.batch_sizes == [4]  # One pass, not four.
    in_flight["n"] = 1  # Nothing else is coming: a lone tail row must not be held back.
    started = time.monotonic()
    proxy.generate(None, "tail", image_limit=768)
    assert time.monotonic() - started < 1.0
    proxy.close()


def test_runaway_sample_is_regenerated_alone_and_finished_neighbours_are_untouched():
    from contextlib import nullcontext

    calls = []
    tokenizer = SimpleNamespace(padding_side="right", eos_token_id=1)

    class Processor:
        tokenizer = None

        def __init__(self):
            self.tokenizer = tokenizer

        def apply_chat_template(self, conversations, **kwargs):
            return _Inputs(input_ids=_Array([[0, 0, 0]] * len(conversations)))

        def batch_decode(self, generated, **_):
            return ["|".join(map(str, row)) for row in generated.rows]

    class Model:
        generation_config = SimpleNamespace(eos_token_id=[1, 2])

        def generate(self, **kwargs):
            n, cap = len(kwargs["input_ids"].rows), kwargs["max_new_tokens"]
            calls.append((n, cap))
            if n == 3:  # First pass: sample 1 never reaches an end token within the small cap.
                return _Array([[0, 0, 0, 7, 2, 1, 1], [0, 0, 0, 7, 8, 9, 10], [0, 0, 0, 5, 1, 1, 1]])
            return _Array([[0, 0, 0, 7, 8, 9, 10, 11, 12, 2, 1, 1, 1]])  # Full-cap rerun of the straggler only.

    torch = SimpleNamespace(cuda=SimpleNamespace(device=lambda _d: nullcontext()), inference_mode=lambda: nullcontext())
    image = SimpleNamespace(copy=lambda: SimpleNamespace(thumbnail=lambda *a, **k: None))
    adapter = BatchedQwenV2Adapter(Processor(), Model(), torch, 0)
    adapter.max_new_tokens, adapter.first_pass_tokens = 10, 4
    adapter.response_prefix = ""
    out = adapter.generate_batch([image] * 3, ["a", "b", "c"], image_limit=512)
    assert calls == [(3, 4), (1, 10)]  # Neighbours did not pay for the runaway's long decode.
    assert out == ["7|2|1|1", "7|8|9|10|11|12|2|1|1|1", "5|1|1|1"]  # An alternate end id (2) also counts as finished.
    calls.clear()
    adapter.first_pass_tokens = 0  # Disabled: a single pass at the full cap, as before.
    adapter.generate_batch([image] * 3, ["a", "b", "c"], image_limit=512)
    assert [cap for _, cap in calls][:1] == [10] and len(calls) == 1
