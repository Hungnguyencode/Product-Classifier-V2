"""Ephemeral diagnosis of invalid Qwen output (NOT the production app, never deployed).

``capture`` (CPU only) rebuilds the exact Qwen inputs of selected frozen rows with the production media loader,
helpers and classifier. ``generate`` (L4) runs those same inputs, in the same batches, through the unchanged batched
adapter under several precisions/kernels and returns raw outputs, token counts and stop reasons. Policy, parser,
model revision and generation settings are the packaged ones.
"""

import io
import json
import os
import shutil
import tempfile
import time
from pathlib import Path

import modal

from product_classifier import modal_app_entry as entry

CACHE = Path("/c05-models")
CPU_STARTUP_S, CPU_TIMEOUT_S = 60, 200
GPU_STARTUP_S, GPU_TIMEOUT_S = 75, 320
CPU_LIMITS = {"cpu": (2.0, 4.0), "memory": (4096, 12288)}  # (request, hard limit): the limit bounds the price.
GPU_LIMITS = {"cpu": (2.0, 3.0), "memory": (8192, 24576)}
BATCH, NEW_TOKENS = 12, 220  # As released. NEW_TOKENS is read back from the adapter and reported.
image = entry.image.env({"HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1"})
app = modal.App(f"{entry.NAME}-diag")
_COMMON = dict(image=image, retries=0, max_containers=1, min_containers=0, scaledown_window=2,
               single_use_containers=True, volumes={CACHE.as_posix(): entry.cache})


class _Recorder:
    """Stands in for Qwen while the classifier builds its calls; always answers FIX so every artwork is visited."""

    oom_error = MemoryError

    def __init__(self):
        self.calls, self.position = [], None

    def generate(self, image, model_context, *, image_limit):
        from PIL import Image

        visual = image.copy()
        visual.thumbnail((image_limit, image_limit), Image.Resampling.LANCZOS)  # What the adapter would do next.
        stream = io.BytesIO()
        visual.save(stream, "PNG")  # Lossless.
        self.calls.append({"position": self.position, "context": model_context, "png": stream.getvalue()})
        return json.dumps({"classification": "FIX", "confidence": 0.9, "needs_review": False,
                           "evidence": ["commercial_art"]})


@app.function(timeout=CPU_TIMEOUT_S, startup_timeout=CPU_STARTUP_S, **CPU_LIMITS, **_COMMON)
def capture(queue, manifest: list, rows: list) -> dict:
    """``manifest``: [{url, mime, partition, chunks}] in queue order. ``rows``: [[position, row]]."""
    import torch
    from concurrent.futures import ThreadPoolExecutor
    from huggingface_hub import hf_hub_download
    from product_classifier.classifier_v2 import ClassifierV2
    from product_classifier.config import V1Config
    from product_classifier.media import MediaLoader
    from product_classifier.production_worker import YUNET_REV
    from product_classifier.runtime_v2 import OCR_FILES, YUNET_FILE, RuntimeConfig, load_helpers

    began = time.monotonic()
    assets = {}
    for item in manifest:
        parts = []
        for _ in range(item["chunks"]):
            parts.append(queue.get(partition=item["partition"], timeout=30))
        assets[item["url"]] = (b"".join(parts), item["mime"])
    models = Path(tempfile.mkdtemp(prefix="pc-diag-"))
    for name, _ in OCR_FILES.values():
        shutil.copy(CACHE / "helpers" / name, models / name)
    shutil.copy(hf_hub_download("opencv/opencv_zoo", f"models/face_detection_yunet/{YUNET_FILE}", revision=YUNET_REV),
                models / YUNET_FILE)
    classifier = ClassifierV2(load_helpers(RuntimeConfig(str(models), (0,)), torch))
    media = MediaLoader(V1Config())

    def fetch(url):
        if url not in assets:
            raise FileNotFoundError("Frozen media missing")
        return assets[url]

    media.fetch_bytes = fetch
    recorder = _Recorder()
    with ThreadPoolExecutor(2) as pool:  # Two decoders: large RGBA print files need ~2.6 GB each.
        for (position, row), loaded in zip(rows, pool.map(lambda pair: media.load_row(pair[0], pair[1]), rows)):
            recorder.position = position
            classifier.classify(position, row, loaded, recorder)
    return {"inputs": recorder.calls, "seconds": time.monotonic() - began}


def _set_kernels(backend, saved={}):
    """Swap transformers' bound gated-delta-rule between the fla kernels and its own torch code. True on success."""
    from transformers.models.qwen3_5 import modeling_qwen3_5 as module

    try:
        for name in ("torch_chunk_gated_delta_rule", "torch_recurrent_gated_delta_rule"):
            function = getattr(module, name)
            cell = function.__closure__[function.__code__.co_freevars.index("implementation")]
            saved.setdefault(name, cell.cell_contents)
            cell.cell_contents = function.__wrapped__ if backend == "torch" else saved[name]
        return True
    except (AttributeError, ValueError, TypeError, IndexError):
        return False


@app.function(gpu="L4", timeout=GPU_TIMEOUT_S, startup_timeout=GPU_STARTUP_S, **GPU_LIMITS, **_COMMON)
def generate(inputs: list, results) -> dict:
    """``inputs``: [{position, group, context, png}]. Each finished batch is put on ``results`` at once."""
    import hashlib
    import resource
    from importlib.metadata import version

    import torch
    from PIL import Image

    from product_classifier.fast_v2 import batching
    from product_classifier.fast_v2.precision import linear_attention_backend, load_qwen
    from product_classifier.policy_v2 import parse_assessment
    from product_classifier.runtime_v2 import QWEN_REV, QwenV2Adapter

    began = time.monotonic()
    images = [Image.open(io.BytesIO(item["png"])).convert("RGB") for item in inputs]
    seen, original = [], batching._record_tokens

    def record(tensors, generated, prompt_length, pad_id):
        original(tensors, generated, prompt_length, pad_id)
        seen.append((generated[:, prompt_length:].tolist(), tensors["attention_mask"].sum(dim=1).tolist()))

    batching._record_tokens = record
    adapters, weights = {}, {}

    def load(precision):
        before = torch.cuda.memory_allocated(0)
        adapters[precision] = batching.upgrade_worker(load_qwen(torch, 0, precision, QwenV2Adapter),
                                                      max_new_tokens=NEW_TOKENS, first_pass_tokens=0)
        weights[precision] = torch.cuda.memory_allocated(0) - before

    summary = {"arms": {}, "estimate_s": 35.0}

    def run(arm, precision, kernels, order):
        info = summary["arms"][arm] = {"precision": precision, "kernels_requested": kernels, "done": 0,
                                       "planned": len(order), "invalid": 0}
        if not _set_kernels(kernels) and kernels == "torch":
            info["skipped"] = "cannot switch kernels"
            return
        info["linear_attention"] = linear_attention_backend()
        adapter = adapters[precision]
        ends = adapter._end_tokens(adapter.processor.tokenizer)
        info.update(end_token_ids=sorted(ends), max_new_tokens=adapter.max_new_tokens,
                    prompt_sha256=hashlib.sha256(adapter.system_prompt.encode()).hexdigest(),
                    padding_side_default=adapter.processor.tokenizer.padding_side)
        torch.cuda.reset_peak_memory_stats(0)
        for start in range(0, len(order), BATCH):
            if time.monotonic() - began + summary["estimate_s"] > GPU_TIMEOUT_S - 15:
                info["stopped"] = "time budget"
                break
            chosen = order[start:start + BATCH]
            seen.clear()
            tick = time.perf_counter()
            try:
                texts = adapter.generate_batch([images[i] for i in chosen], [inputs[i]["context"] for i in chosen],
                                               image_limit=768)
            except torch.cuda.OutOfMemoryError:
                info["stopped"] = "out of GPU memory"
                break
            seconds = time.perf_counter() - tick
            summary["estimate_s"] = max(seconds, 20.0)
            samples = []
            for i, text, tokens, prompt_tokens in zip(chosen, texts, *seen[-1]):
                end = next((n for n, token in enumerate(tokens) if token in ends), None)
                samples.append({"input": i, "raw": text, "prompt_tokens": int(prompt_tokens),
                                "output_tokens": len(tokens) if end is None else end + 1,
                                "stop": "max_new_tokens" if end is None else "end_token",
                                "valid": parse_assessment(text) is not None})
            info["invalid"] += sum(not sample["valid"] for sample in samples)
            results.put(json.dumps({"arm": arm, "seconds": seconds, "samples": samples}))
            info["done"] += len(chosen)
        info.update(vram_peak_bytes=torch.cuda.max_memory_allocated(0),
                    vram_other_weights_bytes=sum(v for k, v in weights.items() if k != precision),
                    seconds_since_start=time.monotonic() - began,
                    ram_peak_mib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024)

    everything = list(range(len(inputs)))
    few = [i for i in everything if inputs[i]["group"] == "failed"][:BATCH]
    load("bf16")
    run("bf16_fla", "bf16", "fla", everything)
    load("nf4")
    run("nf4_fla", "nf4", "fla", everything)

    # Next, one batch of failed inputs each. If NF4 cured it, ask whether the fla kernels matter to bf16; if not, try
    # the experiment's own setup (NF4 on the torch kernels) first. Either arm may be cut by the time budget.
    cured = summary["arms"]["nf4_fla"]["invalid"] * 2 < summary["arms"]["bf16_fla"]["invalid"]
    last = [("bf16_torch", "bf16", "torch"), ("nf4_torch", "nf4", "torch")]
    for arm, precision, kernels in last if cured else last[::-1]:
        run(arm, precision, kernels, few)
    _set_kernels("fla")
    summary.update(gpu=torch.cuda.get_device_name(0), seconds=time.monotonic() - began,
                   weights_bytes=weights, model_revision=QWEN_REV,
                   packages={name: version(name) for name in ("torch", "transformers", "bitsandbytes", "Pillow")})
    return summary
