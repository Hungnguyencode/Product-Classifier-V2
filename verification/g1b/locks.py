"""Published artifacts and runtime package versions for the proposed T4 run."""

PACKAGES = {
    "transformers": "5.20.2",
    "huggingface-hub": "1.33.0",
    "accelerate": "1.12.0",
    "bitsandbytes": "0.49.2",
    "rapidocr": "3.7.0",
    "onnxruntime": "1.23.2",
    "opencv-python": "4.12.0.88",
    "numpy": "2.2.6",
    "Pillow": "12.3.0",
    "PyMuPDF": "1.26.5",
    "requests": "2.32.5",
}

QWEN_REV = "851bf6e806efd8d0a36b00ddf55e13ccb7b8cd0a"
CLIP_REV = "3d74acf9a28c67741b2f4f2ea7635f0aaf6f0268"
YUNET_REV = "d4938dfc9d4ec5d098bfa33e98b3f3345a236586"
YUNET_REPO = "opencv/opencv_zoo"
YUNET_FILE = "models/face_detection_yunet/face_detection_yunet_2023mar.onnx"
YUNET_SHA = "8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4"

OCR_BASE = "https://www.modelscope.cn/models/RapidAI/RapidOCR/resolve/v3.7.0/onnx/PP-OCRv4/"
OCR_FILES = {
    "Det": ("det/ch_PP-OCRv4_det_infer.onnx", "d2a7720d45a54257208b1e13e36a8479894cb74155a5efe29462512d42f49da9"),
    "Cls": ("cls/ch_ppocr_mobile_v2.0_cls_infer.onnx", "e47acedf663230f8863ff1ab0e64dd2d82b838fceb5957146dab185a89d6215c"),
    "Rec": ("rec/ch_PP-OCRv4_rec_infer.onnx", "48fc40f24f6d2a207a2b1091d3437eb3cc3eb6b676dc3ef9c37384005483683b"),
}
