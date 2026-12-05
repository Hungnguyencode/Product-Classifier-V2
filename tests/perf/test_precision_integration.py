"""Opt-in precision / GPU / kernel integration: defaults unchanged, non-default precision forks the signature,
the loaded weights must match the claimed precision, and the Modal entry only accepts validated choices."""

import subprocess
import sys
import types
from pathlib import Path

import pytest

from product_classifier.engine_v2 import ClassificationEngine
from product_classifier.fast_v2 import engine as fast_engine
from product_classifier.fast_v2 import FastClassificationEngine, FastConfig
from product_classifier.runtime_v2 import Runtime, load_runtime

from .fakes import FakeQwen, helpers, media, row

ROOT = Path(__file__).resolve().parents[2]


def test_precision_keeps_the_client_verified_signature_and_is_recorded(tmp_path):
    # inspect_checkpoint (client) requires the frozen signature: a forked one would make every result unimportable.
    frozen = ClassificationEngine(tmp_path, load_row=media).signature
    assert FastClassificationEngine(tmp_path, load_row=media).signature == frozen
    bf16 = FastClassificationEngine(tmp_path, load_row=media, fast=FastConfig(precision="bf16"))
    assert bf16.signature == frozen and bf16.engine_record["qwen_precision"] == "bf16"
    assert FastClassificationEngine(tmp_path, load_row=media).engine_record["qwen_precision"] == "nf4"
    with pytest.raises(ValueError):
        FastConfig(precision="int8")
    assert FastConfig.from_env({}).precision == "nf4"
    assert FastConfig.from_env({"PC_FAST_PRECISION": "bf16"}).precision == "bf16"


class Model:
    def __init__(self, dtype=None, four_bit=False):
        self.dtype, self.is_loaded_in_4bit = dtype, four_bit


def test_model_precision_reads_the_loaded_weights():
    worker = types.SimpleNamespace
    assert fast_engine.model_precision(worker(model=Model(four_bit=True))) == "nf4"
    assert fast_engine.model_precision(worker(model=Model("torch.bfloat16"))) == "bf16"
    assert fast_engine.model_precision(worker(model=Model("torch.float16"))) == "fp16"
    assert fast_engine.model_precision(worker()) is None  # Fakes and other adapters are not judged.


def test_a_claimed_precision_that_was_not_loaded_is_refused(tmp_path):
    qwen = FakeQwen(batched=True)
    qwen.model = Model(four_bit=True)
    runtime = Runtime((qwen,), helpers(), (0,))
    engine = FastClassificationEngine(tmp_path, load_row=media, runtime_factory=lambda _c: runtime,
                                      fast=FastConfig(precision="bf16"))
    with pytest.raises(RuntimeError, match="precision"):
        engine._prepare()
    ok = FastClassificationEngine(tmp_path, load_row=media, runtime_factory=lambda _c: runtime)
    assert ok._prepare().workers == (qwen,)


def test_make_engine_loads_the_requested_precision_when_using_the_default_factory(tmp_path):
    engine = fast_engine.make_engine(tmp_path, load_row=media, kind="fast", fast=FastConfig(precision="bf16"))
    assert engine.runtime_factory is not load_runtime and engine.runtime_factory.keywords == {"precision": "bf16"}
    custom = lambda _c: None
    kept = fast_engine.make_engine(tmp_path, load_row=media, kind="fast", runtime_factory=custom,
                                   fast=FastConfig(precision="bf16"))
    assert kept.runtime_factory is custom
    default = fast_engine.make_engine(tmp_path, load_row=media, kind="fast")
    assert default.runtime_factory is load_runtime


def _entry_env(**env):
    code = ("import json, product_classifier.modal_app_entry as e; "
            "print(json.dumps({'gpu': e.GPU, 'env': e._FAST_ENV, 'image_env': e.FAST_IMAGE_ENV}))")
    base = {k: v for k, v in __import__("os").environ.items()
            if not k.startswith(("PC_ENGINE", "PC_FAST", "PC_MODAL_GPU", "PC_RECOVERY"))}
    return subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=dict(base, PYTHONPATH="src", **env),
                          capture_output=True, text=True, timeout=120)


def test_modal_entry_defaults_and_validated_opt_ins():
    import json

    def gpu_env(run):
        out = json.loads(run.stdout)
        return {"gpu": out["gpu"], "env": out["env"]}

    default = _entry_env()
    assert default.returncode == 0, default.stderr[-800:]
    assert gpu_env(default) == {"gpu": "T4", "env": {}}
    ignored = _entry_env(PC_MODAL_GPU="L4", PC_FAST_PRECISION="bf16")  # Without PC_ENGINE=fast: nothing changes.
    assert gpu_env(ignored) == {"gpu": "T4", "env": {}}
    chosen = _entry_env(PC_ENGINE="fast", PC_MODAL_GPU="L4", PC_FAST_PRECISION="bf16", PC_FAST_KERNELS="fla")
    assert gpu_env(chosen) == {"gpu": "L4", "env": {"PC_MODAL_GPU": "L4", "PC_FAST_PRECISION": "bf16",
                                                               "PC_FAST_KERNELS": "fla"}}
    junk = _entry_env(PC_ENGINE="fast", PC_MODAL_GPU="H100", PC_FAST_KERNELS="anything")
    assert gpu_env(junk) == {"gpu": "T4", "env": {}}
    refused = _entry_env(PC_ENGINE="fast", PC_FAST_PRECISION="bf16")
    assert refused.returncode != 0 and "requires PC_MODAL_GPU=L4" in refused.stderr


def test_fla_layer_is_hash_pinned_and_only_added_on_request():
    source = (ROOT / "src/product_classifier/modal_app_entry.py").read_text(encoding="utf-8")
    assert source.count("--hash=sha256:") == 3 and "--require-hashes" in source and "--no-deps" in source
    assert 'if _FAST_ENV.get("PC_FAST_KERNELS") == "fla":' in source


def test_fast_worker_modules_are_part_of_the_modal_fingerprint(monkeypatch, tmp_path):
    from product_classifier import production

    before = production.worker_compatibility_sha256()
    source = Path(production.__file__).parent
    original = Path.read_text

    def patched(self, *args, **kwargs):
        text = original(self, *args, **kwargs)
        return text + "\n# changed" if self == source / "fast_v2/precision.py" else text

    monkeypatch.setattr(Path, "read_text", patched)
    assert production.worker_compatibility_sha256() != before


def _finish(engine, job):
    import time
    while engine.status(job)["state"] in ("STARTING", "RUNNING"):
        time.sleep(0.01)


def test_a_job_never_resumes_under_a_different_precision(tmp_path):
    def make(precision):
        return FastClassificationEngine(tmp_path, load_row=media, fast=FastConfig(precision=precision),
                                        runtime_factory=lambda _c: Runtime((FakeQwen(batched=True),), helpers(), (0,)))
    nf4 = make("nf4")
    job = nf4.start([row(f"fix {i}") for i in range(6)], max_rows=2)
    _finish(nf4, job)
    with pytest.raises(ValueError, match="precision"):
        make("bf16").resume(job)
    nf4.resume(job)  # Same precision: allowed, as before.
    _finish(nf4, job)
    assert nf4.status(job)["state"] in ("COMPLETED", "INTERRUPTED")


def test_desktop_fast_settings_reach_the_worker_image():
    import json

    default = json.loads(_entry_env().stdout)
    assert default["image_env"] == {}  # Original V2: the image environment is unchanged.
    ignored = json.loads(_entry_env(PC_FAST_THREADS="24", PC_FAST_MEDIA_WORKERS="12").stdout)
    assert ignored["image_env"] == {}  # Without PC_ENGINE=fast nothing is forwarded.
    chosen = _entry_env(PC_ENGINE="fast", PC_FAST_BATCH="12", PC_FAST_THREADS="24", PC_FAST_MEDIA_WORKERS="12",
                        PC_FAST_HOST_LIMIT="4", PC_MODAL_GPU="L4", PC_FAST_PRECISION="bf16", PC_FAST_KERNELS="fla")
    assert chosen.returncode == 0, chosen.stderr[-800:]
    assert json.loads(chosen.stdout)["image_env"] == {
        "PC_ENGINE": "fast", "PC_FAST_BATCH": "12", "PC_FAST_THREADS": "24", "PC_FAST_MEDIA_WORKERS": "12",
        "PC_FAST_HOST_LIMIT": "4", "PC_MODAL_GPU": "L4", "PC_FAST_PRECISION": "bf16", "PC_FAST_KERNELS": "fla"}
    junk = json.loads(_entry_env(PC_ENGINE="fast", PC_FAST_THREADS="999", PC_FAST_BATCH="x").stdout)
    assert junk["image_env"] == {"PC_ENGINE": "fast"}  # Out-of-range values are dropped, never passed through.


def test_v15_options_reach_the_image_only_when_valid():
    import json

    chosen = _entry_env(PC_ENGINE="fast", PC_MODAL_GPU="L4", PC_FAST_PRECISION="bf16", PC_FAST_KERNELS="fla",
                        PC_FAST_TRITON_CACHE="1", PC_FAST_CARRY="0", PC_FAST_LARGE_DOWNLOADS="4")
    assert chosen.returncode == 0, chosen.stderr[-800:]
    env = json.loads(chosen.stdout)["image_env"]
    assert env["PC_FAST_TRITON_CACHE"] == "1" and env["PC_FAST_CARRY"] == "0" and env["PC_FAST_LARGE_DOWNLOADS"] == "4"
    junk = json.loads(_entry_env(PC_ENGINE="fast", PC_FAST_CARRY="yes", PC_FAST_LARGE_DOWNLOADS="99").stdout)
    assert junk["image_env"] == {"PC_ENGINE": "fast"}
    # The cache only holds fla kernels: asking for it without fla is refused at "Cập nhật AI" time.
    refused = _entry_env(PC_ENGINE="fast", PC_FAST_TRITON_CACHE="1")
    assert refused.returncode != 0 and "PC_FAST_TRITON_CACHE=1 requires PC_FAST_KERNELS=fla" in refused.stderr


def test_section15_recovery_options_reach_the_image_only_when_valid():
    import json

    chosen = _entry_env(PC_ENGINE="fast", PC_RECOVERY_POLICY="adaptive", PC_FAST_REUSE_MB="256")
    assert chosen.returncode == 0, chosen.stderr[-800:]
    env = json.loads(chosen.stdout)["image_env"]
    assert env["PC_RECOVERY_POLICY"] == "adaptive" and env["PC_FAST_REUSE_MB"] == "256"
    junk = json.loads(_entry_env(PC_ENGINE="fast", PC_RECOVERY_POLICY="skip-all", PC_FAST_REUSE_MB="4096").stdout)
    assert junk["image_env"] == {"PC_ENGINE": "fast"}  # Unknown policy / unbounded reuse never reach the worker.
    frozen = json.loads(_entry_env(PC_RECOVERY_POLICY="adaptive", PC_FAST_REUSE_MB="256").stdout)
    assert frozen["image_env"] == {}  # Without PC_ENGINE=fast the image stays the frozen V2 image.
