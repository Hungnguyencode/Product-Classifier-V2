"""RC.28: warm reuse reworked at the root (fast_v2/warm.py).

Staging GPU, deployment 4 (PC_FAST_WARM_REUSE=1, 120 s scaledown): no warm call reused its models, every warm call
loaded a second Qwen while the first stayed referenced, and the third warm call failed 21/21 (QWEN_ERROR) while the job
still reported COMPLETED. The earlier unit test passed a constant ``config="cfg"``, so it could not see that the real
key contained the per-call temporary model directory.
"""
from __future__ import annotations

import gc
import json
import weakref
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from product_classifier import modal_background, production_worker, runtime_v2
from product_classifier.fast_v2 import warm
from product_classifier.production import ProductionBackend
from product_classifier.production_artifacts import engine_config
from product_classifier.runtime_v2 import Runtime
from tests.parity.test_modal_background import background  # noqa: F401  (pytest fixture)

GIB = 1 << 30


class Tensor:
    """numpy-backed stand-in for the few torch.Tensor methods the checksum uses."""

    def __init__(self, array):
        self.a = array

    shape = property(lambda self: self.a.shape)
    dtype = property(lambda self: str(self.a.dtype))

    def detach(self):
        return self

    def numel(self):
        return self.a.size

    def contiguous(self):
        return Tensor(np.ascontiguousarray(self.a))

    def reshape(self, *shape):
        return Tensor(self.a.reshape(*shape))

    def view(self, dtype):
        return Tensor(self.a.view(dtype))

    def __getitem__(self, item):
        return Tensor(self.a[item])

    def sum(self, *, dtype):
        return int(self.a.sum(dtype=dtype))


class Module:
    def __init__(self, seed=0, size=1000):
        rng = np.random.default_rng(seed)
        self.weight = rng.standard_normal(size).astype(np.float32)
        self.scale = np.ones(3, dtype=np.float16)  # 6 bytes: checksummed byte-wise, not as int32 words.

    def named_parameters(self):
        return [("weight", Tensor(self.weight))]

    def named_buffers(self):
        return [("scale", Tensor(self.scale))]


class Cuda:
    def __init__(self, held=0):
        self.held, self.broken, self.emptied = held, False, 0

    def is_available(self):
        return True

    def is_initialized(self):
        return True

    def synchronize(self, *args):
        if self.broken:
            raise RuntimeError("CUDA error: an illegal memory access was encountered")

    def memory_allocated(self):
        return self.held

    def empty_cache(self):
        self.emptied += 1


def fake_torch(held=0):
    return SimpleNamespace(uint8=np.uint8, int32=np.int32, int64=np.int64, cuda=Cuda(held))


def runtime(seed=0):
    worker = SimpleNamespace(model=Module(seed))
    clip = SimpleNamespace(model=Module(seed + 100, 64))
    return Runtime((worker,), (SimpleNamespace(), SimpleNamespace(), clip), (0,))


def job(**changes):
    return dict({"bundle_sha256": "b" * 64, "qwen_devices": [0], "input_sha256": "i" * 64}, **changes)


@pytest.fixture
def container(monkeypatch):
    """One fresh 'container': empty warm state, fake torch, recorded retirements."""
    monkeypatch.setattr(warm, "STATE", {})
    torch = fake_torch()
    monkeypatch.setattr(warm, "_torch", lambda: torch)
    retired = []
    monkeypatch.setattr(warm, "retire", lambda: retired.append(1) or True)
    monkeypatch.setenv("PC_ENGINE", "fast")
    monkeypatch.setenv("PC_FAST_WARM_REUSE", "1")
    return SimpleNamespace(torch=torch, retired=retired)


def test_the_key_no_longer_contains_the_per_call_directory(tmp_path, monkeypatch):
    first, second = engine_config(job(), tmp_path / "a" / "models"), engine_config(job(), tmp_path / "b" / "models")
    assert repr(first.runtime) != repr(second.runtime)  # The root cause: the former key used this repr.
    env = {"PC_ENGINE": "fast", "PC_FAST_BATCH": "12"}
    key = warm.runtime_key(job(), env)
    # Another job, attempt or input reuses the same models; the key carries no path, row or input digest.
    assert warm.runtime_key(job(input_sha256="j" * 64, attempt=2), env) == key
    assert str(tmp_path) not in key and len(key) == 64
    assert warm.runtime_key(job(bundle_sha256="c" * 64), env) != key  # Other worker code.
    assert warm.runtime_key(job(qwen_devices=[1]), env) != key  # Other device layout.
    assert warm.runtime_key(job(), dict(env, PC_FAST_BATCH="8")) != key  # Other configuration.
    assert warm.runtime_key(job(), dict(env, OTHER="x")) == key  # Only PC_* variables configure the worker.
    monkeypatch.setitem(runtime_v2.MODEL_REVISIONS, "qwen", "0" * 40)
    assert warm.runtime_key(job(), env) != key  # Other pinned weights.


def test_a_fresh_container_never_imports_torch_and_loads_cold(monkeypatch):
    monkeypatch.setattr(warm, "STATE", {})
    monkeypatch.setattr(warm, "_torch", lambda: None)
    assert warm.begin_call("k") == "cold" and not warm.granted("k")


def test_reuse_is_granted_only_for_the_verified_resident_runtime(container, capsys):
    loaded = runtime()
    container.torch.cuda.held = 9 * GIB
    assert warm.keep("k", {"torch": "t"}, loaded) is True
    assert not warm.granted("k")  # Kept, but not yet verified for a call.
    assert warm.begin_call("k") == "reuse" and warm.granted("k") and warm.STATE["runtime"] is loaded
    assert not warm.granted("other")
    log = capsys.readouterr().out
    assert '"action": "keep"' in log and '"action": "reuse"' in log and '"allocated_mb": 9216.0' in log
    assert warm.begin_call("k") == "reuse"  # Every call is checked again.


def test_a_changed_weight_is_never_reused(container, capsys):
    loaded = runtime()
    warm.keep("k", {}, loaded)
    loaded.workers[0].model.weight[17] += 1e-3  # One element of one tensor.
    assert warm.begin_call("k") == "cold" and warm.STATE == {}
    assert '"reason": "weights_changed"' in capsys.readouterr().out
    warm.keep("k", {}, loaded)
    loaded.helpers[2].model.scale[0] = 2  # CLIP is covered too, including tensors that are not int32-aligned.
    assert warm.begin_call("k") == "cold"


def test_an_unverifiable_runtime_is_not_kept(container, capsys):
    assert warm.keep("k", {}, Runtime((SimpleNamespace(),), (), (0,))) is False and warm.STATE == {}
    assert '"action": "not_kept"' in capsys.readouterr().out
    warm.keep("k", {}, runtime())
    warm.STATE["runtime"] = Runtime((SimpleNamespace(ready=lambda: (_ for _ in ()).throw(OSError())),), (), (0,))
    assert warm.begin_call("k") == "cold"  # A check that cannot run never grants reuse.


def test_another_key_releases_the_resident_runtime_before_anything_loads(container, capsys):
    loaded = runtime()
    alive = weakref.ref(loaded.workers[0].model)
    warm.keep("k", {}, loaded)
    del loaded
    assert warm.begin_call("k2") == "cold" and warm.STATE == {}
    gc.collect()
    assert alive() is None  # Freed before the caller loads the new runtime: never two copies.
    assert container.torch.cuda.emptied >= 1
    out = capsys.readouterr().out
    assert '"reason": "key_changed"' in out and '"action": "release"' in out


def test_gpu_memory_still_held_after_a_release_retires_the_container(container):
    warm.keep("k", {}, runtime())
    container.torch.cuda.held = 9 * GIB  # The release frees nothing: a leaked copy.
    with pytest.raises(warm.WarmStateError, match="still held"):
        warm.begin_call("k2")
    assert container.retired == [1] and warm.STATE == {}


def test_more_memory_than_the_kept_runtime_is_not_reused(container, capsys):
    container.torch.cuda.held = 9 * GIB
    warm.keep("k", {}, runtime())
    container.torch.cuda.held = 18 * GIB  # A second copy appeared since the runtime was kept.
    with pytest.raises(warm.WarmStateError):
        warm.begin_call("k")
    assert '"reason": "gpu_memory_grew"' in capsys.readouterr().out and container.retired == [1]


def test_memory_released_after_a_failed_call_allows_a_cold_load(container):
    container.torch.cuda.held = 300 * 1024 * 1024  # Small allocations (kernels, workspaces) are tolerated.
    assert warm.begin_call("k") == "cold" and container.retired == []


def test_a_broken_cuda_context_retires_the_container(container):
    warm.keep("k", {}, runtime())
    container.torch.cuda.broken = True
    with pytest.raises(warm.WarmStateError, match="CUDA context unusable"):
        warm.begin_call("k")
    assert container.retired == [1]


class Volume:
    def __init__(self, error=None):
        self.reloads, self.error = 0, error

    def reload(self):
        self.reloads += 1
        if self.error:
            raise self.error


def test_models_volume_reload_rules(container, monkeypatch, capsys):
    volume = Volume()
    monkeypatch.delenv("PC_FAST_WARM_REUSE")
    calls = []
    monkeypatch.setattr(warm, "begin_call", lambda key: calls.append(key) or "reuse")
    modal_background._reload_models(volume, job())
    assert volume.reloads == 1 and calls == []  # Warm reuse off: exactly the released behaviour.
    monkeypatch.setenv("PC_FAST_WARM_REUSE", "1")
    modal_background._reload_models(volume, job())
    assert volume.reloads == 1 and calls == [warm.runtime_key(job())]  # Reused: its weights are not read again.
    assert '"models_reload": "skipped_reuse"' in capsys.readouterr().out
    monkeypatch.setattr(warm, "begin_call", lambda key: "cold")
    modal_background._reload_models(volume, job())
    assert volume.reloads == 2  # Cold: strict reload after the release.
    refused = Volume(RuntimeError("there are open files preventing the operation"))
    with pytest.raises(RuntimeError, match="open files"):
        modal_background._reload_models(refused, job())
    assert container.retired == [1]  # Modal's retry then runs on a fresh container.
    monkeypatch.delenv("PC_FAST_WARM_REUSE")
    with pytest.raises(RuntimeError):
        modal_background._reload_models(refused, job())
    assert container.retired == [1]  # Unchanged without warm reuse.


def _stub(tmp_path, name):
    return SimpleNamespace(should_stop=lambda: False, runtime=None, job=job(), state={}, work=tmp_path / name,
                           cache=tmp_path / "volume", triton=None, warm_key=None)


def _real_loaders(monkeypatch):
    monkeypatch.setattr(modal_background, "prepare_runtime", production_worker.prepare_runtime)
    monkeypatch.setattr(modal_background, "load_runtime", runtime_v2.load_runtime)


def test_load_parts_reuses_only_a_granted_runtime_and_never_loads_beside_one(container, tmp_path, monkeypatch):
    from product_classifier.fast_v2 import setup, triton_cache

    _real_loaders(monkeypatch)
    monkeypatch.delenv("PC_FAST_EARLY_FEATURES", raising=False)
    locals_seen, loads = [], []
    monkeypatch.setattr(triton_cache.TritonCache, "from_env",
                        classmethod(lambda cls, store, local, **kw: locals_seen.append(Path(local))))

    def fast_load(*args, **kwargs):
        loads.append(dict(warm.STATE))
        return {"torch": "t", "packages": {}}, runtime(len(loads))

    monkeypatch.setattr(setup, "fast_load", fast_load)
    key = warm.runtime_key(job())
    warm.keep(key, {"torch": "t", "packages": {}}, runtime())  # Kept by an earlier call, not granted for this one.
    first = _stub(tmp_path, "a")
    modal_background.Run.load_models(first, config=None)
    assert loads == [{}]  # The kept runtime was dropped before the load: never two copies.
    assert locals_seen == [warm.triton_dir(fresh=False)]  # Container-scoped compiled kernels, not per call.
    warm.keep(key, first.deps, first.runtime)
    assert warm.begin_call(key) == "reuse"
    second = _stub(tmp_path, "b")
    assert modal_background.Run.load_models(second, config=None) is first.runtime and len(loads) == 1
    resumed = _stub(tmp_path, "c")
    resumed.job = job(resume_runtime={"torch": "other", "packages": {}})
    with pytest.raises(RuntimeError, match="same runtime versions"):
        modal_background.Run.load_models(resumed, config=None)


def test_without_the_option_nothing_is_kept_or_reused(tmp_path, monkeypatch):
    from product_classifier.fast_v2 import setup

    _real_loaders(monkeypatch)
    monkeypatch.setattr(warm, "STATE", {})
    monkeypatch.setenv("PC_ENGINE", "fast")
    monkeypatch.delenv("PC_FAST_WARM_REUSE", raising=False)
    monkeypatch.setattr(setup, "fast_load", lambda *a, **k: ({"torch": "t", "packages": {}}, runtime()))
    stub = _stub(tmp_path, "a")
    modal_background.Run.load_models(stub, config=None)
    assert stub.warm_key is None and warm.STATE == {}


def _warm_background(b, monkeypatch, container):
    """The released fast engine on the background fixture, with real loader identities and a counted fake load."""
    from product_classifier.fast_v2 import setup

    _real_loaders(monkeypatch)
    for name in ("PC_FAST_EARLY_FEATURES", "PC_FAST_TRITON_CACHE", "PC_FAST_PARALLEL_SCOPE"):
        monkeypatch.delenv(name, raising=False)
    loads = []

    def fast_load(work, attempt, config, **kwargs):
        previous = loads[-1]() if loads else None
        loaded = b.sdk.engine.runtime(config.runtime if hasattr(config, "runtime") else config)
        for slot, worker in enumerate(loaded.workers):
            worker.model = Module(len(loads) * 10 + slot)
        loads.append(weakref.ref(loaded))
        loads_alive.append(previous is not None)
        return {"torch": "fixture", "packages": {}}, loaded

    loads_alive = []
    monkeypatch.setattr(setup, "fast_load", fast_load)
    return loads, loads_alive


def _run_job(b, root, rows):
    backend = ProductionBackend(root, b.backend.admin, transport=b.transport)
    backend.prepare_rows(rows)
    submitted = backend.submit()
    assert b.execute(b.sdk.calls[submitted["modal_call_id"]]) == {"status": "OUTPUT_READY"}
    assert backend.poll()["state"] == "OUTPUT_READY"
    assert backend.fetch_results()["state"] == "COMPLETED"
    return backend.results()


def test_two_jobs_share_one_load_and_classify_every_row_again(background, container, monkeypatch, tmp_path,
                                                               capsys):  # noqa: F811
    b = background
    loads, loads_alive = _warm_background(b, monkeypatch, container)
    first = _run_job(b, tmp_path / "job1", b.rows)
    classified = len(b.sdk.engine.classified)
    assert len(loads) == 1 and warm.STATE["key"] and classified
    second = _run_job(b, tmp_path / "job2", b.rows)
    assert len(loads) == 1  # Reused: no second Qwen, no second CLIP.
    # No classification result, row, media or feature cache came from the first job: every row ran again.
    assert len(b.sdk.engine.classified) == 2 * classified
    assert second == first  # Same rows, same models: identical results.
    out = capsys.readouterr().out
    assert out.count('"models_reload": "skipped_reuse"') == 1 and out.count('"warm_reuse": 1.0') == 1


def test_a_configuration_change_releases_before_loading_and_a_failure_keeps_nothing(
        background, container, monkeypatch, tmp_path):  # noqa: F811
    b = background
    loads, loads_alive = _warm_background(b, monkeypatch, container)
    _run_job(b, tmp_path / "job1", b.rows)
    monkeypatch.setenv("PC_FAST_BATCH", "8")  # Another key in the same container.
    _run_job(b, tmp_path / "job2", b.rows)
    assert len(loads) == 2 and loads_alive == [False, False]  # The first runtime was gone before the second load.
    run = modal_background.Run.run

    def failing(self):
        run(self)
        raise RuntimeError("cuda")

    monkeypatch.setattr(modal_background.Run, "run", failing)
    backend = ProductionBackend(tmp_path / "job3", b.backend.admin, transport=b.transport)
    backend.prepare_rows(b.rows)
    submitted = backend.submit()
    with pytest.raises(RuntimeError):
        b.execute(b.sdk.calls[submitted["modal_call_id"]])
    assert warm.STATE == {}  # Never kept from a failed call.


def test_the_warm_module_is_part_of_the_worker_fingerprint():
    from product_classifier import production

    source = Path(production.__file__).read_text(encoding="utf-8")
    assert '"fast_v2/warm"' in source
    assert "warm.drop()" in Path(modal_background.__file__).read_text(encoding="utf-8")
    assert json.loads(json.dumps(warm.runtime_key(job())))  # Serializable, no object identity.


def test_weights_checksum_on_real_torch_tensors():
    """bf16 / fp32 / uint8 (NF4 storage) / odd byte counts, chunked sums and single-element changes (CPU torch)."""
    torch = pytest.importorskip("torch")

    class Model(torch.nn.Module):
        def __init__(self):
            super().__init__()
            self.a = torch.nn.Linear(33, 7).to(torch.bfloat16)
            self.b = torch.nn.Parameter(torch.randn(5, 3))
            self.q = torch.nn.Parameter(torch.randint(0, 255, (11,), dtype=torch.uint8), requires_grad=False)
            self.register_buffer("odd", torch.ones(3, dtype=torch.float16))

    model = Model()
    loaded = Runtime((SimpleNamespace(model=model),), (SimpleNamespace(model=Model()),), (0,))
    first = warm.weights_digest(loaded, torch)
    assert warm.weights_digest(loaded, torch) == first
    old_chunk = warm.CHUNK_WORDS
    try:
        warm.CHUNK_WORDS = 4  # Many chunks: same exact sum.
        assert warm.weights_digest(loaded, torch) == first
    finally:
        warm.CHUNK_WORDS = old_chunk
    with torch.no_grad():
        for tensor in (model.a.weight, model.b, model.q, model.odd):
            saved = tensor.clone()
            flat = tensor.view(-1)
            flat[0] = flat[0] + 1 if tensor.dtype != torch.uint8 else (flat[0] + 1) % 255
            assert warm.weights_digest(loaded, torch) != first, tensor.dtype
            tensor.copy_(saved)
    assert warm.weights_digest(loaded, torch) == first


def test_rc28_candidate_profiles_are_opt_in_and_leave_prewarm_and_cpu_off():
    from product_classifier import deploy_profiles as dp

    assert dp.RELEASE_PROFILE == "l4-v19"  # No release decision yet.
    assert dp.PROFILES["l4-v20-candidate"] == dict(dp.PROFILES["l4-v19"], PC_FAST_PARALLEL_SCOPE="1")
    assert dp.PROFILES["l4-v20-warm-candidate"] == dict(dp.PROFILES["l4-v20-candidate"], PC_FAST_WARM_REUSE="1",
                                                        PC_MODAL_WARM_SECONDS="120")
    for name in ("l4-v20-candidate", "l4-v20-warm-candidate"):
        assert "PC_FAST_PREWARM" not in dp.PROFILES[name] and "PC_MODAL_CPU" not in dp.PROFILES[name]
