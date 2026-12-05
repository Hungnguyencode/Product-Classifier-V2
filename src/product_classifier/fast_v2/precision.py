"""Qwen weight precision for the opt-in fast engine.

``nf4`` is the production loader (``runtime_v2._load_qwen``): 4-bit NF4 weights, fp16 compute.
``fp16`` / ``bf16`` load the same pinned, hash-verified snapshot without quantization. They change numerics
(and therefore possibly labels), so selecting them changes the engine signature; they are never a silent default.
"""

from ..config import MODEL_ID
from ..runtime_v2 import QWEN_REV, QwenV2Adapter, _load_qwen

PRECISIONS = ("nf4", "fp16", "bf16")


def load_qwen(torch, device, precision="nf4", adapter=QwenV2Adapter):
    if precision not in PRECISIONS:
        raise ValueError("Unknown Qwen precision")
    if precision == "nf4":
        return _load_qwen(torch, device, adapter)
    from transformers import AutoModelForImageTextToText, AutoProcessor

    if precision == "bf16" and torch.cuda.get_device_capability(device)[0] < 8:
        raise RuntimeError("bf16 needs an Ampere-or-newer GPU")
    dtype = torch.float16 if precision == "fp16" else torch.bfloat16
    with torch.cuda.device(device):
        processor = AutoProcessor.from_pretrained(
            MODEL_ID, revision=QWEN_REV, local_files_only=True, min_pixels=224 * 224, max_pixels=768**2,
        )
        model = AutoModelForImageTextToText.from_pretrained(
            MODEL_ID, revision=QWEN_REV, local_files_only=True, device_map={"": device}, dtype=dtype,
            attn_implementation="sdpa", low_cpu_mem_usage=True,
        ).eval()
    return adapter(processor, model, torch, device)


def linear_attention_backend():
    """Which gated-delta-rule implementation transformers bound: ``fla`` (Triton kernels) or ``torch`` fallback."""
    try:
        import inspect

        from transformers.models.qwen3_5 import modeling_qwen3_5 as module

        names = {}
        for name in ("torch_chunk_gated_delta_rule", "torch_recurrent_gated_delta_rule", "causal_conv1d_fn"):
            bound = inspect.getclosurevars(getattr(module, name)).nonlocals.get("implementation")
            names[name] = getattr(bound, "__module__", "unknown")
        return names
    except Exception as exc:  # Diagnostics only.
        return {"error": type(exc).__name__}
