"""Pinned model loading and device assignment for V2 and the V1 benchmark."""

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

from .captions import CLIP_CAPTIONS
from .config import CLIP_ID, MODEL_ID
from .evidence import CLIPAdapter, RapidOCRAdapter, YuNetAdapter
from .policy_v2 import SYSTEM_PROMPT
from .profile_v2 import trace_span
from .qwen import QwenAdapter

QWEN_REV = "851bf6e806efd8d0a36b00ddf55e13ccb7b8cd0a"
CLIP_REV = "3d74acf9a28c67741b2f4f2ea7635f0aaf6f0268"
YUNET_FILE = "face_detection_yunet_2023mar.onnx"
YUNET_SHA = "8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4"
OCR_FILES = {
    "Det": ("ch_PP-OCRv4_det_infer.onnx", "d2a7720d45a54257208b1e13e36a8479894cb74155a5efe29462512d42f49da9"),
    "Cls": ("ch_ppocr_mobile_v2.0_cls_infer.onnx", "e47acedf663230f8863ff1ab0e64dd2d82b838fceb5957146dab185a89d6215c"),
    "Rec": ("ch_PP-OCRv4_rec_infer.onnx", "48fc40f24f6d2a207a2b1091d3437eb3cc3eb6b676dc3ef9c37384005483683b"),
}
MODEL_REVISIONS = {"qwen": QWEN_REV, "clip": CLIP_REV, "yunet": YUNET_SHA,
                   "rapidocr": {stage: sha for stage, (_, sha) in OCR_FILES.items()}}


@dataclass(frozen=True)
class RuntimeConfig:
    model_dir: str = "runtime/models"
    qwen_devices: tuple[int, ...] = (0,)
    rapidocr_device: str = "cpu"
    yunet_device: str = "cpu"
    clip_device: str = "cpu"
    allow_single_fallback: bool = True

    def __post_init__(self):
        if (not isinstance(self.qwen_devices, tuple) or not 1 <= len(self.qwen_devices) <= 2
                or any(type(device) is not int or device < 0 for device in self.qwen_devices)
                or len(set(self.qwen_devices)) != len(self.qwen_devices)):
            raise ValueError("Select one or two distinct CUDA device indices")
        for device in (self.rapidocr_device, self.yunet_device, self.clip_device):
            if not isinstance(device, str) or not re.fullmatch(r"cpu|cuda:(0|[1-9][0-9]*)", device):
                raise ValueError("Helper devices must be cpu or cuda:N")


@dataclass(frozen=True)
class Runtime:
    workers: tuple
    helpers: tuple
    devices: tuple[int, ...]
    fallback: str | None = None


def select_devices(config, visible_count):
    available = tuple(device for device in config.qwen_devices if device < visible_count)
    if not available or (available != config.qwen_devices and not config.allow_single_fallback):
        raise RuntimeError("Requested CUDA devices are unavailable")
    return available


def checked_file(path, expected):
    with Path(path).open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest() if hasattr(hashlib, "file_digest") else (
            hashlib.sha256(stream.read()).hexdigest()
        )
    if digest != expected:
        raise ValueError("Model artifact checksum mismatch")
    return str(path)


# Start of every answer to the packaged policy. Unquantized (bf16) Qwen narrates before its JSON under this policy, which
# the parser rejects and which can run into the token limit. The prefix ends before the label's value, so PER or FIX and
# everything after it are still the model's own output.
RESPONSE_PREFIX = '{"classification":"'


def start_answer(torch, inputs, tokenizer, prefix):
    """Append ``prefix`` to every prompt of a left-padded batch, as if the model had just generated it."""
    if not prefix:
        return inputs
    ids = tokenizer(prefix, add_special_tokens=False)["input_ids"]
    shape = inputs["input_ids"].shape
    for key, value in list(inputs.items()):  # input_ids, attention_mask and any per-token companion (token types).
        if getattr(value, "shape", None) == shape:
            filler = ids if key == "input_ids" else [1 if key == "attention_mask" else 0] * len(ids)
            tail = torch.tensor([filler] * shape[0], dtype=value.dtype, device=value.device)
            inputs[key] = torch.cat([value, tail], dim=1)
    return inputs


class QwenV2Adapter(QwenAdapter):
    profile = None
    system_prompt = SYSTEM_PROMPT
    response_prefix = RESPONSE_PREFIX

    def forced_start(self):
        """The prefix belongs to the packaged policy; any other prompt (experiments) generates freely."""
        return self.response_prefix if self.system_prompt == SYSTEM_PROMPT else ""

    def empty_cache(self):
        with self.torch.cuda.device(self.device):
            self.torch.cuda.empty_cache()

    def generate(self, image, model_context, *, image_limit):
        from PIL import Image

        with trace_span(self.profile, "qwen_resize", device=self.device):
            visual = image.copy()
            visual.thumbnail((image_limit, image_limit), Image.Resampling.LANCZOS)
            messages = [
                {"role": "system", "content": [{"type": "text", "text": self.system_prompt}]},
                {"role": "user", "content": [{"type": "image", "image": visual},
                                             {"type": "text", "text": model_context}]},
            ]
        with self.torch.cuda.device(self.device), self.torch.inference_mode():
            with trace_span(self.profile, "qwen_template", device=self.device):
                inputs = self.processor.apply_chat_template(
                    messages, tokenize=True, add_generation_prompt=True, return_dict=True,
                    return_tensors="pt", enable_thinking=False,
                )
            with trace_span(self.profile, "qwen_transfer", device=self.device):
                inputs = inputs.to(self.device)
            prefix = self.forced_start()
            inputs = start_answer(self.torch, inputs, self.processor.tokenizer, prefix)
            with trace_span(self.profile, "qwen_model", device=self.device):
                generated = self.model.generate(
                    **inputs, max_new_tokens=220, do_sample=False, pad_token_id=self.processor.tokenizer.eos_token_id,
                )
            with trace_span(self.profile, "qwen_decode", device=self.device):
                return prefix + self.processor.batch_decode(
                    generated[:, inputs["input_ids"].shape[-1]:],
                    skip_special_tokens=True, clean_up_tokenization_spaces=False,
                )[0]


class _DeviceClip(CLIPAdapter):
    def __init__(self, processor, model, text_features, torch, device):
        def image_processor(**kwargs):
            return processor(**kwargs).to(device)

        super().__init__(image_processor, model, text_features, torch)


class _DeviceYuNet(YuNetAdapter):
    def __init__(self, model, cv2, asarray, device):
        super().__init__(model, cv2, asarray)
        self.device = device

    def count(self, image):
        self.cv2.cuda.setDevice(self.device)
        return super().count(image)


def load_helpers(config, torch):
    import cv2
    import numpy as np
    from rapidocr import RapidOCR
    from transformers import CLIPModel, CLIPProcessor

    root = Path(config.model_dir)
    ocr_params = {
        f"{stage}.model_path": checked_file(root / name, sha) for stage, (name, sha) in OCR_FILES.items()
    }
    if config.rapidocr_device != "cpu":
        import onnxruntime

        if "CUDAExecutionProvider" not in onnxruntime.get_available_providers():
            raise RuntimeError("RapidOCR CUDA requires an existing compatible ONNX Runtime provider")
        onnxruntime.preload_dlls()
        ocr_params.update({
            "EngineConfig.onnxruntime.use_cuda": True,
            "EngineConfig.onnxruntime.cuda_ep_cfg.device_id": int(config.rapidocr_device.split(":")[1]),
        })
    ocr_engine = RapidOCR(params=ocr_params)
    if config.rapidocr_device != "cpu":
        requested_id = config.rapidocr_device.split(":")[1]
        for component in (ocr_engine.text_det, ocr_engine.text_cls, ocr_engine.text_rec):
            session = component.session.session
            providers = session.get_provider_options()
            if providers.get("CUDAExecutionProvider", {}).get("device_id") != requested_id:
                raise RuntimeError("RapidOCR CUDA session fell back or selected a different device")
            session.disable_fallback()
    ocr = RapidOCRAdapter(ocr_engine, np.asarray)

    face_path = checked_file(root / YUNET_FILE, YUNET_SHA)
    args = (face_path, "", (320, 320), 0.84, 0.30, 5000)
    if config.yunet_device == "cpu":
        face = YuNetAdapter(cv2.FaceDetectorYN.create(*args), cv2, np.asarray)
    else:
        device = int(config.yunet_device.split(":")[1])
        if device >= cv2.cuda.getCudaEnabledDeviceCount():
            raise RuntimeError("YuNet CUDA requires an existing CUDA-enabled OpenCV")
        target = cv2.dnn.DNN_TARGET_CUDA
        backend = cv2.dnn.DNN_BACKEND_CUDA
        if target not in cv2.dnn.getAvailableTargets(backend):
            raise RuntimeError("OpenCV CUDA DNN target is unavailable")
        cv2.cuda.setDevice(device)
        face = _DeviceYuNet(cv2.FaceDetectorYN.create(*args, backend, target), cv2, np.asarray, device)
    if face.model is None:
        raise RuntimeError("YuNet initialization failed")

    clip_device = config.clip_device
    clip_processor = CLIPProcessor.from_pretrained(CLIP_ID, revision=CLIP_REV, local_files_only=True)
    clip_model = CLIPModel.from_pretrained(CLIP_ID, revision=CLIP_REV, local_files_only=True).eval().to(clip_device)
    with torch.inference_mode():
        args = clip_processor(text=list(CLIP_CAPTIONS.values()), padding=True, return_tensors="pt").to(clip_device)
        features = clip_model.get_text_features(**args)
        features = features.pooler_output if hasattr(features, "pooler_output") else features
        text = torch.nn.functional.normalize(features, dim=-1)
    clip = _DeviceClip(clip_processor, clip_model, text, torch, clip_device)
    return ocr, face, clip


def _load_qwen(torch, device, adapter):
    from transformers import AutoModelForImageTextToText, AutoProcessor, BitsAndBytesConfig

    with torch.cuda.device(device):
        processor = AutoProcessor.from_pretrained(
            MODEL_ID, revision=QWEN_REV, local_files_only=True, min_pixels=224 * 224, max_pixels=768**2,
        )
        quant = BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_quant_type="nf4",
                                   bnb_4bit_use_double_quant=True, bnb_4bit_compute_dtype=torch.float16)
        model = AutoModelForImageTextToText.from_pretrained(
            MODEL_ID, revision=QWEN_REV, local_files_only=True, quantization_config=quant, device_map={"": device},
            dtype=torch.float16, attn_implementation="sdpa", low_cpu_mem_usage=True,
        ).eval()
        if not getattr(model, "is_loaded_in_4bit", False):
            raise RuntimeError("Qwen did not load in 4-bit mode")
    return adapter(processor, model, torch, device)


def load_runtime(config, *, legacy=False):
    import torch

    devices = select_devices(config, torch.cuda.device_count() if torch.cuda.is_available() else 0)
    if legacy and (len(devices) != 1 or any(device != "cpu" for device in
                                           (config.rapidocr_device, config.yunet_device, config.clip_device))):
        raise ValueError("V1 baseline uses one GPU and CPU helpers")
    for helper in (config.rapidocr_device, config.yunet_device, config.clip_device):
        if helper != "cpu" and int(helper.split(":")[1]) >= torch.cuda.device_count():
            raise RuntimeError("Requested helper device is unavailable")
    adapter = QwenAdapter if legacy else QwenV2Adapter
    workers = []
    fallback = "device_unavailable" if devices != config.qwen_devices else None
    for device in devices:
        try:
            workers.append(_load_qwen(torch, device, adapter))
        except torch.cuda.OutOfMemoryError:
            if not workers or not config.allow_single_fallback:
                raise
            fallback = "secondary_oom"
            break
    if fallback == "secondary_oom":
        with torch.cuda.device(devices[1]):
            torch.cuda.empty_cache()
    helpers = load_helpers(config, torch)
    actual = devices[:len(workers)]
    for device in actual:
        torch.cuda.synchronize(device)
    return Runtime(tuple(workers), helpers, actual, fallback)
