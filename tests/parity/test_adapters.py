import hashlib
import json
import re
import sys
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest
from PIL import Image

from product_classifier.captions import CLIP_CAPTIONS
from product_classifier.evidence import CLIPAdapter, RapidOCRAdapter, YuNetAdapter, load_helpers
from product_classifier.qwen import QwenAdapter, json_from_qwen

from .oracle import run_cell


def reference_policy(**updates):
    context = dict(hashlib=hashlib, json=json, re=re, QWEN_IMAGE_SIDE=768, MIN_ACCEPT_CONFIDENCE=0.76,
                   ocr_engine=None, face_model=None, clip_model=None, np=np, Image=Image)
    context.update(updates)
    return run_cell("M", 15, context)


@pytest.mark.parametrize("raw", [
    '<think>{"label":"fixed"}</think> prefix {"label":"personalized","confidence":"1.7"}',
    '{"label":"uncertain","confidence":-0.01}',
    '{"label":"fixed"}',
    '{"label":"fixed","confidence":"NaN"}',
    '{"label":"fixed","confidence":null}',
    '{bad} {"label":"fixed","confidence":0.8}',
    '{"label":"fixed","reason":{"nested":"unsupported"}}',
    '{"label":"PER","confidence":0.8}',
    "no JSON",
])
def test_qwen_parser(raw):
    assert json_from_qwen(raw) == reference_policy()["json_from_qwen"](raw)


@pytest.mark.parametrize("side,thumbnail", [(768, False), (512, True)])
def test_qwen_exact_messages_generation_and_decode(side, thumbnail):
    def setup():
        trace = []

        class Input(dict):
            def to(self, device):
                trace.append(("device", device))
                return self

        class Processor:
            tokenizer = SimpleNamespace(eos_token_id=24)

            def apply_chat_template(self, messages, **flags):
                system, user = messages
                media, metadata = user["content"]
                image = media["image"]
                trace.append(("template", system, user["role"], media["type"], image.mode, image.size,
                              hashlib.sha256(image.tobytes()).hexdigest(), metadata, flags))
                return Input(input_ids=np.array([[2, 4, 8]]))

            def batch_decode(self, tokens, **flags):
                trace.append(("decode", tokens.tolist(), flags))
                return ['{"label":"fixed","confidence":0.9}' + " " * 1800]

        def generate(*, input_ids, **flags):
            trace.append(("generate", input_ids.tolist(), flags))
            return np.array([[2, 4, 8, 16, 32]])

        return trace, Processor(), SimpleNamespace(generate=generate), SimpleNamespace(inference_mode=nullcontext)

    expected_trace, ref_processor, ref_model, ref_torch = setup()
    actual_trace, processor, model, torch = setup()
    args = (Image.new("RGB", (1001, 563), "cyan"),
            {"title": "unicode ' ế " * 70, "product_type": "T" * 120},
            "á" * 950, 2, "photo_portrait", 0.0301, thumbnail)
    ref = reference_policy(processor=ref_processor, qwen=ref_model, torch=ref_torch)
    assert QwenAdapter(processor, model, torch).infer(*args, image_limit=side) == ref["qwen_inference"](
        *args, image_limit=side,
    )
    assert actual_trace == expected_trace


def test_qwen_model_load_configuration(monkeypatch):
    def setup():
        qwen = Mock()
        processor = Mock()
        torch = SimpleNamespace(cuda=SimpleNamespace(is_available=lambda: True, get_device_name=lambda n: "Stub",
                                                    get_device_properties=lambda n: SimpleNamespace(total_memory=1)),
                                float16="float16")
        imports = SimpleNamespace(AutoProcessor=SimpleNamespace(from_pretrained=Mock(return_value=processor)),
                                  AutoModelForImageTextToText=SimpleNamespace(from_pretrained=Mock(return_value=qwen)),
                                  BitsAndBytesConfig=Mock(return_value="quantized"), __version__="stub")
        return torch, imports, processor, qwen

    ref_torch, ref_imports, _, ref_qwen = setup()
    torch, imports, processor, qwen = setup()
    monkeypatch.setitem(sys.modules, "transformers", ref_imports)
    run_cell("M", 9, dict(torch=ref_torch, MODEL_ID="Qwen/Qwen3.5-4B", QWEN_IMAGE_SIDE=768,
                         AutoProcessor=ref_imports.AutoProcessor,
                         AutoModelForImageTextToText=ref_imports.AutoModelForImageTextToText,
                         BitsAndBytesConfig=ref_imports.BitsAndBytesConfig), first=4)
    monkeypatch.setitem(sys.modules, "torch", torch)
    monkeypatch.setitem(sys.modules, "transformers", imports)
    got = QwenAdapter.load()
    assert got.model is qwen and got.processor is processor and got.device == "cuda:0"
    assert qwen.eval.call_args_list == ref_qwen.eval.call_args_list
    assert imports.BitsAndBytesConfig.call_args_list == ref_imports.BitsAndBytesConfig.call_args_list
    for name in ("AutoProcessor", "AutoModelForImageTextToText"):
        assert getattr(imports, name).from_pretrained.call_args_list == getattr(ref_imports, name).from_pretrained.call_args_list
    assert QwenAdapter.load(device_index=2).device == "cuda:2"
    assert imports.AutoModelForImageTextToText.from_pretrained.call_args.kwargs["device_map"] == {"": 2}


@pytest.mark.parametrize("ocr_value", [SimpleNamespace(txts=["œ" * 1800, "next"]),
                                       ([["box", "OCR tuple"], ["invalid"]], None), object(), RuntimeError("stub")])
def test_rapidocr_evidence(ocr_value):
    def extract(array):
        assert array.shape == (2, 7, 3)
        if isinstance(ocr_value, Exception):
            raise ocr_value
        return ocr_value

    image = Image.new("RGB", (7, 2), "white")
    ref = reference_policy(ocr_engine=Mock(side_effect=extract))
    engine = Mock(side_effect=extract)
    assert RapidOCRAdapter(engine, np.asarray).read(image) == ref["get_ocr_text"](image)
    assert engine.call_count == ref["ocr_engine"].call_count


@pytest.mark.parametrize("faces", [[0, 1], None, RuntimeError("stub")])
def test_yunet_resize_and_count(faces):
    def setup():
        detector = Mock()
        if isinstance(faces, Exception):
            detector.detect.side_effect = faces
        else:
            detector.detect.return_value = (None, faces)
        cv2 = SimpleNamespace(cvtColor=Mock(side_effect=lambda a, _: a[:, :, ::-1]), COLOR_RGB2BGR=10)
        return detector, cv2

    ref_face, ref_cv2 = setup()
    face, cv2 = setup()
    ref = reference_policy(face_model=ref_face, cv2=ref_cv2)
    image = Image.new("RGB", (1250, 900), (50, 120, 240))
    assert YuNetAdapter(face, cv2, np.asarray).count(image) == ref["get_face_count"](image)
    assert face.setInputSize.call_args_list == ref_face.setInputSize.call_args_list
    for got, expected in ((face.detect, ref_face.detect), (cv2.cvtColor, ref_cv2.cvtColor)):
        assert got.call_count == expected.call_count
        assert np.array_equal(got.call_args.args[0], expected.call_args.args[0])
        assert got.call_args.args[1:] == expected.call_args.args[1:]


class Tensor:
    def __init__(self, values):
        self.values = np.asarray(values)

    @property
    def T(self):
        return Tensor(self.values.T)

    def __matmul__(self, other):
        return Tensor(self.values @ other.values)

    def cpu(self):
        return self

    def flatten(self):
        return Tensor(self.values.flatten())

    def tolist(self):
        return self.values.tolist()


@pytest.mark.parametrize("degrade", [False, True])
def test_helper_initialization_and_clip_scores(tmp_path, monkeypatch, degrade):
    def setup():
        face = Mock(side_effect=RuntimeError("stub") if degrade else None)
        rapidocr = Mock(side_effect=RuntimeError("stub") if degrade else None)
        getter = Mock(return_value=Mock(content=b"fixture weights placeholder"))
        processor = Mock(return_value={})
        model = Mock()
        model.eval.return_value.cpu.return_value = model
        model.get_text_features.return_value = SimpleNamespace(
            pooler_output=Tensor([[0.38 + i * 0.001, 0.41 - i * 0.001] for i in range(11)])
        )
        model.get_image_features.return_value = Tensor([[0.58, 0.79]])
        proc_class = SimpleNamespace(from_pretrained=Mock(return_value=processor))
        model_class = SimpleNamespace(from_pretrained=Mock(return_value=model,
                                                           side_effect=RuntimeError("stub") if degrade else None))
        norm = Mock(side_effect=lambda v, dim: Tensor(v.values / np.linalg.norm(v.values, axis=dim, keepdims=True)))
        torch = SimpleNamespace(inference_mode=nullcontext, nn=SimpleNamespace(functional=SimpleNamespace(normalize=norm)))
        return dict(cv2=SimpleNamespace(FaceDetectorYN=SimpleNamespace(create=face)), RapidOCR=rapidocr,
                    requests=SimpleNamespace(get=getter), CLIPModel=model_class, CLIPProcessor=proc_class, torch=torch)

    original = setup()
    extracted = setup()
    old_dir, new_dir = tmp_path / "ref", tmp_path / "src"
    old_dir.mkdir()
    new_dir.mkdir()
    ref = run_cell("M", 11, dict(original, CLIP_ID="openai/clip-vit-base-patch32", OUTPUT_DIR=old_dir), first=5)
    for module, value in (
        ("cv2", extracted["cv2"]), ("requests", extracted["requests"]),
        ("rapidocr", SimpleNamespace(RapidOCR=extracted["RapidOCR"])),
        ("transformers", SimpleNamespace(CLIPModel=extracted["CLIPModel"], CLIPProcessor=extracted["CLIPProcessor"])),
    ):
        monkeypatch.setitem(sys.modules, module, value)
    adapters = load_helpers(new_dir, extracted["torch"])
    assert tuple(a is None for a in adapters) == tuple(ref[key] is None for key in ("ocr_engine", "face_model", "clip_model"))
    assert list(CLIP_CAPTIONS.items()) == list(ref["CLIP_CAPTIONS"].items())
    assert extracted["requests"].get.call_args_list == original["requests"].get.call_args_list
    original["RapidOCR"].assert_called_once_with()
    extracted["RapidOCR"].assert_called_once_with()
    original_face = original["cv2"].FaceDetectorYN.create.call_args.args
    extracted_face = extracted["cv2"].FaceDetectorYN.create.call_args.args
    assert original_face[1:] == extracted_face[1:]
    assert (old_dir / "face_detection_yunet_2023mar.onnx").read_bytes() == (
        new_dir / "face_detection_yunet_2023mar.onnx"
    ).read_bytes()
    for name in ("CLIPModel", "CLIPProcessor"):
        assert extracted[name].from_pretrained.call_args_list == original[name].from_pretrained.call_args_list
    if not degrade:
        image = Image.new("RGB", (9, 7))
        old = reference_policy(**{key: ref[key] for key in
                                 ("CLIP_CAPTIONS", "clip_processor", "clip_model", "clip_text_features", "torch")})
        clip: CLIPAdapter = adapters[2]
        assert clip.score(image) == old["get_clip_results"](image)
        assert clip.processor.call_args_list == ref["clip_processor"].call_args_list
        clip.model.get_image_features.side_effect = RuntimeError("CLIP failure")
        ref["clip_model"].get_image_features.side_effect = RuntimeError("CLIP failure")
        assert clip.score(image) == old["get_clip_results"](image)
