"""Opt-in kernel prewarm for the fast engine (``PC_FAST_PREWARM=1``; RC.28 research, not a release default).

Why: every new container rebuilds the native Triton launchers (``*.so``) of the fla kernels with the C compiler in
its first batch (section 20.3: 7 files, ~8-13 s), because the persistent Triton cache deliberately never stores
host code. The first batch also pays the first-call costs of those kernels.

What: while the pinned Qwen weights load (and are hashed), a throw-away copy of the pinned decoder architecture,
shrunk to one linear-attention and one full-attention layer with a tiny vocabulary and MLP and randomly
initialized, generates a few tokens from random token ids. The gated delta rule sees the same head counts, head
sizes, dtypes, padding and prefill/decode calls as a real batch, so Triton builds the same launchers then.

Safety:
* No customer data (random token ids), no model weights (random init; only the pinned ``config.json`` is read for
  the dimensions), no output kept. The real model, its hash checks and their gating are unchanged.
* It starts only after the Triton cache restore finished, so it never JIT-compiles kernels the cache would provide
  before the restore wrote them, and the job joins it (bounded) before Qwen is usable, so it never runs alongside
  a real batch in the normal case.
* Every failure is reported as a status (exception type name only) and never fails or changes the job.
"""

import copy
import os
import time
from concurrent.futures import ThreadPoolExecutor

JOIN_SECONDS = 60.0
VOCAB, MLP, BATCH, LENGTH, PADDING, NEW_TOKENS = 512, 256, 2, 96, 7, 3


def enabled(env=os.environ):
    raw = env.get("PC_FAST_PREWARM", "0").strip() or "0"
    if raw not in ("0", "1"):
        raise ValueError("PC_FAST_PREWARM must be 0 or 1")
    return raw == "1"


def tiny_text_config(config):
    """The pinned decoder configuration with one layer of each kind; head counts, head sizes, hidden size,
    convolution and normalization settings unchanged (the kernels see exactly these)."""
    text = copy.deepcopy(getattr(config, "text_config", config))
    kinds = list(text.layer_types)
    keep = [kind for kind in ("linear_attention", "full_attention") if kind in kinds]
    if "linear_attention" not in keep:
        raise ValueError("The model has no linear-attention layer")
    text.num_hidden_layers = len(keep)
    text.layer_types = keep
    text.vocab_size = VOCAB
    text.intermediate_size = MLP
    for name in ("pad_token_id", "bos_token_id", "eos_token_id"):
        if hasattr(text, name):
            setattr(text, name, None)
    return text


def run(torch, device, dtype, config, *, generator_device=None):
    """Build the tiny decoder on ``device`` and generate ``NEW_TOKENS`` tokens for a left-padded batch."""
    from transformers import AutoModelForCausalLM

    text = tiny_text_config(config)
    with torch.device(device):
        model = AutoModelForCausalLM.from_config(text, dtype=dtype, attn_implementation="sdpa").eval()
    try:
        generator = torch.Generator(device=generator_device or device).manual_seed(0)
        ids = torch.randint(1, VOCAB, (BATCH, LENGTH), generator=generator, device=generator_device or device)
        ids = ids.to(device)
        mask = torch.ones_like(ids)
        mask[1, :PADDING] = 0  # Left padding, as in a real batch of prompts of different lengths.
        with torch.inference_mode():
            out = model.generate(input_ids=ids, attention_mask=mask, max_new_tokens=NEW_TOKENS,
                                 min_new_tokens=NEW_TOKENS, do_sample=False, pad_token_id=0, eos_token_id=None)
        if tuple(out.shape) != (BATCH, LENGTH + NEW_TOKENS):
            raise RuntimeError("Unexpected prewarm output shape")
        if str(device).startswith("cuda"):
            torch.cuda.synchronize(device)
    finally:
        del model
        if str(device).startswith("cuda"):
            torch.cuda.empty_cache()


class Prewarm:
    """Started with ``start``; ``join`` (a ``before_ready`` hook) waits at most ``JOIN_SECONDS`` and never raises."""

    def __init__(self, future, report):
        self._future = future
        self.report = report

    def join(self, timeout=JOIN_SECONDS):
        try:
            self._future.result(timeout)
        except Exception as exc:  # A timeout: the job goes on; the prewarm thread finishes on its own.
            if self.report.get("status") == "running":
                self.report["status"] = "join_" + type(exc).__name__[:48]
        self.report["joined_at"] = round(time.perf_counter() - self.report["_origin"], 2)
        print("PC_FAST_PREWARM", _public(self.report), flush=True)


def _public(report):
    import json

    return json.dumps({k: v for k, v in report.items() if not k.startswith("_")}, sort_keys=True)


IMPORT_WAIT_SECONDS = 180.0


def start(restoring, runtime_config, precision, *, origin, counter, imported, load_config=None, run_prewarm=run):
    """Prewarm in its own thread: waits for ``imported`` (the setup's own torch/transformers imports, so two threads
    never race on transformers' lazy imports) and ``restoring`` (the Triton restore), then ``run``.

    ``counter()`` returns ``(files, native)`` in the private Triton cache or None; ``load_config()`` returns the
    pinned model configuration (``config.json`` only)."""
    report = {"_origin": origin, "status": "running"}

    def task():
        try:
            if not imported.wait(IMPORT_WAIT_SECONDS):
                report["status"] = "skipped_imports"
                return
            import torch

            from transformers import AutoModelForCausalLM  # noqa: F401

            from ..runtime_v2 import select_devices

            report["imported_at"] = round(time.perf_counter() - origin, 2)
            devices = select_devices(runtime_config, torch.cuda.device_count() if torch.cuda.is_available() else 0)
            if len(devices) != 1:
                report["status"] = "skipped_devices"
                return
            if restoring is not None:
                restoring.result()
            report["restored_at"] = round(time.perf_counter() - origin, 2)
            dtype = torch.bfloat16 if precision == "bf16" else torch.float16
            before = counter()
            tick = time.perf_counter()
            run_prewarm(torch, f"cuda:{devices[0]}", dtype, (load_config or pinned_config)())
            after = counter()
            report["seconds"] = round(time.perf_counter() - tick, 2)
            report["finished_at"] = round(time.perf_counter() - origin, 2)
            if before is not None and after is not None:
                report["new_kernel_files"], report["new_native_files"] = after[0] - before[0], after[1] - before[1]
            report["status"] = "ok"
        except Exception as exc:  # Never into the job.
            report["status"] = "error_" + type(exc).__name__[:48]

    pool = ThreadPoolExecutor(1, thread_name_prefix="prewarm")
    future = pool.submit(task)
    pool.shutdown(wait=False)
    return Prewarm(future, report)


def pinned_config():
    """The pinned model's ``config.json`` (dimensions only), from the local weights cache."""
    from transformers import AutoConfig

    from ..config import MODEL_ID
    from ..runtime_v2 import QWEN_REV

    return AutoConfig.from_pretrained(MODEL_ID, revision=QWEN_REV, local_files_only=True)
