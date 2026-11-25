"""Qwen3.5-4B adapter with the legacy parser and generation settings."""

import json
import re

from .config import MODEL_ID
from .prompt import build_messages


def json_from_qwen(txt):
    text = re.sub(r"<think>.*?</think>", "", txt, flags=re.S).strip()
    match = re.search(r"\{.*?\}", text, re.S)
    if not match:
        return None
    try:
        obj = json.loads(match.group())
        if obj.get("label") not in ("personalized", "fixed", "uncertain"):
            return None
        obj["confidence"] = max(0.0, min(1.0, float(obj.get("confidence", 0.0))))
        return obj
    except Exception:
        return None


class QwenAdapter:
    def __init__(self, processor, model, torch, device_index=0):
        self.processor = processor
        self.model = model
        self.torch = torch
        self.device = f"cuda:{device_index}"

    @classmethod
    def load(cls, *, image_side=768, device_index=0):
        import torch
        from transformers import AutoModelForImageTextToText, AutoProcessor, BitsAndBytesConfig

        if not torch.cuda.is_available():
            raise RuntimeError("CHƯA CÓ GPU. Kaggle → Settings → Accelerator → GPU rồi chạy lại.")
        processor = AutoProcessor.from_pretrained(MODEL_ID, min_pixels=224 * 224, max_pixels=image_side**2)
        quantization = BitsAndBytesConfig(
            load_in_4bit=True,
            bnb_4bit_quant_type="nf4",
            bnb_4bit_use_double_quant=True,
            bnb_4bit_compute_dtype=torch.float16,
        )
        model = AutoModelForImageTextToText.from_pretrained(
            MODEL_ID, quantization_config=quantization, device_map={"": device_index},
            dtype=torch.float16, attn_implementation="sdpa", low_cpu_mem_usage=True,
        )
        model.eval()
        return cls(processor, model, torch, device_index)

    @property
    def oom_error(self):
        return self.torch.cuda.OutOfMemoryError

    def empty_cache(self):
        self.torch.cuda.empty_cache()

    def infer(self, img, row, ocr_text, face_count, clip_top, clip_delta, is_thumbnail, *, image_limit=768):
        from PIL import Image

        visual = img.copy()
        visual.thumbnail((image_limit, image_limit), Image.Resampling.LANCZOS)
        messages = build_messages(visual, row, ocr_text, face_count, clip_top, clip_delta, is_thumbnail)
        inputs = self.processor.apply_chat_template(
            messages, tokenize=True, add_generation_prompt=True, return_dict=True,
            return_tensors="pt", enable_thinking=False,
        ).to(self.device)
        prompt_len = inputs["input_ids"].shape[-1]
        with self.torch.inference_mode():
            generated = self.model.generate(
                **inputs, max_new_tokens=220, do_sample=False, pad_token_id=self.processor.tokenizer.eos_token_id,
            )
        text = self.processor.batch_decode(
            generated[:, prompt_len:], skip_special_tokens=True, clean_up_tokenization_spaces=False,
        )[0]
        del inputs, generated
        return json_from_qwen(text), text[:1700]
