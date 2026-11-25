"""Single-T4 verification runner. Importing this file starts no work."""

import csv
import hashlib
import io
import json
import platform
import re
import subprocess
import sys
import time
from dataclasses import asdict
from functools import partial
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from types import SimpleNamespace
from zipfile import ZIP_DEFLATED, ZipFile

from product_classifier import V1Classifier, V1Config
from product_classifier.captions import CLIP_CAPTIONS
from product_classifier.config import CLIP_ID, MODEL_ID
from product_classifier.evidence import CLIPAdapter, RapidOCRAdapter, YuNetAdapter
from product_classifier.media import MediaLoader
from product_classifier.qwen import QwenAdapter

from .corpus import digest, load_snapshot, synthetic_snapshot
from .locks import CLIP_REV, OCR_BASE, OCR_FILES, PACKAGES, QWEN_REV, YUNET_FILE, YUNET_REPO, YUNET_REV, YUNET_SHA


class VerificationError(RuntimeError):
    """Public diagnostic produced by this kit."""


def check_host():
    result = subprocess.run(
        ["nvidia-smi", "--query-gpu=index,name,driver_version,memory.total", "--format=csv,noheader,nounits"],
        text=True, capture_output=True, check=True, timeout=15,
    )
    gpus = [
        {"index": int(index), "name": name, "driver": driver, "memory_mib": int(memory)}
        for index, name, driver, memory in csv.reader(result.stdout.splitlines(), skipinitialspace=True)
    ]
    if not any("T4" in gpu["name"] for gpu in gpus):
        raise VerificationError("Select a T4 accelerator in Kaggle")
    return gpus


def install_pins(work):
    torch_version = version("torch")
    if any(module in sys.modules for module in ("torch", "numpy", "PIL", "transformers", "cv2")):
        raise VerificationError("Start in a fresh Kaggle session before installing pins")
    constraints = work / "constraints.txt"
    constraints.write_text(f"torch=={torch_version}\n", encoding="utf-8")
    subprocess.run(
        [sys.executable, "-m", "pip", "--isolated", "install", "--disable-pip-version-check", "-q",
         "--constraint", str(constraints), *[f"{name}=={pin}" for name, pin in PACKAGES.items()]],
        check=True,
    )
    actual = {name: version(name) for name in PACKAGES}
    if actual != PACKAGES or version("torch") != torch_version:
        raise VerificationError("Runtime versions differ from install constraints")
    for name in ("torch", "torchvision", "tokenizers", "safetensors", "omegaconf", "hf-xet"):
        try:
            actual[name] = version(name)
        except PackageNotFoundError:
            actual[name] = None
    return actual


def confirm_revision(download, model_id, revision):
    config_file = Path(download(model_id, "config.json", revision=revision))
    if config_file.parent.name != revision:
        raise VerificationError("Model snapshot revision does not match its pin")


def load_models(work, config, report):
    import cv2
    import numpy as np
    import requests
    import torch
    from huggingface_hub import hf_hub_download
    from rapidocr import RapidOCR
    from transformers import AutoModelForImageTextToText, AutoProcessor, BitsAndBytesConfig, CLIPModel, CLIPProcessor

    report["stage"] = "qwen"
    confirm_revision(hf_hub_download, MODEL_ID, QWEN_REV)
    processor = AutoProcessor.from_pretrained(
        MODEL_ID, revision=QWEN_REV, min_pixels=224 * 224, max_pixels=config.qwen_image_side**2,
    )
    quantization = BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_quant_type="nf4",
                                    bnb_4bit_use_double_quant=True, bnb_4bit_compute_dtype=torch.float16)
    model = AutoModelForImageTextToText.from_pretrained(
        MODEL_ID, revision=QWEN_REV, quantization_config=quantization, device_map={"": 0},
        dtype=torch.float16, attn_implementation="sdpa", low_cpu_mem_usage=True,
    )
    model.eval()
    if not getattr(model, "is_loaded_in_4bit", False):
        raise VerificationError("Qwen did not load in 4-bit mode")
    report["models"]["qwen"] = {"initialized": True, "id": MODEL_ID, "revision": QWEN_REV}

    report["stage"] = "rapidocr"
    parameters = {}
    hashes = {}
    for stage, (name, sha) in OCR_FILES.items():
        local = work / Path(name).name
        response = requests.get(OCR_BASE + name, timeout=(10, 60))
        response.raise_for_status()
        if digest(response.content) != sha:
            raise VerificationError("RapidOCR artifact SHA-256 mismatch")
        local.write_bytes(response.content)
        parameters[f"{stage}.model_path"] = str(local)
        hashes[stage] = sha
    ocr = RapidOCR(params=parameters)
    report["models"]["rapidocr"] = {"initialized": True, "release": PACKAGES["rapidocr"], "sha256": hashes}

    report["stage"] = "yunet"
    yunet_file = hf_hub_download(YUNET_REPO, YUNET_FILE, revision=YUNET_REV)
    if digest(Path(yunet_file).read_bytes()) != YUNET_SHA:
        raise VerificationError("YuNet artifact SHA-256 mismatch")
    face = cv2.FaceDetectorYN.create(str(yunet_file), "", (320, 320), 0.84, 0.30, 5000)
    if face is None:
        raise VerificationError("YuNet returned no detector")
    report["models"]["yunet"] = {"initialized": True, "revision": YUNET_REV, "sha256": YUNET_SHA}

    report["stage"] = "clip"
    confirm_revision(hf_hub_download, CLIP_ID, CLIP_REV)
    clip = CLIPAdapter.load(
        SimpleNamespace(from_pretrained=partial(CLIPProcessor.from_pretrained, revision=CLIP_REV)),
        SimpleNamespace(from_pretrained=partial(CLIPModel.from_pretrained, revision=CLIP_REV)), torch,
    )
    report["models"]["clip"] = {"initialized": True, "id": CLIP_ID, "revision": CLIP_REV}
    if ocr is None or clip.text_features is None:
        raise VerificationError("All helpers must initialize")
    return V1Classifier(QwenAdapter(processor, model, torch), config=config,
                        ocr=RapidOCRAdapter(ocr, np.asarray), face=YuNetAdapter(face, cv2, np.asarray), clip=clip)


def legacy_namespace(source, sha256, classifier, fetch, *, pdf, cv2, np, torch):
    from PIL import Image, ImageFile, ImageOps

    if digest(source) != sha256:
        raise VerificationError("Reference source SHA-256 mismatch")
    config = classifier.config
    Image.MAX_IMAGE_PIXELS = 180_000_000
    ImageFile.LOAD_TRUNCATED_IMAGES = True
    namespace = dict(
        hashlib=hashlib, io=io, json=json, re=re, np=np, cv2=cv2, torch=torch, fitz=pdf,
        Image=Image, ImageOps=ImageOps, fetch_bytes=fetch, MAX_IMAGE_SIDE=config.max_image_side,
        MAX_PDF_PAGES=config.max_pdf_pages, QWEN_IMAGE_SIDE=config.qwen_image_side,
        MIN_ACCEPT_CONFIDENCE=config.min_accept_confidence, processor=classifier.qwen.processor,
        qwen=classifier.qwen.model, ocr_engine=classifier.ocr.engine, face_model=classifier.face.model,
        clip_model=classifier.clip.model, clip_processor=classifier.clip.processor,
        clip_text_features=classifier.clip.text_features,
    )
    exec(compile(source, "<verified V1 reference>", "exec"), namespace)
    if list(namespace["CLIP_CAPTIONS"].items()) != list(CLIP_CAPTIONS.items()):
        raise VerificationError("CLIP caption order differs")
    return namespace


def snapshot_fetch(assets):
    def fetch(alias):
        if alias not in assets:
            raise FileNotFoundError("Frozen media missing")
        return assets[alias]
    return fetch


def trace_qwen(infer, events):
    def wrapped(*args, **kwargs):
        side = kwargs.get("image_limit", 768)
        try:
            parsed, raw = infer(*args, **kwargs)
        except Exception as exc:
            events.append({"stage": "qwen", "exception": type(exc).__name__, "image_limit": side})
            raise
        if parsed is None:
            events.append({"stage": "qwen", "exception": "INVALID_JSON", "image_limit": side})
        return parsed, raw
    return wrapped


def normalize(value):
    if isinstance(value, str):
        return re.sub(r"(<_io\.BytesIO object at )0x[0-9a-fA-F]+", r"\g<1><address>", value)
    if isinstance(value, dict):
        return {key: normalize(item) for key, item in value.items()}
    if isinstance(value, list):
        return [normalize(item) for item in value]
    return value


def differences(left, right):
    return [name for name in sorted(left.keys() | right.keys())
            if name not in left or name not in right or normalize(left[name]) != normalize(right[name])]


def raster_signature(fetched):
    return [
        (art["source"], art["page"], art["pdf_pages"], art["image"].mode, art["image"].size, digest(art["image"].tobytes()))
        for art in fetched["artworks"]
    ]


def row_summary(result, media_errors, elapsed, events):
    labels = {"fixed": "FIX", "personalized": "PER", "": None}
    for image, artifact in enumerate(result["details"]):
        if artifact["ocr_text"].startswith("[OCR_ERROR]"):
            events.append({"stage": "rapidocr", "exception": "OCR_ERROR", "image_index": image})
        if artifact["face_count"] == -1:
            events.append({"stage": "yunet", "exception": "DETECTION_ERROR", "image_index": image})
        if artifact["clip_top"].startswith("error:"):
            events.append({"stage": "clip", "exception": "SCORING_ERROR", "image_index": image})
    decode_issues = [
        "PDF_TRUNCATED" if "truncated" in text else
        "FROZEN_MEDIA_MISSING" if "Frozen media missing" in text else "DECODE_FAILED"
        for text in media_errors
    ]
    return {"status": result["status"], "label": labels[result["classification"]],
            "confidence": result["confidence"], "review": result["review_required"], "source": result["source_used"],
            "images_checked": result["image_count_checked"], "error_count": len(result["errors"]),
            "media_issues": decode_issues, "model_events": list(events), "seconds": round(elapsed, 6)}


def compare(rows, runners, torch, report):
    passes = {}
    for name, fetch, combine, events in runners:
        storage = []
        stats = {"PER": 0, "FIX": 0, "failed": 0, "model_events": 0, "rows": 0}
        report["passes"][name] = stats
        torch.cuda.synchronize(0)
        torch.cuda.empty_cache()
        torch.cuda.reset_peak_memory_stats(0)
        start = time.perf_counter()
        for index, row in enumerate(rows):
            events.clear()
            row_start = time.perf_counter()
            fetched = fetch(index, row)
            output = combine(row, fetched)
            torch.cuda.synchronize(0)
            summary = row_summary(output, fetched["errors"], time.perf_counter() - row_start, events)
            stats[summary["label"] or "failed"] += 1
            stats["model_events"] += len(events)
            stats["rows"] += 1
            storage.append((output, raster_signature(fetched), summary))
        elapsed = time.perf_counter() - start
        stats.update(seconds=elapsed, rows_per_hour=len(storage) * 3600 / elapsed,
                     peak_allocated_bytes=torch.cuda.max_memory_allocated(0),
                     peak_reserved_bytes=torch.cuda.max_memory_reserved(0))
        passes[name] = storage
    for index, (legacy, engine) in enumerate(zip(passes["legacy"], passes["engine"], strict=True)):
        original, legacy_pixels, legacy_summary = legacy
        extracted, engine_pixels, engine_summary = engine
        changed = differences(original, extracted)
        if legacy_pixels != engine_pixels:
            changed.append("decoded_artworks")
        if legacy_summary["model_events"] != engine_summary["model_events"]:
            changed.append("model_events")
        report["rows"].append({"row_index": index, "differences": changed,
                               "legacy": legacy_summary, "engine": engine_summary})


def run(work, archive, *, authorized_manifest=None, authorization_id=None, expected_platform=None):
    report = {"run_status": "failed", "stage": "runtime", "scope": "authorized" if authorized_manifest else "synthetic",
              "models": {}, "passes": {}, "rows": [], "parity_gate": "pending_PO_review"}
    start = time.perf_counter()
    try:
        report["detected_gpus"] = check_host()
        report["packages"] = install_pins(work)
        import cv2
        import fitz
        import numpy as np
        import torch
        from packaging.version import Version

        if not torch.cuda.is_available() or Version(torch.__version__) < Version("2.6"):
            raise VerificationError("Need the preinstalled CUDA PyTorch 2.6 or newer")
        if not cv2.__version__.startswith("4.12.0"):
            raise VerificationError("OpenCV import does not match the pinned wheel")
        if "T4" not in torch.cuda.get_device_name(0):
            raise VerificationError("Logical CUDA device 0 must be a T4")
        torch.cuda.set_device(0)
        report["platform"] = {"python": platform.python_version(), "torch": torch.__version__,
                              "cuda": torch.version.cuda, "cv2": cv2.__version__,
                              "devices": [torch.cuda.get_device_name(i) for i in range(torch.cuda.device_count())],
                              "active_cuda_device": 0, "system": platform.system()}
        if expected_platform and any(report["platform"].get(key) != value for key, value in expected_platform.items()):
            raise VerificationError("Kaggle base platform differs from the expected platform")

        report["stage"] = "snapshot"
        scope, rows, assets, corpus_hash = (load_snapshot(authorized_manifest, authorization_id) if authorized_manifest
                                           else synthetic_snapshot(work / "synthetic"))
        report.update(scope=scope, snapshot_sha256=corpus_hash, asset_count=len(assets), row_count=len(rows))
        provenance = json.loads((work / "provenance.json").read_bytes())
        report["provenance"] = provenance
        for relative, checksum in provenance["files"].items():
            if digest((work / relative).read_bytes()) != checksum:
                raise VerificationError("Bundled source SHA-256 mismatch")
        config = V1Config()
        report["configuration"] = asdict(config)
        ready = time.perf_counter()
        classifier = load_models(work, config, report)
        torch.cuda.synchronize(0)
        report["setup_seconds"] = time.perf_counter() - start
        report["model_init_seconds"] = time.perf_counter() - ready
        report["stage"] = "comparison"
        fetch = snapshot_fetch(assets)
        loader = MediaLoader(config, pdf=fitz)
        loader.fetch_bytes = fetch
        legacy = legacy_namespace((work / "reference.txt").read_bytes(), provenance["files"]["reference.txt"],
                                  classifier, fetch, pdf=fitz, cv2=cv2, np=np, torch=torch)
        legacy_events, engine_events = [], []
        legacy["qwen_inference"] = trace_qwen(legacy["qwen_inference"], legacy_events)
        classifier.qwen.infer = trace_qwen(classifier.qwen.infer, engine_events)
        compare(rows, [("legacy", legacy["load_row_artworks"], legacy["combine_row"], legacy_events),
                       ("engine", loader.load_row, classifier.combine_row, engine_events)], torch, report)
        report["differing_rows"] = sum(bool(row["differences"]) for row in report["rows"])
        report["run_status"] = report["stage"] = "completed"
    except (Exception, KeyboardInterrupt) as exc:
        report["fatal_error"] = {"stage": report["stage"], "exception": type(exc).__name__}
        if isinstance(exc, VerificationError):
            report["fatal_error"]["diagnostic"] = str(exc)
        elif getattr(getattr(exc, "response", None), "status_code", None) is not None:
            report["fatal_error"]["http_status"] = exc.response.status_code
    finally:
        report["total_seconds"] = time.perf_counter() - start
        if platform.system() == "Linux":
            import resource

            report["host_peak_rss_bytes"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * 1024
        archive = Path(archive)
        pending = archive.with_suffix(".tmp")
        with ZipFile(pending, "w", ZIP_DEFLATED) as output:
            output.writestr("verification.json", json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False))
        pending.replace(archive)
    return report


if __name__ == "__main__":
    work = Path.cwd()
    settings = json.loads((work / "settings.json").read_bytes())
    run(work, Path(sys.argv[1]), **settings)
