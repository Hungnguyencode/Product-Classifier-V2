"""True Qwen batching behind the unchanged single-sample worker interface.

``BatchingQwen`` lets many classifier threads call ``generate`` as before. A single collector thread groups the
waiting requests into one ``generate_batch`` call, so the GPU decodes several samples per step instead of one.
Per-request results, errors and ordering are preserved: a request always receives its own output or its own exception.
"""

import os
import time
from collections import deque
from threading import Condition, Event, Lock, Thread

from ..runtime_v2 import QwenV2Adapter, start_answer


TIMELINE_BATCHES = 32  # Per-batch telemetry for the first batches of each engine window (bounded log size).


def _compiled_files():
    """``(files, native)`` in the job's private Triton cache: a batch that adds files compiled (or autotuned) a
    kernel; ``native`` counts the host launcher libraries (``*.so``), which the persistent cache never restores and
    Triton therefore rebuilds with the C compiler in every new process (section 19: 7 new files in the first batch
    of every v18 job). None when unknown."""
    root = os.environ.get("TRITON_CACHE_DIR")
    if not root:
        return None
    try:
        total = native = 0
        for _, _, files in os.walk(root):
            total += len(files)
            native += sum(1 for name in files if name.endswith(".so"))
        return total, native
    except OSError:
        return None


TOKEN_STATS = {"prompt_tokens": 0, "padded_prompt_tokens": 0, "generated_tokens": 0, "decode_steps": 0,
               "max_generated": 0, "calls": 0, "samples": 0, "straggler_samples": 0}
_STATS_LOCK = Lock()


def reset_token_stats():
    with _STATS_LOCK:
        for key in TOKEN_STATS:
            TOKEN_STATS[key] = 0


def _record_tokens(inputs, generated, prompt_length, pad_id):
    """Best-effort accounting for benchmarks; never affects generation."""
    try:
        mask = inputs["attention_mask"]
        new = generated[:, prompt_length:]
        produced = (new != pad_id).sum(dim=1)
        with _STATS_LOCK:
            TOKEN_STATS["prompt_tokens"] += int(mask.sum())
            TOKEN_STATS["padded_prompt_tokens"] += int(mask.numel())
            TOKEN_STATS["generated_tokens"] += int(produced.sum())
            TOKEN_STATS["decode_steps"] += int(new.shape[1])
            TOKEN_STATS["max_generated"] = max(TOKEN_STATS["max_generated"], int(produced.max()))
            TOKEN_STATS["calls"] += 1
            TOKEN_STATS["samples"] += int(mask.shape[0])
    except Exception:
        pass


class BatchedQwenV2Adapter(QwenV2Adapter):
    """QwenV2Adapter with a padded batched ``generate``. A batch of one is the original single-sample path."""

    max_new_tokens = 220
    # A padded batch decodes until its LONGEST member stops, so one runaway sample (e.g. a loop that only ends at
    # the 220-token cap) makes every neighbour pay ~220 steps. First pass: cap at ``first_pass_tokens``; any sample
    # that has not emitted an end token by then is regenerated with the full original cap in its own pass. Samples
    # that finished are unchanged (greedy: a smaller cap does not alter earlier tokens). 0 disables.
    first_pass_tokens = 96

    def generate(self, image, model_context, *, image_limit):
        return self.generate_batch([image], [model_context], image_limit=image_limit)[0]

    def _end_tokens(self, tokenizer):
        ids = {tokenizer.eos_token_id}
        configured = getattr(getattr(self.model, "generation_config", None), "eos_token_id", None)
        ids.update(configured if isinstance(configured, (list, tuple, set)) else [configured])
        return {i for i in ids if isinstance(i, int)}

    def generate_batch(self, images, contexts, *, image_limit, _full=False):
        from PIL import Image

        conversations = []
        for image, model_context in zip(images, contexts):
            visual = image.copy()
            visual.thumbnail((image_limit, image_limit), Image.Resampling.LANCZOS)
            conversations.append([
                {"role": "system", "content": [{"type": "text", "text": self.system_prompt}]},
                {"role": "user", "content": [{"type": "image", "image": visual}, {"type": "text", "text": model_context}]},
            ])
        tokenizer = self.processor.tokenizer
        previous = tokenizer.padding_side
        tokenizer.padding_side = "left"  # Decoder-only generation must pad on the left.
        try:
            with self.torch.cuda.device(self.device), self.torch.inference_mode():
                inputs = self.processor.apply_chat_template(
                    conversations, tokenize=True, add_generation_prompt=True, return_dict=True,
                    return_tensors="pt", padding=True, enable_thinking=False,
                ).to(self.device)
                prefix = self.forced_start()
                inputs = start_answer(self.torch, inputs, tokenizer, prefix)
                two_pass = (not _full and len(images) > 1 and 0 < self.first_pass_tokens < self.max_new_tokens)
                generated = self.model.generate(
                    **inputs, max_new_tokens=self.first_pass_tokens if two_pass else self.max_new_tokens,
                    do_sample=False, pad_token_id=tokenizer.eos_token_id,
                )
                prompt_length = inputs["input_ids"].shape[-1]
                _record_tokens(inputs, generated, prompt_length, tokenizer.eos_token_id)
                texts = [prefix + text for text in self.processor.batch_decode(
                    generated[:, prompt_length:], skip_special_tokens=True, clean_up_tokenization_spaces=False,
                )]
                stragglers = []
                if two_pass:
                    ends = self._end_tokens(tokenizer)
                    stragglers = [i for i, row in enumerate(generated[:, prompt_length:].tolist())
                                  if not ends.intersection(row)]
        finally:
            tokenizer.padding_side = previous
        if stragglers:
            with _STATS_LOCK:
                TOKEN_STATS["straggler_samples"] += len(stragglers)
            redone = self.generate_batch([images[i] for i in stragglers], [contexts[i] for i in stragglers],
                                         image_limit=image_limit, _full=True)
            for i, text in zip(stragglers, redone):
                texts[i] = text
        return texts


def upgrade_worker(worker, *, max_new_tokens=220, first_pass_tokens=96):
    """Return a batch-capable adapter sharing the loaded model; leave any other worker untouched."""
    if hasattr(worker, "generate_batch") or not isinstance(worker, QwenV2Adapter):
        return worker
    upgraded = BatchedQwenV2Adapter(worker.processor, worker.model, worker.torch, int(worker.device.split(":")[1]))
    upgraded.system_prompt = worker.system_prompt
    upgraded.response_prefix = worker.response_prefix
    upgraded.profile = worker.profile
    upgraded.max_new_tokens = max_new_tokens
    upgraded.first_pass_tokens = first_pass_tokens
    return upgraded


class _Request:
    __slots__ = ("image", "context", "limit", "done", "value", "error", "queued")

    def __init__(self, image, context, limit):
        self.image, self.context, self.limit = image, context, limit
        self.done = Event()
        self.value = self.error = None
        self.queued = time.perf_counter()

    def finish(self, value=None, error=None):
        self.value, self.error = value, error
        self.done.set()


class BatchingQwen:
    def __init__(self, worker, *, max_batch=8, max_wait=0.04, grow_after=8, name="qwen-batcher",
                 arriving=None, max_wait_arriving=1.5):
        if type(max_batch) is not int or max_batch < 1:
            raise ValueError("max_batch must be a positive integer")
        self.worker = worker
        self.oom_error = worker.oom_error
        if not hasattr(worker, "generate_batch"):
            max_batch = 1  # A single-sample worker cannot batch; keep per-request error attribution exact.
        self.max_batch, self.max_wait, self.grow_after = max_batch, max_wait, grow_after
        self.current = max_batch
        # ``arriving()`` = rows known to be in flight that have not reached the queue yet (still computing
        # OCR/face/CLIP). While some exist, a partial batch waits longer instead of paying a whole decode pass.
        self._arriving, self.max_wait_arriving = arriving, max_wait_arriving
        self._running = 0
        self._streak = 0
        self._queue = deque()
        self._cv = Condition()
        self._closed = False
        self._failure = None  # Setup error of a staged worker: every later request fails with it too.
        self.stats = {"batches": 0, "items": 0, "oom_splits": 0, "isolated_failures": 0, "max_size": 0,
                      "sizes": {}, "queue_wait_seconds": 0.0, "gpu_seconds": 0.0, "surplus_takes": 0,
                      "timeline": [], "ready_seconds": None}
        self._created = time.perf_counter()
        self._thread = Thread(target=self._loop, name=name, daemon=True)
        self._thread.start()

    # Interface used by ClassifierV2 / FastClassifierV2.
    @property
    def system_prompt(self):
        return self.worker.system_prompt

    @property
    def pending(self):
        with self._cv:
            return len(self._queue)

    def empty_cache(self):
        self.worker.empty_cache()

    def generate(self, image, model_context, *, image_limit):
        request = _Request(image, model_context, image_limit)
        with self._cv:
            if self._closed:
                raise self._failure or RuntimeError("Qwen batcher is closed")
            self._queue.append(request)
            self._cv.notify()
        request.done.wait()
        if request.error is not None:
            raise request.error
        return request.value

    def close(self):
        with self._cv:
            self._closed = True
            self._cv.notify_all()
        self._thread.join(timeout=30)

    def _take(self):
        """Block for the first request, then wait briefly to fill a batch of one image limit."""
        with self._cv:
            while not self._queue:
                if self._closed:
                    return None
                self._cv.wait()
            start = time.monotonic()
            while len(self._queue) < self.current and not self._closed:
                coming = self._arriving() - len(self._queue) - self._running if self._arriving else 0
                limit = self.max_wait_arriving if coming > 0 else self.max_wait
                remaining = start + limit - time.monotonic()
                if remaining <= 0:
                    break
                self._cv.wait(min(remaining, 0.05))  # Re-check arrivals often; a finished row wakes us anyway.
            limit = self._queue[0].limit
            if sum(request.limit == limit for request in self._queue) > self.current:
                # Telemetry: a length-aware choice is only possible with a surplus (measured: almost never).
                self.stats["surplus_takes"] += 1
            batch, rest = [], deque()
            while self._queue:
                request = self._queue.popleft()
                (batch if request.limit == limit and len(batch) < self.current else rest).append(request)
            self._queue = rest
            return batch

    def _loop(self):
        error = RuntimeError("Qwen batcher stopped")
        try:
            # A staged worker (PC_FAST_EARLY_FEATURES) is still loading/verifying: let requests queue up meanwhile
            # so the first batch is full, and fail every request with the setup error if it never becomes usable.
            ready = getattr(self.worker, "wait_ready", None)
            if ready is not None:
                try:
                    ready()
                except Exception as exc:
                    error = self._failure = exc
                    return
            self.stats["ready_seconds"] = round(time.perf_counter() - self._created, 3)
            while (batch := self._take()) is not None:
                try:
                    self._run(batch)
                except BaseException:
                    # Requests already taken off the queue must not wait forever on a dead collector.
                    for request in batch:
                        if not request.done.is_set():
                            request.finish(error=RuntimeError("Qwen batcher stopped"))
                    raise
        finally:
            with self._cv:
                self._closed = True
                leftover, self._queue = list(self._queue), deque()
            for request in leftover:
                request.finish(error=error)

    def _run(self, batch):
        limit = batch[0].limit
        now = time.perf_counter()
        self._running = len(batch)
        self.stats["queue_wait_seconds"] += sum(now - request.queued for request in batch)
        record = len(self.stats["timeline"]) < TIMELINE_BATCHES
        before = _compiled_files() if record else None
        try:
            self._execute(batch, limit)
        finally:
            self._running = 0
            if record:  # Telemetry only; never affects scheduling or results.
                after = _compiled_files()
                known = before is not None and after is not None
                self.stats["timeline"].append({
                    "start": round(now - self._created, 2), "size": len(batch),
                    "seconds": round(time.perf_counter() - now, 2),
                    "new_kernel_files": after[0] - before[0] if known else None,
                    "new_native_files": after[1] - before[1] if known else None})

    def _execute(self, batch, limit):
        tick = time.perf_counter()
        try:
            if hasattr(self.worker, "generate_batch"):
                outputs = self.worker.generate_batch([r.image for r in batch], [r.context for r in batch],
                                                     image_limit=limit)
            else:
                outputs = [self.worker.generate(r.image, r.context, image_limit=limit) for r in batch]
            if len(outputs) != len(batch):
                raise RuntimeError("Batch output count mismatch")
        except self.oom_error as exc:
            self.stats["gpu_seconds"] += time.perf_counter() - tick
            if len(batch) > 1:
                # Free memory, shrink the adaptive size, and rerun halves; no request is dropped.
                self.worker.empty_cache()
                self.current = max(1, len(batch) // 2)
                self._streak = 0
                self.stats["oom_splits"] += 1
                middle = len(batch) // 2
                self._execute(batch[:middle], limit)
                self._execute(batch[middle:], limit)
            else:
                batch[0].finish(error=exc)  # The caller owns the 512 px OOM retry.
            return
        except Exception as exc:
            self.stats["gpu_seconds"] += time.perf_counter() - tick
            if len(batch) > 1:
                # One bad sample must not fail its neighbours: isolate by running them individually.
                self.stats["isolated_failures"] += 1
                for request in batch:
                    self._execute([request], limit)
            else:
                batch[0].finish(error=exc)
            return
        self.stats["gpu_seconds"] += time.perf_counter() - tick
        size = len(batch)
        self.stats["batches"] += 1
        self.stats["items"] += size
        self.stats["max_size"] = max(self.stats["max_size"], size)
        self.stats["sizes"][size] = self.stats["sizes"].get(size, 0) + 1
        for request, output in zip(batch, outputs):
            request.finish(value=output)
        self._streak += 1
        if self.current < self.max_batch and self._streak >= self.grow_after:
            self.current += 1
            self._streak = 0
