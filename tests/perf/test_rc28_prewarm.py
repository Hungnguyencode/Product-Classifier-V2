"""RC.28 research: opt-in kernel prewarm (PC_FAST_PREWARM=1). Synthetic only: no weights, no customer data, never
fails the job, starts only after the Triton cache restore, joined (bounded) before Qwen is usable."""
from __future__ import annotations

import sys
import threading
import time
from concurrent.futures import Future
from types import SimpleNamespace

import pytest

from product_classifier import deploy_config
from product_classifier.fast_v2 import prewarm


class FakeTorch:
    bfloat16, float16 = "bf16", "fp16"

    class cuda:
        @staticmethod
        def is_available():
            return True

        @staticmethod
        def device_count():
            return 1


@pytest.fixture
def fake_torch(monkeypatch):
    monkeypatch.setitem(sys.modules, "torch", FakeTorch)
    monkeypatch.setitem(sys.modules, "transformers", SimpleNamespace(AutoModelForCausalLM=object))
    return FakeTorch


_SET = threading.Event()
_SET.set()


def _runtime():
    return SimpleNamespace(qwen_devices=(0,), allow_single_fallback=False)


def test_off_by_default_and_validated():
    assert prewarm.enabled({}) is False and prewarm.enabled({"PC_FAST_PREWARM": "1"}) is True
    with pytest.raises(ValueError):
        prewarm.enabled({"PC_FAST_PREWARM": "yes"})
    assert deploy_config.CHOICES["PC_FAST_PREWARM"] == ("0", "1")


def test_tiny_config_keeps_the_kernel_dimensions():
    text = SimpleNamespace(layer_types=["linear_attention"] * 3 + ["full_attention"], num_hidden_layers=4,
                           vocab_size=248320, intermediate_size=9216, linear_num_key_heads=16,
                           linear_num_value_heads=32, linear_key_head_dim=128, linear_value_head_dim=128,
                           hidden_size=2560, eos_token_id=248044, pad_token_id=None)
    tiny = prewarm.tiny_text_config(SimpleNamespace(text_config=text))
    assert tiny.layer_types == ["linear_attention", "full_attention"] and tiny.num_hidden_layers == 2
    assert (tiny.vocab_size, tiny.intermediate_size, tiny.eos_token_id) == (prewarm.VOCAB, prewarm.MLP, None)
    assert (tiny.linear_num_key_heads, tiny.linear_num_value_heads, tiny.linear_key_head_dim,
            tiny.linear_value_head_dim, tiny.hidden_size) == (16, 32, 128, 128, 2560)
    assert text.num_hidden_layers == 4 and text.vocab_size == 248320  # The pinned configuration is not touched.
    with pytest.raises(ValueError):
        prewarm.tiny_text_config(SimpleNamespace(layer_types=["full_attention"]))


def test_runs_only_after_the_triton_restore_and_counts_new_files(fake_torch, capsys):
    restoring, calls, files = Future(), [], iter([(10, 0), (24, 7)])
    warm = prewarm.start(restoring, _runtime(), "bf16", origin=time.perf_counter(), imported=_SET, counter=lambda: next(files),
                         load_config=lambda: "pinned", run_prewarm=lambda *args: calls.append(args))
    time.sleep(0.2)
    assert calls == []  # Still waiting for the restore.
    restoring.set_result(None)
    warm.join(5)
    assert calls == [(FakeTorch, "cuda:0", "bf16", "pinned")]
    line = capsys.readouterr().out
    assert line.startswith("PC_FAST_PREWARM") and '"status": "ok"' in line
    assert '"new_native_files": 7' in line and '"new_kernel_files": 14' in line and "_origin" not in line


@pytest.mark.parametrize("error", [RuntimeError("cuda failure /private/path"), MemoryError()])
def test_a_failure_is_a_status_and_never_raises(fake_torch, capsys, error):
    done = Future()
    done.set_result(None)

    def fail(*args):
        raise error

    prewarm.start(done, _runtime(), "bf16", origin=time.perf_counter(), imported=_SET, counter=lambda: None,
                  load_config=lambda: None, run_prewarm=fail).join(5)
    line = capsys.readouterr().out
    assert f'"status": "error_{type(error).__name__}"' in line and "private" not in line


def test_the_join_is_bounded(fake_torch, capsys):
    done, release = Future(), threading.Event()
    done.set_result(None)
    warm = prewarm.start(done, _runtime(), "fp16", origin=time.perf_counter(), imported=_SET, counter=lambda: None,
                         load_config=lambda: None, run_prewarm=lambda *args: release.wait(5))
    tick = time.perf_counter()
    warm.join(0.2)
    assert time.perf_counter() - tick < 2 and '"status": "join_TimeoutError"' in capsys.readouterr().out
    release.set()


def test_two_devices_skip(fake_torch, capsys, monkeypatch):
    monkeypatch.setattr(FakeTorch.cuda, "device_count", staticmethod(lambda: 2))
    done = Future()
    done.set_result(None)
    runtime = SimpleNamespace(qwen_devices=(0, 1), allow_single_fallback=False)
    prewarm.start(done, runtime, "bf16", origin=time.perf_counter(), imported=_SET, counter=lambda: None, load_config=lambda: None,
                  run_prewarm=lambda *args: pytest.fail("must not run")).join(5)
    assert '"status": "skipped_devices"' in capsys.readouterr().out


def test_the_tiny_decoder_generates_on_cpu():
    """Real transformers path (CPU, torch fallback kernels): config shrink, random init, left-padded generate."""
    torch = pytest.importorskip("torch")
    transformers = pytest.importorskip("transformers")
    from transformers.models.qwen3_5.configuration_qwen3_5 import Qwen3_5Config

    config = Qwen3_5Config(text_config={"hidden_size": 256, "num_attention_heads": 4, "num_key_value_heads": 2,
                                        "head_dim": 64, "linear_num_key_heads": 2, "linear_num_value_heads": 4,
                                        "linear_key_head_dim": 32, "linear_value_head_dim": 32,
                                        "num_hidden_layers": 8})
    assert transformers.__version__ == "5.20.2"
    prewarm.run(torch, "cpu", torch.float32, config)


def test_the_prewarm_module_is_part_of_the_worker_fingerprint(monkeypatch):
    from pathlib import Path

    from product_classifier import production

    before = production.worker_compatibility_sha256()
    source = Path(production.__file__).parent / "fast_v2" / "prewarm.py"
    original = Path.read_text

    def changed(path, *args, **kwargs):
        text = original(path, *args, **kwargs)
        return text + "\n# changed\n" if Path(path) == source else text

    monkeypatch.setattr(Path, "read_text", changed)
    assert production.worker_compatibility_sha256() != before


def test_waits_for_the_setup_imports_before_importing_transformers(fake_torch, capsys, monkeypatch):
    monkeypatch.setattr(prewarm, "IMPORT_WAIT_SECONDS", 0.2)
    done = Future()
    done.set_result(None)
    prewarm.start(done, _runtime(), "bf16", origin=time.perf_counter(), imported=threading.Event(),
                  counter=lambda: None, load_config=lambda: None,
                  run_prewarm=lambda *args: pytest.fail("must not run")).join(5)
    assert '"status": "skipped_imports"' in capsys.readouterr().out


def test_a_warm_container_survives_the_models_volume_reload_refusal(monkeypatch, capsys):
    """Modal refuses Volume.reload() while files are open; a warm runtime keeps the weights open."""
    from product_classifier import modal_background

    class Cache:
        def reload(self):
            raise RuntimeError("there are open files preventing the operation")

    monkeypatch.setattr(modal_background, "_WARM", {})
    with pytest.raises(RuntimeError):
        modal_background._reload_models(Cache())  # No warm runtime: unchanged behaviour.
    monkeypatch.setattr(modal_background, "_WARM", {"key": "k", "runtime": "R", "deps": {}})
    modal_background._reload_models(Cache())
    assert '"models_reload": "skipped_open_files"' in capsys.readouterr().out
    with pytest.raises(ValueError):
        modal_background._reload_models(SimpleNamespace(reload=lambda: (_ for _ in ()).throw(ValueError("x"))))
