"""V1 evidence adapters. Model initialization is explicit."""

from .captions import CLIP_CAPTIONS
from .config import CLIP_ID

YUNET_FILENAME = "face_detection_yunet_2023mar.onnx"
YUNET_MODEL_URL = (
    "https://huggingface.co/opencv/opencv_zoo/resolve/main/models/"
    "face_detection_yunet/face_detection_yunet_2023mar.onnx"
)


class RapidOCRAdapter:
    def __init__(self, engine, asarray):
        self.engine = engine
        self.asarray = asarray

    def read(self, img):
        try:
            result = self.engine(self.asarray(img))
            if hasattr(result, "txts"):
                return " | ".join(map(str, result.txts or []))[:1700]
            if isinstance(result, tuple):
                lines = result[0] or []
                return " | ".join(str(x[1]) for x in lines if isinstance(x, (list, tuple)) and len(x) >= 2)[:1700]
            return ""
        except Exception as exc:
            return "[OCR_ERROR] " + str(exc)[:120]


class YuNetAdapter:
    def __init__(self, model, cv2, asarray):
        self.model = model
        self.cv2 = cv2
        self.asarray = asarray

    def count(self, img):
        try:
            image = img.copy()
            image.thumbnail((1000, 1000))
            bgr = self.cv2.cvtColor(self.asarray(image), self.cv2.COLOR_RGB2BGR)
            self.model.setInputSize((int(bgr.shape[1]), int(bgr.shape[0])))
            _, faces = self.model.detect(bgr)
            return 0 if faces is None else int(len(faces))
        except Exception:
            return -1


class CLIPAdapter:
    def __init__(self, processor, model, text_features, torch):
        self.processor = processor
        self.model = model
        self.text_features = text_features
        self.torch = torch

    @classmethod
    def load(cls, processor_class, model_class, torch):
        processor = processor_class.from_pretrained(CLIP_ID)
        model = model_class.from_pretrained(CLIP_ID).eval().cpu()
        with torch.inference_mode():
            args = processor(text=list(CLIP_CAPTIONS.values()), padding=True, return_tensors="pt")
            features = model.get_text_features(**args)
            features = features.pooler_output if hasattr(features, "pooler_output") else features
            text_features = torch.nn.functional.normalize(features, dim=-1)
        return cls(processor, model, text_features, torch)

    def score(self, img):
        try:
            with self.torch.inference_mode():
                args = self.processor(images=img, return_tensors="pt")
                features = self.model.get_image_features(**args)
                features = features.pooler_output if hasattr(features, "pooler_output") else features
                features = self.torch.nn.functional.normalize(features, dim=-1)
                similarity = (features @ self.text_features.T).cpu().flatten().tolist()
            scores = dict(zip(CLIP_CAPTIONS, [round(float(x), 4) for x in similarity]))
            top = max(scores, key=scores.get)
            photo = max(scores.get(k, 0.0) for k in ("photo_real_person", "photo_portrait", "photo_group"))
            art = max(
                scores.get(k, 0.0)
                for k in ("illustration_person", "painted_person", "tarot", "religious", "landscape_art")
            )
            return scores, top, round(photo - art, 4)
        except Exception as exc:
            return {}, "error:" + str(exc)[:100], 0.0


def load_helpers(output_dir, torch):
    """Keep legacy initialization order and per-helper degradation."""
    import cv2
    import numpy as np
    import requests
    from rapidocr import RapidOCR
    from transformers import CLIPModel, CLIPProcessor

    try:
        ocr = RapidOCRAdapter(RapidOCR(), np.asarray)
    except Exception:
        ocr = None
    try:
        path = output_dir / YUNET_FILENAME
        if not path.exists() or path.stat().st_size < 100_000:
            response = requests.get(YUNET_MODEL_URL, timeout=90)
            response.raise_for_status()
            path.write_bytes(response.content)
        detector = cv2.FaceDetectorYN.create(str(path), "", (320, 320), 0.84, 0.30, 5000)
        face = YuNetAdapter(detector, cv2, np.asarray)
    except Exception:
        face = None
    try:
        clip = CLIPAdapter.load(CLIPProcessor, CLIPModel, torch)
    except Exception:
        clip = None
    return ocr, face, clip
