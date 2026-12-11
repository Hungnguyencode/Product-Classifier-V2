"""PO requirement (RC.28): CLIP, RapidOCR, YuNet and Qwen each pass their pinned SHA-256 check before that model
processes any customer data. The check stays per model (no strict "all hashes before any row" mode).

How the code guarantees it (fast engine, staged setup, the released path):
* RapidOCR and YuNet: ``runtime_v2.load_helpers`` hashes every model file with ``checked_file`` before it builds the
  ONNX/OpenCV objects from that file; a mismatch raises, so no helper object exists. The files themselves were
  also checked when written (``production_worker.prepare_runtime``).
* CLIP: ``fast_load`` returns the helpers (CLIP, OCR, YuNet) only after the CLIP snapshot hash passed
  (``clip_verified``); the engine receives helpers only through that return value.
* Qwen: the worker is a ``DeferredQwen`` that becomes usable only after the full hash check (Qwen included) passed.

The test below runs the real ``fast_load``/``_staged_runtime``/``load_helpers``/``start_deferred`` with fake model
libraries and a recorded event log, with the hashes deliberately slower than the loads."""

import inspect
import sys
import threading
import time
import types
from types import SimpleNamespace

import pytest

from product_classifier import production_worker, runtime_v2
from product_classifier.fast_v2 import setup


class Log:
    def __init__(self):
        self.events, self.lock = [], threading.Lock()

    def __call__(self, name):
        with self.lock:
            self.events.append(name)

    def index(self, name):
        return self.events.index(name)


@pytest.fixture
def fake_stack(tmp_path, monkeypatch):
    log = Log()
    hub = tmp_path / "hub"
    from product_classifier.config import CLIP_ID, MODEL_ID

    snapshots = {}
    for repo, revision in ((MODEL_ID, runtime_v2.QWEN_REV), (CLIP_ID, runtime_v2.CLIP_REV),
                           ("opencv/opencv_zoo", production_worker.YUNET_REV)):
        path = hub / f"models--{repo.replace('/', '--')}" / "snapshots" / revision
        path.mkdir(parents=True)
        snapshots[repo] = str(path)
    hf = types.ModuleType("huggingface_hub")
    hf.constants = SimpleNamespace(HF_HUB_CACHE=str(hub), HF_HUB_OFFLINE=False)
    hf.snapshot_download = lambda repo, **kw: snapshots[repo]
    monkeypatch.setitem(sys.modules, "huggingface_hub", hf)

    def verify(path, revision, **kw):  # The pinned-hash check, slower than every load.
        time.sleep(0.2 if revision == runtime_v2.CLIP_REV else 0.6)
        log("hash:clip" if revision == runtime_v2.CLIP_REV else "hash:qwen")

    monkeypatch.setattr(production_worker, "_verify_hf_snapshot", verify)
    monkeypatch.setattr(production_worker, "prepare_runtime", lambda *a, **k: {"torch": "t"})

    def checked(path, expected):
        log("hash:yunet" if path.name == runtime_v2.YUNET_FILE else "hash:ocr")
        return str(path)

    monkeypatch.setattr(runtime_v2, "checked_file", checked)

    class Batch(dict):
        def to(self, device):
            return self

    class CLIPProcessor:
        @classmethod
        def from_pretrained(cls, *a, **k):
            log("load:clip")
            return cls()

        def __call__(self, **kw):
            return Batch()

    class CLIPModel:
        @classmethod
        def from_pretrained(cls, *a, **k):
            return cls()

        def eval(self):
            return self

        def to(self, device):
            return self

        def get_text_features(self, **kw):
            return "text-features"

    transformers = types.ModuleType("transformers")
    for name in ("AutoModelForImageTextToText", "AutoProcessor", "BitsAndBytesConfig"):
        setattr(transformers, name, type(name, (), {}))
    transformers.CLIPModel, transformers.CLIPProcessor = CLIPModel, CLIPProcessor
    monkeypatch.setitem(sys.modules, "transformers", transformers)
    rapidocr = types.ModuleType("rapidocr")
    rapidocr.RapidOCR = lambda params: log("load:ocr") or SimpleNamespace(params=params)
    monkeypatch.setitem(sys.modules, "rapidocr", rapidocr)
    cv2 = types.ModuleType("cv2")
    cv2.FaceDetectorYN = SimpleNamespace(create=lambda *a: log("load:yunet") or object())
    monkeypatch.setitem(sys.modules, "cv2", cv2)

    class OOM(Exception):
        pass

    torch = types.ModuleType("torch")
    torch.cuda = SimpleNamespace(is_available=lambda: True, device_count=lambda: 1, synchronize=lambda *a: None,
                                 OutOfMemoryError=OOM)

    class Mode:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    torch.inference_mode = Mode
    torch.nn = SimpleNamespace(functional=SimpleNamespace(normalize=lambda x, dim: x))
    monkeypatch.setitem(sys.modules, "torch", torch)

    def load_qwen(torch_module, device, adapter):
        log("load:qwen")  # Fast load: the hash (0.6 s) is still running.
        return SimpleNamespace(generate=lambda: log("use:qwen"))

    monkeypatch.setattr(setup, "_load_qwen", load_qwen)
    monkeypatch.setattr(setup, "load_helpers", runtime_v2.load_helpers)  # The real helper loader.
    config = SimpleNamespace(qwen_devices=(0,), allow_single_fallback=False, rapidocr_device="cpu",
                             yunet_device="cpu", clip_device="cpu", model_dir=str(tmp_path / "models"))
    return SimpleNamespace(log=log, config=config, work=tmp_path)


def test_every_model_passes_its_hash_before_it_can_touch_customer_data(fake_stack):
    log = fake_stack.log
    deps, runtime = setup.fast_load(fake_stack.work, {}, fake_stack.config, helper_cache=fake_stack.work / "h",
                                    timings={}, readers=2, staged=True)
    log("helpers_handed_to_engine")  # The engine (and with it every customer row) only now has CLIP/OCR/YuNet.
    for model in ("ocr", "yunet"):
        assert log.index(f"hash:{model}") < log.index(f"load:{model}") < log.index("helpers_handed_to_engine")
    assert log.index("hash:clip") < log.index("helpers_handed_to_engine")
    assert "hash:qwen" not in log.events  # Qwen is still being hashed...
    [deferred] = runtime.workers
    worker = deferred.ready(timeout=5)  # ...and is usable only once its hash passed.
    worker.generate()
    assert log.index("load:qwen") < log.index("hash:qwen") < log.index("use:qwen")


def test_a_qwen_hash_mismatch_makes_qwen_unusable(fake_stack, monkeypatch):
    def bad(path, revision, **kw):
        if revision == runtime_v2.QWEN_REV:
            raise ValueError("Model artifact checksum mismatch")
        fake_stack.log("hash:clip")

    monkeypatch.setattr(production_worker, "_verify_hf_snapshot", bad)
    _, runtime = setup.fast_load(fake_stack.work, {}, fake_stack.config, helper_cache=fake_stack.work / "h",
                                 timings={}, readers=2, staged=True)
    with pytest.raises(ValueError, match="checksum mismatch"):
        runtime.workers[0].ready(timeout=5)


def test_a_clip_hash_mismatch_never_hands_the_helpers_to_the_engine(fake_stack, monkeypatch):
    def bad(path, revision, **kw):
        raise ValueError("Model artifact checksum mismatch")

    monkeypatch.setattr(production_worker, "_verify_hf_snapshot", bad)
    with pytest.raises(ValueError, match="checksum mismatch"):
        setup.fast_load(fake_stack.work, {}, fake_stack.config, helper_cache=fake_stack.work / "h",
                        timings={}, readers=2, staged=True)


def test_load_helpers_hashes_each_file_before_building_its_model():
    source = inspect.getsource(runtime_v2.load_helpers)
    assert source.index("checked_file(root / name, sha)") < source.index("RapidOCR(params=ocr_params)")
    assert source.index("checked_file(root / YUNET_FILE, YUNET_SHA)") < source.index("cv2.FaceDetectorYN.create")
