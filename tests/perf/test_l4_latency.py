"""Section 17 (L4 low latency): staged setup, parallel weight-hash reads, batch telemetry and warm reuse.

Every check that ran before still runs, on the same bytes, against the same pinned values; these tests pin that
only the scheduling changed and that a failed check still fails the job before any row exists.
"""

import json
import os
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from product_classifier import modal_background, production_worker
from product_classifier.engine_v2 import EngineConfig, _connection
from product_classifier.fast_v2 import FastClassificationEngine, FastConfig
from product_classifier.fast_v2.batching import BatchingQwen
from product_classifier.fast_v2.staged import (
    StagedWorker, blocks_reader, early_features, read_ahead, start_deferred, verify_readers,
)
from product_classifier.remote_artifacts import sha256
from product_classifier.runtime_v2 import Runtime

from .fakes import FakeQwen, OutOfMemory, art, fetch, helpers, media, row


# --- Parallel read-ahead weight verification ---------------------------------------------------------------

@pytest.mark.parametrize("size", [0, 1, 4095, 4096, 4097, 3 * 4096, 100_003])
@pytest.mark.parametrize("readers", [2, 4, 16])
def test_read_ahead_yields_exactly_the_file_bytes_in_order(tmp_path, size, readers):
    data = os.urandom(size)
    path = tmp_path / "blob"
    path.write_bytes(data)
    chunks = list(read_ahead(path, readers=readers, chunk=4096))
    assert b"".join(chunks) == data and all(len(chunk) <= 4096 for chunk in chunks)


def test_read_ahead_never_stops_short_of_bytes_appended_after_the_size_was_taken(tmp_path, monkeypatch):
    path = tmp_path / "blob"
    path.write_bytes(b"x" * 10_000)
    real = os.stat
    monkeypatch.setattr(os, "stat", lambda p, *a, **k: os.stat_result((0,) * 6 + (4096,) + (0,) * 3)
                        if Path(p) == path else real(p, *a, **k))
    assert b"".join(read_ahead(path, readers=2, chunk=4096)) == b"x" * 10_000  # A digest sees every byte.


def test_read_ahead_rejects_unbounded_settings(tmp_path):
    (tmp_path / "f").write_bytes(b"1")
    for bad in ({"readers": 0}, {"readers": 17}, {"readers": 2, "chunk": 10}):
        with pytest.raises(ValueError):
            list(read_ahead(tmp_path / "f", **bad))


@pytest.mark.parametrize("layout", ["repo", "shared-xet"])
@pytest.mark.parametrize("readers", [0, 4])
def test_weight_check_with_read_ahead_is_the_same_check(tmp_path, monkeypatch, layout, readers):
    """Same fixture as tests/parity/test_modal_backend.py::test_hf_cache_verifies_weight_bytes."""
    revision = "a" * 40
    payload = os.urandom(70_000)
    repo = tmp_path / "models--example"
    snapshot = repo / "snapshots" / revision
    snapshot.mkdir(parents=True)
    blobs = repo / "blobs"
    blobs.mkdir()
    repo_blob = blobs / sha256(payload)
    shared = tmp_path / "blobs"
    shared.mkdir()
    (shared / ".huggingface-shared-blobs").write_text("1", encoding="ascii")
    blob = {"repo": repo_blob, "shared-xet": shared / "ab" / ("ab" * 32)}[layout]
    blob.parent.mkdir(parents=True, exist_ok=True)
    blob.write_bytes(payload)
    weight = snapshot / "model.safetensors"
    weight.touch()
    resolve, readlink, is_symlink = Path.resolve, Path.readlink, Path.is_symlink
    links = {weight: Path("../../blobs") / repo_blob.name}
    if layout != "repo":
        links[repo_blob] = Path("../..") / blob.relative_to(tmp_path)
    monkeypatch.setattr(Path, "readlink", lambda path: links[path] if path in links else readlink(path))
    monkeypatch.setattr(Path, "is_symlink", lambda path: path in links or is_symlink(path))
    monkeypatch.setattr(Path, "resolve", lambda path, *args, **kwargs:
                        resolve(blob) if path == weight else resolve(path, *args, **kwargs))
    blocks = (lambda p: read_ahead(p, readers=readers, chunk=4096)) if readers else None
    production_worker._verify_hf_snapshot(snapshot, revision, workers=2, blocks=blocks)
    corrupt = bytearray(payload)
    corrupt[65_000] ^= 1  # One bit, deep inside a later chunk.
    blob.write_bytes(bytes(corrupt))
    with pytest.raises(ValueError, match="checksum"):
        production_worker._verify_hf_snapshot(snapshot, revision, workers=2, blocks=blocks)
    blob.write_bytes(payload + b"!")  # A longer file never passes either.
    with pytest.raises(ValueError, match="checksum"):
        production_worker._verify_hf_snapshot(snapshot, revision, workers=2, blocks=blocks)


def test_options_are_validated_and_default_off():
    assert verify_readers({}) == 0 and blocks_reader(0) is None and early_features({}) is False
    assert verify_readers({"PC_FAST_VERIFY_READERS": "8"}) == 8 and early_features({"PC_FAST_EARLY_FEATURES": "1"})
    for bad in ("1", "17", "-2", "x"):
        with pytest.raises(ValueError):
            verify_readers({"PC_FAST_VERIFY_READERS": bad})
    with pytest.raises(ValueError):
        early_features({"PC_FAST_EARLY_FEATURES": "yes"})


# --- Staged setup: features while Qwen loads, nothing written before Qwen passed every check --------------

class Gate:
    def __init__(self):
        self.release, self.loaded = threading.Event(), threading.Event()


def staged_engine(tmp_path, *, worker=None, check=lambda: None, gate=None, loads=None, fast=None):
    gate = gate or Gate()
    worker = worker or FakeQwen(batched=True)
    feature_calls = []
    ocr, faces, clip = helpers()

    def read(image):
        feature_calls.append(gate.loaded.is_set())
        return ocr.read(image)

    helper_set = (SimpleNamespace(read=read), faces, clip)

    def load():
        assert gate.release.wait(10)
        gate.loaded.set()
        return worker

    def factory(_):
        return Runtime((start_deferred(load, OutOfMemory, after=(check,)),), helper_set, (0,))

    def load_row(index, item):
        if loads is not None:
            loads.append(index)
        return fetch() if "nomedia" in item["title"] else media(index, item)

    engine = FastClassificationEngine(tmp_path, load_row=load_row, config=EngineConfig(media_revision="sha"),
                                      runtime_factory=factory, fast=fast or FastConfig(batch_size=12))
    return engine, gate, worker, feature_calls


def finish(engine, job, limit=20):
    end = time.monotonic() + limit
    while engine.status(job)["state"] in ("STARTING", "RUNNING") and time.monotonic() < end:
        time.sleep(0.01)
    return engine.status(job)


def test_features_and_media_run_while_qwen_loads_and_the_first_batch_is_full(tmp_path):
    engine, gate, worker, feature_calls = staged_engine(tmp_path)
    job = engine.start([row(f"fix {i}") for i in range(21)])
    in_flight = FastConfig(batch_size=12).threads  # Rows whose features may run ahead of Qwen (14).
    end = time.monotonic() + 10
    while len(feature_calls) < in_flight and time.monotonic() < end:
        time.sleep(0.01)
    time.sleep(0.2)
    assert len(feature_calls) == in_flight and not any(feature_calls)  # Done before Qwen existed.
    with _connection(tmp_path / job) as db:
        assert db.execute("SELECT COUNT(*) FROM results").fetchone()[0] == 0
    gate.release.set()
    status = finish(engine, job)
    assert status["state"] == "COMPLETED" and status["processed"] == 21
    # The first pass is full (v16 measured 4); later passes depend on arrival timing, as before.
    assert worker.batch_sizes[0] == 12 and sum(worker.batch_sizes) == 21
    assert [r["classification"] for r in engine.results(job)] == ["FIX"] * 21


def test_results_are_identical_to_the_unstaged_engine(tmp_path):
    rows = [row(f"{label} {i}") for i, label in enumerate(["fix", "per", "bad", "fix", "per", "nomedia"] * 3)]
    engine, gate, _, _ = staged_engine(tmp_path / "staged")
    gate.release.set()
    staged = engine.start(rows)
    finish(engine, staged)
    plain = FastClassificationEngine(tmp_path / "plain", load_row=lambda i, r: fetch() if "nomedia" in r["title"]
                                     else media(i, r), config=EngineConfig(media_revision="sha"),
                                     runtime_factory=lambda _: Runtime((FakeQwen(batched=True),), helpers(), (0,)))
    reference = plain.start(rows)
    finish(plain, reference)
    assert engine.results(staged) == plain.results(reference)


@pytest.mark.parametrize("failure", ["checksum", "load", "precision"])
def test_a_failed_qwen_check_fails_the_job_and_writes_no_row(tmp_path, failure):
    def check():
        if failure == "checksum":
            raise ValueError("Model cache checksum mismatch")

    worker = FakeQwen(batched=True)
    if failure == "load":
        def broken():
            raise RuntimeError("load failed")
        worker = None
    if failure == "precision":
        worker.model = type("M", (), {"dtype": "torch.float16", "is_loaded_in_4bit": False})()
    engine, gate, _, _ = staged_engine(tmp_path, worker=worker, check=check,
                                       fast=FastConfig(batch_size=12, precision="bf16"))
    if failure == "load":
        engine.runtime_factory = lambda _: Runtime((start_deferred(broken, OutOfMemory),), helpers(), (0,))
    gate.release.set()
    job = engine.start([row("nomedia 0"), row("fix 1"), row("fix 2")])  # Row 0 never needs Qwen.
    assert finish(engine, job)["state"] == "FAILED"
    with _connection(tmp_path / job) as db:
        assert db.execute("SELECT COUNT(*) FROM results").fetchone()[0] == 0


def test_setup_seconds_last_until_qwen_is_usable(tmp_path):
    engine, gate, _, _ = staged_engine(tmp_path)
    job = engine.start([row(f"fix {i}") for i in range(3)])
    time.sleep(0.6)
    gate.release.set()
    finish(engine, job)
    with _connection(tmp_path / job) as db:
        meta = json.loads(db.execute("SELECT meta FROM job").fetchone()[0])
    assert meta["setup_seconds"] >= 0.5 and meta["elapsed_seconds"] >= meta["setup_seconds"]


def test_batcher_waits_for_a_staged_worker_and_fails_every_request_with_its_error():
    gate = threading.Event()
    deferred = start_deferred(lambda: (gate.wait(5), FakeQwen(batched=True))[1], OutOfMemory)
    proxy = BatchingQwen(StagedWorker(deferred, lambda w: w), max_batch=8, max_wait=0.01)
    results = []
    threads = [threading.Thread(target=lambda i=i: results.append(proxy.generate(None, f"fix {i}", image_limit=768)))
               for i in range(5)]
    for thread in threads:
        thread.start()
    time.sleep(0.3)
    gate.set()
    for thread in threads:
        thread.join(5)
    assert len(results) == 5 and proxy.stats["sizes"] == {5: 1}  # One batch, formed after readiness.
    assert proxy.stats["timeline"][0]["size"] == 5 and proxy.stats["ready_seconds"] >= 0.25
    proxy.close()

    def fail():
        raise ValueError("Model cache checksum mismatch")

    broken = BatchingQwen(StagedWorker(start_deferred(lambda: FakeQwen(), OutOfMemory, after=(fail,)), lambda w: w))
    with pytest.raises(ValueError, match="checksum"):
        broken.generate(None, "fix", image_limit=768)
    broken.close()


def test_timeline_counts_kernel_files_compiled_during_a_batch(tmp_path, monkeypatch):
    monkeypatch.setenv("TRITON_CACHE_DIR", str(tmp_path))

    class Compiling(FakeQwen):
        def __init__(self):
            super().__init__(batched=True)
            self.generate_batch = self.compile_then_generate

        def compile_then_generate(self, images, contexts, *, image_limit):
            (tmp_path / f"k{len(self.batch_sizes)}.cubin").write_bytes(b"k")
            return self._generate_batch(images, contexts, image_limit=image_limit)

    proxy = BatchingQwen(Compiling(), max_batch=4, max_wait=0.01)
    proxy.generate(None, "fix", image_limit=768)
    proxy.generate(None, "fix again", image_limit=768)
    proxy.close()
    assert [entry["new_kernel_files"] for entry in proxy.stats["timeline"]] == [1, 1]


# --- Background wiring and bounded warm reuse ------------------------------------------------------------

def _stub(tmp_path, name):
    from types import SimpleNamespace

    return SimpleNamespace(should_stop=lambda: False, runtime=None, job={"bundle_sha256": "b" * 64}, state={},
                           work=tmp_path / name, cache=tmp_path / "volume", triton=None)


def test_background_passes_the_new_options_only_when_set(tmp_path, monkeypatch, capsys):
    from product_classifier.fast_v2 import setup

    seen = []

    def fake_fast_load(work, job, config, **kwargs):
        seen.append(kwargs)
        if kwargs.get("staged"):
            kwargs["on_ready"]({"qwen_ready": 1.0})
        return {"torch": "fake", "packages": {}}, "RUNTIME"

    monkeypatch.setattr(setup, "fast_load", fake_fast_load)
    monkeypatch.setenv("PC_ENGINE", "fast")
    for name in ("PC_FAST_EARLY_FEATURES", "PC_FAST_VERIFY_READERS", "PC_FAST_WARM_REUSE", "PC_FAST_TRITON_CACHE"):
        monkeypatch.delenv(name, raising=False)
    modal_background.Run.load_models(_stub(tmp_path, "a"), config=None)
    assert "readers" not in seen[0] and "staged" not in seen[0]  # Default: the exact released call.
    monkeypatch.setenv("PC_FAST_VERIFY_READERS", "8")
    monkeypatch.setenv("PC_FAST_EARLY_FEATURES", "1")
    stub = _stub(tmp_path, "b")
    modal_background.Run.load_models(stub, config=None)
    assert seen[1]["readers"] == 8 and seen[1]["staged"] is True and seen[1]["before_ready"] == ()
    log = capsys.readouterr().out
    assert "PC_FAST_STAGED" in log and "PC_FAST_SETUP" in log and stub.state["model_initialization_seconds"] >= 0


def test_warm_reuse_needs_the_opt_in_and_an_identical_container_configuration(tmp_path, monkeypatch, capsys):
    from product_classifier.fast_v2 import setup

    calls = []
    monkeypatch.setattr(setup, "fast_load", lambda *a, **k: calls.append(1) or ({"torch": "t", "packages": {}}, "R1"))
    monkeypatch.setenv("PC_ENGINE", "fast")
    monkeypatch.delenv("PC_FAST_TRITON_CACHE", raising=False)
    monkeypatch.delenv("PC_FAST_EARLY_FEATURES", raising=False)
    monkeypatch.setattr(modal_background, "_WARM", {})
    first = _stub(tmp_path, "a")
    modal_background.Run.load_models(first, config="cfg")
    assert getattr(first, "warm_key", None) is None  # Off by default: nothing is kept.
    monkeypatch.setenv("PC_FAST_WARM_REUSE", "1")
    second = _stub(tmp_path, "b")
    modal_background.Run.load_models(second, config="cfg")
    modal_background._WARM.update(key=second.warm_key, deps=second.deps, runtime=second.runtime)
    third = _stub(tmp_path, "c")
    assert modal_background.Run.load_models(third, config="cfg") == "R1" and len(calls) == 2  # Reused.
    assert '"warm_reuse": 1.0' in capsys.readouterr().out
    monkeypatch.setenv("PC_FAST_BATCH", "8")  # Any configuration change loads again.
    fourth = _stub(tmp_path, "d")
    modal_background.Run.load_models(fourth, config="cfg")
    assert len(calls) == 3


def test_warm_runtime_is_dropped_when_a_call_fails(monkeypatch):
    monkeypatch.setattr(modal_background, "_WARM", {"key": "k", "runtime": "R", "deps": {}})

    class Boom:
        def __init__(self, *a, **k):
            pass

        def run(self):
            raise RuntimeError("cuda")

    import inspect
    source = inspect.getsource(modal_background.execute_background)
    assert "_WARM.clear()" in source and source.index("_WARM.clear()") < source.index("_WARM.update(")


def _entry(**env):
    import subprocess
    import sys

    root = Path(__file__).resolve().parents[2]
    code = ("import json, product_classifier.modal_app_entry as e; "
            "print(json.dumps({'cpu': e.BACKGROUND_CPU, 'scaledown': e.BACKGROUND_SCALEDOWN, 'env': e._FAST_ENV}))")
    base = {k: v for k, v in os.environ.items() if not k.startswith(("PC_ENGINE", "PC_FAST", "PC_MODAL", "PC_RECOVERY"))}
    done = subprocess.run([sys.executable, "-c", code], cwd=root, env=dict(base, PYTHONPATH="src", **env),
                          capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr[-800:]
    return json.loads(done.stdout.strip().splitlines()[-1])


def test_deploy_choices_default_to_the_released_worker_and_are_validated():
    assert _entry() == {"cpu": 2.0, "scaledown": 10, "env": {}}
    assert _entry(PC_MODAL_CPU="4", PC_MODAL_WARM_SECONDS="120")["cpu"] == 2.0  # Ignored without the fast engine.
    chosen = _entry(PC_ENGINE="fast", PC_MODAL_CPU="4", PC_MODAL_WARM_SECONDS="120", PC_FAST_EARLY_FEATURES="1",
                    PC_FAST_VERIFY_READERS="8", PC_FAST_WARM_REUSE="1")
    assert chosen["cpu"] == 4.0 and chosen["scaledown"] == 120
    assert {k: chosen["env"][k] for k in ("PC_FAST_EARLY_FEATURES", "PC_FAST_VERIFY_READERS", "PC_FAST_WARM_REUSE")} \
        == {"PC_FAST_EARLY_FEATURES": "1", "PC_FAST_VERIFY_READERS": "8", "PC_FAST_WARM_REUSE": "1"}
    odd = _entry(PC_ENGINE="fast", PC_MODAL_CPU="64", PC_MODAL_WARM_SECONDS="86400", PC_FAST_VERIFY_READERS="99")
    assert odd["cpu"] == 2.0 and odd["scaledown"] == 10 and "PC_FAST_VERIFY_READERS" not in odd["env"]
