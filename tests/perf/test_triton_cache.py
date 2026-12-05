"""Persistent Triton cache: versioned, content-addressed, verified before use, never host code, never fatal.

Format 2 (section 15): one ``bundle.bin`` per generation instead of one Volume file per artefact.
"""

import hashlib
import json
import os

import pytest

from product_classifier.fast_v2 import triton_cache
from product_classifier.fast_v2.triton_cache import TritonCache, environment_key

KEY = "a" * 64


def compiled(local, files=None):
    files = files or {"h1/kernel.cubin": b"\x7fELF-cubin", "h1/kernel.json": b'{"name":"kernel"}',
                      "h1/__grp__kernel.json": b"{}", "h2/kernel.autotune.json": b'{"configs_timings":[]}'}
    for rel, data in files.items():
        (local / rel).parent.mkdir(parents=True, exist_ok=True)
        (local / rel).write_bytes(data)
    return files


def published(tmp_path, files=None):
    first = TritonCache(tmp_path / "store", tmp_path / "job1")
    first.key = KEY
    expected = compiled(first.local, files)
    assert first.publish()["status"] == "published"
    return expected, tmp_path / "store" / KEY


def test_round_trip_restores_identical_bytes_into_a_fresh_container(tmp_path):
    expected, _ = published(tmp_path)
    second = TritonCache(tmp_path / "store", tmp_path / "job2")
    stats = second.restore(KEY)
    assert {k: stats[k] for k in ("status", "files", "bytes")} == {
        "status": "restored", "files": 4, "bytes": sum(map(len, expected.values()))}
    assert {"read_seconds", "verify_seconds", "write_seconds"} <= set(stats)  # Profile of the restore stages.
    assert {rel: (second.local / rel).read_bytes() for rel in expected} == expected
    second.provenance = {"worker_bundle": "another worker"}
    assert second.publish()["status"] == "unchanged"  # Same artefacts: no rewrite, even from another worker.


def test_one_volume_file_per_generation_with_recorded_provenance(tmp_path):
    first = TritonCache(tmp_path / "store", tmp_path / "job1", provenance={"worker_bundle": "w" * 64})
    first.key = KEY
    compiled(first.local)
    assert first.publish()["status"] == "published"
    namespace = tmp_path / "store" / KEY
    generation = json.loads((namespace / "current.json").read_text())["generation"]
    assert sorted(p.name for p in (namespace / generation).iterdir()) == ["bundle.bin", "manifest.json"]
    manifest = json.loads((namespace / generation / "manifest.json").read_text())
    assert manifest["format"] == 2 and manifest["provenance"]["worker_bundle"] == "w" * 64
    assert manifest["bundle"]["sha256"] == hashlib.sha256((namespace / generation / "bundle.bin").read_bytes()).hexdigest()


def test_native_libraries_links_and_odd_names_are_never_persisted(tmp_path):
    cache = TritonCache(tmp_path / "store", tmp_path / "job")
    cache.key = KEY
    compiled(cache.local, {"h1/kernel.cubin": b"cubin", "h1/__triton_launcher.so": b"native",
                           "h1/cuda_utils.so": b"native", "h1/launcher.c": b"src", "h1/x.py": b"py",
                           "top.json": b"{}", "h1/deep/x.json": b"{}"})
    stats = cache.publish()
    assert stats["status"] == "published" and stats["files"] == 1
    generation = json.loads((tmp_path / "store" / KEY / "current.json").read_text())["generation"]
    manifest = json.loads((tmp_path / "store" / KEY / generation / "manifest.json").read_text())
    assert list(manifest["files"]) == ["h1/kernel.cubin"]


def _resign(namespace, folder, edit):
    """An attacker who rewrites the manifest and re-addresses the generation (valid hash, hostile content)."""
    manifest = json.loads((folder / "manifest.json").read_text())
    edit(manifest)
    raw = json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode()
    renamed = namespace / ("gen-" + hashlib.sha256(raw).hexdigest())
    os.replace(folder, renamed)
    (renamed / "manifest.json").write_bytes(raw)
    (namespace / "current.json").write_text(json.dumps({"format": 2, "generation": renamed.name}))


def _shift(manifest):  # Same bundle, different tiling: every byte still hashes, the files do not.
    files = manifest["files"]
    first, second = sorted(files)[:2]
    files[first]["size"] += 1
    files[second]["size"] -= 1


@pytest.mark.parametrize("tamper", ["bundle", "manifest", "pointer", "old_format", "extra_so", "traversal",
                                    "tiling", "missing", "truncated"])
def test_any_tampering_rejects_the_whole_cache_and_leaves_a_clean_directory(tmp_path, tamper):
    _, namespace = published(tmp_path)
    generation = json.loads((namespace / "current.json").read_text())["generation"]
    folder = namespace / generation
    if tamper == "bundle":
        data = bytearray((folder / "bundle.bin").read_bytes())
        data[3] ^= 0xFF
        (folder / "bundle.bin").write_bytes(bytes(data))
    elif tamper == "manifest":
        manifest = json.loads((folder / "manifest.json").read_text())
        manifest["files"]["h1/kernel.cubin"]["sha256"] = "0" * 64
        (folder / "manifest.json").write_text(json.dumps(manifest))
    elif tamper == "pointer":
        (namespace / "current.json").write_text(json.dumps({"format": 2, "generation": "../../etc"}))
    elif tamper == "old_format":
        (namespace / "current.json").write_text(json.dumps({"format": 1, "generation": generation}))
    elif tamper == "extra_so":
        _resign(namespace, folder, lambda m: m["files"].update({"h1/evil.so": {"sha256": "0" * 64, "size": 0}}))
    elif tamper == "traversal":
        _resign(namespace, folder, lambda m: m["files"].update({"../escape.cubin": m["files"].pop("h1/kernel.cubin")}))
    elif tamper == "tiling":
        _resign(namespace, folder, _shift)
    elif tamper == "missing":
        (folder / "bundle.bin").unlink()
    else:
        (folder / "bundle.bin").write_bytes((folder / "bundle.bin").read_bytes()[:-1])
    second = TritonCache(tmp_path / "store", tmp_path / "job2")
    stats = second.restore(KEY)
    assert stats["status"] == "rejected"
    assert list(second.local.iterdir()) == []  # Triton then compiles from scratch, exactly as without the cache.


def test_other_environment_keys_are_isolated(tmp_path):
    published(tmp_path)
    other = TritonCache(tmp_path / "store", tmp_path / "job2")
    assert other.restore("b" * 64) == {"status": "empty"}
    assert other.restore("not-a-key")["status"] == "disabled"


def test_environment_key_tracks_every_component():
    versions = {"triton": "3.6.0", "torch": "2.11.0", "flash-linear-attention": "0.6.1", "fla-core": "0.6.1",
                "transformers": "5.20.2"}
    device = {"name": "NVIDIA L4", "capability": [8, 9], "cuda": "13.0"}
    base = environment_key(versions=versions, device=device)
    assert len(base) == 64
    assert environment_key(versions=dict(versions, triton="3.6.1"), device=device) != base
    assert environment_key(versions=versions, device=dict(device, name="Tesla T4", capability=[7, 5])) != base
    assert environment_key(versions=dict(versions, **{"flash-linear-attention": None}), device=device) is None


def test_new_kernels_publish_a_new_generation_and_prune_old_ones(tmp_path):
    _, namespace = published(tmp_path)
    second = TritonCache(tmp_path / "store", tmp_path / "job2")
    assert second.restore(KEY)["status"] == "restored"
    compiled(second.local, {"h3/new.cubin": b"new shape"})
    assert second.publish()["status"] == "published"
    third = TritonCache(tmp_path / "store", tmp_path / "job3")
    assert third.restore(KEY)["files"] == 5
    compiled(third.local, {"h4/newer.cubin": b"another"})
    stats = third.publish()
    assert stats["status"] == "published" and stats["new_files"] == 1  # Kernels this job had to compile.
    assert len([p for p in namespace.iterdir() if p.name.startswith("gen-")]) == 2


def test_enabled_only_with_fast_engine_fla_and_explicit_opt_in(tmp_path, monkeypatch):
    monkeypatch.delenv("TRITON_CACHE_DIR", raising=False)
    env = {"PC_ENGINE": "fast", "PC_FAST_KERNELS": "fla", "PC_FAST_TRITON_CACHE": "1"}
    for missing in env:
        assert TritonCache.from_env(tmp_path / "s", tmp_path / "l", {k: v for k, v in env.items() if k != missing}) is None
    assert "TRITON_CACHE_DIR" not in os.environ
    cache = TritonCache.from_env(tmp_path / "s", tmp_path / "l", env)
    assert os.environ["TRITON_CACHE_DIR"] == str(cache.local)


def test_failures_never_raise(tmp_path, monkeypatch):
    cache = TritonCache(tmp_path / "store", tmp_path / "job")
    cache.key = KEY
    compiled(cache.local)
    monkeypatch.setattr(triton_cache.os, "replace", lambda *_: (_ for _ in ()).throw(OSError("volume")))
    assert cache.publish()["status"] == "failed"
    monkeypatch.setattr(triton_cache, "MAX_TOTAL_BYTES", 4)
    assert cache.publish() == {"status": "skipped", "reason": "too_large"}
