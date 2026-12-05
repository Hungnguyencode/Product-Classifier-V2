"""Versioned, integrity-checked persistent Triton cache for the opt-in fla kernels (``PC_FAST_TRITON_CACHE=1``).

Why: a new Modal container starts with an empty Triton cache, so the first fla batch re-runs Triton autotuning and
compilation (~60 s on L4, MEASURED: R21 rows all waited ~70 s for the first batch). fla 0.6.1 already asks Triton
to cache autotune results (``cache_results``), so a cache directory that survives the container removes that cost.

Integrity model (documented trust boundary, see PERFORMANCE_OPTIMIZATION.md section 14):
* Namespaced by an environment key (Triton/torch/fla/transformers versions, CUDA, GPU name and capability, Python):
  a cache built for another stack is never even read.
* Content-addressed generations: ``<key>/gen-<sha256(manifest)>/``, published by staging + atomic rename and an
  atomic ``current.json`` pointer. Format 2 stores one ``bundle.bin`` (the files concatenated in manifest order)
  instead of one Volume file per artefact: v15 (format 1) MEASURED 40.46 s to restore 584 files / 28 MB on the
  models Volume, i.e. per-file latency, not bytes. The bundle hash, every file hash and the exact tiling of the
  bundle are verified in memory, names are re-validated and each file is written only inside a private local
  directory before Triton sees it; any mismatch, unexpected name, link, size or count rejects the whole cache
  (the job then compiles normally, exactly as without the option).
* Provenance (producing worker bundle, time) is recorded in the manifest for audit; it is covered by the
  generation hash but is not a trust anchor (see trust boundary below).
* Only compiler artefacts are persisted (cubin/PTX/IR/JSON metadata and autotune results). Native host libraries
  (``*.so`` launchers) are never persisted or restored, so the shared Volume never supplies host code; Triton
  rebuilds them locally.
* This detects corruption, torn writes and version drift. It does not defend against someone who can already
  write the Modal Volume (that principal can also change the deployment); model weights keep their pinned SHA-256
  verification, which this module does not touch.
Never raises into the job: every failure is reported as a status and the cache is skipped.
"""

import hashlib
import json
import os
import re
import secrets
import shutil
import sys
import time
from pathlib import Path

FORMAT = 2  # 1: one Volume file per artefact (v15). 2: one bundle per generation. A new key namespace.
ALLOWED_SUFFIXES = frozenset({".cubin", ".ptx", ".ttir", ".ttgir", ".llir", ".json", ".source"})
NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.\-]{0,159}")
GENERATION = re.compile(r"gen-[0-9a-f]{64}")
KEY = re.compile(r"[0-9a-f]{64}")
MAX_FILE_BYTES = 64 * 1024 * 1024
MAX_TOTAL_BYTES = 512 * 1024 * 1024
MAX_FILES = 4096
MAX_MANIFEST_BYTES = 4 * 1024 * 1024
PACKAGES = ("triton", "torch", "flash-linear-attention", "fla-core", "transformers")


class CacheRejected(ValueError):
    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _read_bounded(path, limit):
    # Read at most what the file holds (+1 to detect growth): a plain read(limit + 1) allocated the full 64 MiB
    # limit for every small artefact (MEASURED locally: 12.4 s of a 12.7 s publish of 584 files).
    with open(path, "rb") as stream:
        expected = min(limit, os.fstat(stream.fileno()).st_size)
        data = stream.read(expected + 1)
    if len(data) > limit:
        raise CacheRejected("oversized")
    if len(data) > expected:
        raise CacheRejected("changed")  # Grew while being read: never use a torn copy.
    return data


def environment_key(*, torch=None, versions=None, device=None):
    """64-hex namespace for one software/GPU stack, or None when it cannot be determined (cache then unused)."""
    if versions is None:
        from importlib.metadata import PackageNotFoundError, version

        versions = {}
        for name in PACKAGES:
            try:
                versions[name] = version(name)
            except PackageNotFoundError:
                versions[name] = None
    if device is None:
        if torch is None:
            import torch
        if not torch.cuda.is_available():
            return None
        device = {"name": torch.cuda.get_device_name(0), "capability": list(torch.cuda.get_device_capability(0)),
                  "cuda": torch.version.cuda}
    if not versions.get("triton") or not versions.get("flash-linear-attention"):
        return None
    identity = {"format": FORMAT, "python": list(sys.version_info[:2]), "packages": versions, "device": device}
    return _sha(json.dumps(identity, sort_keys=True, separators=(",", ":")).encode())


def _safe_rel(rel):
    parts = rel.split("/")
    return (len(parts) == 2 and all(NAME.fullmatch(part) for part in parts)
            and os.path.splitext(parts[1])[1] in ALLOWED_SUFFIXES)


def collect(local):
    """Compiler artefacts under ``local`` as {rel: bytes}. Triton's layout is ``<hash>/<file>``; anything else
    (native launchers, links, nested trees, odd names) is skipped, never followed."""
    found, skipped, total = {}, 0, 0
    root = Path(local)
    if not root.is_dir():
        return found, skipped
    for entry in sorted(root.iterdir()):
        if entry.is_symlink() or not entry.is_dir() or not NAME.fullmatch(entry.name):
            skipped += 1
            continue
        for item in sorted(entry.iterdir()):
            rel = f"{entry.name}/{item.name}"
            if item.is_symlink() or not item.is_file() or not _safe_rel(rel):
                skipped += 1
                continue
            size = item.stat().st_size
            if size > MAX_FILE_BYTES or total + size > MAX_TOTAL_BYTES or len(found) >= MAX_FILES:
                raise CacheRejected("too_large")
            found[rel] = _read_bounded(item, MAX_FILE_BYTES)
            total += len(found[rel])
    return found, skipped


def _content(files):
    return _sha(json.dumps({rel: _sha(data) for rel, data in sorted(files.items())}, sort_keys=True).encode())


def _manifest(key, files, bundle, provenance):
    entries = {rel: {"sha256": _sha(data), "size": len(data)} for rel, data in sorted(files.items())}
    return json.dumps({"format": FORMAT, "key": key, "files": entries,
                       "bundle": {"sha256": _sha(bundle), "size": len(bundle)},
                       "provenance": provenance or {}}, sort_keys=True, separators=(",", ":")).encode()


class TritonCache:
    """One job's view: ``local`` is a private TRITON_CACHE_DIR, ``store`` the persistent root on the models Volume."""

    def __init__(self, store, local, provenance=None):
        self.store, self.local = Path(store), Path(local)
        self.key = self.generation = self.content = None
        self.restored = frozenset()
        self.provenance = dict(provenance or {})
        self.key_seconds = None
        self.local.mkdir(parents=True, exist_ok=True)

    @classmethod
    def from_env(cls, store, local, env=os.environ, provenance=None):
        """Enabled only by ``PC_FAST_TRITON_CACHE=1`` together with ``PC_FAST_KERNELS=fla``. Points Triton at the
        private local directory before any kernel is compiled; returns None (no change at all) otherwise."""
        if (env.get("PC_ENGINE", "").strip() != "fast" or env.get("PC_FAST_TRITON_CACHE", "").strip() != "1"
                or env.get("PC_FAST_KERNELS", "").strip() != "fla"):
            return None
        cache = cls(store, local, provenance)
        os.environ["TRITON_CACHE_DIR"] = str(cache.local)
        return cache

    def restore(self, key=None):
        tick = time.perf_counter()
        try:
            self.key = key if key is not None else environment_key()
            # Diagnostics (section 19): computing the key imports torch and initialises CUDA. In the staged setup this
            # thread is the first to touch CUDA, which is most of the 7-8.5 s "restore" seen since v17 (v16: 1.5 s).
            self.key_seconds = round(time.perf_counter() - tick, 3)
            if self.key is None or not KEY.fullmatch(self.key):
                return {"status": "disabled", "reason": "unknown_environment"}
            namespace = self.store / self.key
            pointer = namespace / "current.json"
            if not pointer.is_file():
                return {"status": "empty"}
            current = json.loads(_read_bounded(pointer, 4096))
            generation = current.get("generation") if isinstance(current, dict) else None
            if current.get("format") != FORMAT or not isinstance(generation, str) or not GENERATION.fullmatch(generation):
                raise CacheRejected("bad_pointer")
            folder = namespace / generation
            if folder.is_symlink() or not folder.is_dir():
                raise CacheRejected("missing_generation")
            began = time.perf_counter()
            raw = _read_bounded(folder / "manifest.json", MAX_MANIFEST_BYTES)
            if _sha(raw) != generation[4:]:
                raise CacheRejected("manifest_hash")
            manifest = json.loads(raw)
            files = manifest.get("files") if isinstance(manifest, dict) else None
            bundle = manifest.get("bundle") if isinstance(manifest, dict) else None
            if (manifest.get("format") != FORMAT or manifest.get("key") != self.key or not isinstance(files, dict)
                    or not isinstance(bundle, dict)):
                raise CacheRejected("manifest_identity")
            if (len(files) > MAX_FILES or type(bundle.get("size")) is not int
                    or not 0 < bundle["size"] <= MAX_TOTAL_BYTES or not isinstance(bundle.get("sha256"), str)
                    or not KEY.fullmatch(bundle["sha256"])):
                raise CacheRejected("too_large")
            for rel, entry in files.items():
                if (not isinstance(rel, str) or not _safe_rel(rel) or not isinstance(entry, dict)
                        or type(entry.get("size")) is not int or not 0 <= entry["size"] <= MAX_FILE_BYTES
                        or not isinstance(entry.get("sha256"), str) or not KEY.fullmatch(entry["sha256"])):
                    raise CacheRejected("manifest_entry")
            if sum(entry["size"] for entry in files.values()) != bundle["size"]:
                raise CacheRejected("bundle_tiling")
            source = folder / "bundle.bin"
            if source.is_symlink() or not source.is_file():
                raise CacheRejected("missing_file")
            data = _read_bounded(source, bundle["size"])  # One read: hash exactly the bytes that will be used.
            read = time.perf_counter()
            if len(data) != bundle["size"] or _sha(data) != bundle["sha256"]:
                raise CacheRejected("bundle_hash")
            verified, offset = {}, 0
            for rel in sorted(files):
                entry = files[rel]
                chunk = data[offset:offset + entry["size"]]
                offset += entry["size"]
                if _sha(chunk) != entry["sha256"]:
                    raise CacheRejected("file_hash")
                verified[rel] = chunk
            checked = time.perf_counter()
            root = self.local.resolve()
            for rel, chunk in verified.items():
                target = self.local / rel
                if target.parent.resolve().parent != root:  # Defence in depth; names are already validated.
                    raise CacheRejected("unsafe_path")
                target.parent.mkdir(exist_ok=True)
                with open(target, "wb") as stream:
                    stream.write(chunk)
            self.generation, self.content, self.restored = generation, _content(verified), frozenset(verified)
            return {"status": "restored", "files": len(verified), "bytes": len(data),
                    "read_seconds": round(read - began, 3), "verify_seconds": round(checked - read, 3),
                    "write_seconds": round(time.perf_counter() - checked, 3)}
        except CacheRejected as exc:
            self._reset_local()
            return {"status": "rejected", "reason": exc.reason}
        except Exception as exc:  # noqa: BLE001  Diagnostics only: the job must run without the cache.
            self._reset_local()
            return {"status": "rejected", "reason": type(exc).__name__}

    def _reset_local(self):
        self.generation = self.content = None
        self.restored = frozenset()
        shutil.rmtree(self.local, ignore_errors=True)
        self.local.mkdir(parents=True, exist_ok=True)

    def publish(self):
        """Persist new compiler artefacts as a new generation. No-op when nothing changed."""
        try:
            if self.key is None or not KEY.fullmatch(self.key):
                return {"status": "disabled"}
            files, skipped = collect(self.local)
            if not files:
                return {"status": "empty", "skipped": skipped}
            content = _content(files)
            new = len(set(files) - self.restored)  # Artefacts compiled by this job: cache misses / new shapes.
            if content == self.content:
                return {"status": "unchanged", "files": len(files), "new_files": 0, "skipped": skipped}
            bundle = b"".join(files[rel] for rel in sorted(files))
            raw = _manifest(self.key, files, bundle, dict(self.provenance, created=int(time.time())))
            generation = "gen-" + _sha(raw)
            namespace = self.store / self.key
            namespace.mkdir(parents=True, exist_ok=True)
            target = namespace / generation
            if not target.is_dir():
                staging = namespace / f".tmp-{secrets.token_hex(8)}"
                staging.mkdir()
                try:
                    (staging / "bundle.bin").write_bytes(bundle)
                    (staging / "manifest.json").write_bytes(raw)
                    os.replace(staging, target)
                except OSError:
                    shutil.rmtree(staging, ignore_errors=True)
                    if not target.is_dir():
                        raise
            pointer = namespace / f".current-{secrets.token_hex(8)}.json"
            pointer.write_bytes(json.dumps({"format": FORMAT, "generation": generation}).encode())
            os.replace(pointer, namespace / "current.json")
            previous, self.generation, self.content = self.generation, generation, content
            for old in namespace.iterdir():  # Keep the new and the restored generation only.
                if GENERATION.fullmatch(old.name) and old.name not in (generation, previous) and not old.is_symlink():
                    shutil.rmtree(old, ignore_errors=True)
            return {"status": "published", "files": len(files), "new_files": new, "bytes": len(bundle),
                    "skipped": skipped}
        except CacheRejected as exc:
            return {"status": "skipped", "reason": exc.reason}
        except Exception as exc:  # noqa: BLE001  A failed publish only means the next job compiles again.
            return {"status": "failed", "reason": type(exc).__name__}
