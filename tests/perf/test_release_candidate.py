"""Section 19 (final optimization round): host-aware media dispatch, declared Content-Length precheck, phase scoping,
release deployment profiles and telemetry. Synthetic fixtures only: no network, Modal, GPU, model or customer data.
"""

import json
import logging
import os
import sys
import threading
import time
from collections import Counter
from pathlib import Path

import pytest

from product_classifier import deploy_config, deploy_profiles, modal_background
from product_classifier.engine_v2 import EngineConfig
from product_classifier.fast_v2 import FastClassificationEngine, FastConfig
from product_classifier.fast_v2.engine import HostAwareOrder, _first_host
from product_classifier.fast_v2.media import accelerate, declared_length_fetch
from product_classifier.production_media import ApprovedMedia, MediaResponseError
from product_classifier.production_recovery import RecoveryMedia

from .fakes import FakeQwen, media, runtime

V18_DIGEST = "e06fb5678dcc83940b880c30ec2fbc8a4567e9814416f86f6a2d4f43ceb1836b"  # desktop.log, deployment 18.
V20_DIGEST = "2ea8e4474ebfed8676bd963065193cfe381e5c340ff5faf0414c6398e42e50ba"
V19_DIGEST = "06498cf15ea226ec2e2f04d74923968caa4297268cfa3e2271252d035cc04d0c"  # desktop.log, deployment 19.


def item(host, title):
    return dict(provider="", title=title, product_type="print", size="", thumbnail="",
                designs=f"https://{host}/{title}.png")


# --- HostAwareOrder ----------------------------------------------------------------------------------------------

def test_first_host_reads_designs_before_thumbnail_and_never_raises():
    assert _first_host({"designs": " https://A.example/x.png|https://b.example/y", "thumbnail": "https://c/x"}) \
        == "a.example"
    assert _first_host({"designs": "", "thumbnail": "https://t.example/x"}) == "t.example"
    assert _first_host({"designs": "", "thumbnail": ""}) is None
    assert _first_host({"designs": "https://[bad/x"}) is None
    assert _first_host(None) is None


def test_order_is_unchanged_while_no_host_is_saturated():
    rows = [item(f"h{i}.example", str(i)) for i in range(6)]
    order = HostAwareOrder(range(6), rows, cap=1)
    taken = []
    while (index := order.take()) is not None:
        order.started(index)
        taken.append(index)
    assert taken == list(range(6)) and order.empty() and order.stats["held_rows"] == 0


def test_saturated_host_rows_are_held_in_order_and_taken_first_when_it_frees():
    rows = [item("slow.example", "s0"), item("slow.example", "s1"), item("slow.example", "s2"),
            item("fast.example", "f0"), item("slow.example", "s3"), item("fast.example", "f1")]
    order = HostAwareOrder(range(len(rows)), rows, cap=2)
    first = [order.take(), order.take()]
    for index in first:
        order.started(index)
    assert first == [0, 1]
    nxt = order.take()  # 2 (slow) is held; 3 (fast) is offered instead.
    order.started(nxt)
    assert nxt == 3 and order.stats["held_rows"] == 1
    nxt = order.take()  # 4 (slow) is held too; 5 (fast).
    order.started(nxt)
    assert nxt == 5
    assert order.take() is None and not order.empty()  # Only held slow rows remain, host still saturated.
    order.finished(0)
    assert order.take() == 2  # Held rows come back first, in their original order.
    assert order.take(force=True) == 4  # force: never None while rows remain.
    assert order.take() is None and order.empty()


def test_rows_without_a_readable_host_are_never_held():
    rows = [item("a.example", "0"), {"designs": "", "thumbnail": ""}, item("a.example", "2")]
    order = HostAwareOrder(range(3), rows, cap=1)
    assert order.take() == 0
    order.started(0)
    assert order.take() == 1  # No host: not limited.
    order.started(1)
    assert order.take() is None


def test_invalid_cap_and_config():
    with pytest.raises(ValueError):
        HostAwareOrder([], [], cap=0)
    with pytest.raises(ValueError):
        FastConfig(host_dispatch="1")
    assert FastConfig.from_env({"PC_FAST_HOST_DISPATCH": "1"}).host_dispatch is True
    assert FastConfig.from_env({}).host_dispatch is False
    assert FastConfig.from_env({"PC_FAST_HOST_DISPATCH": "yes"}).host_dispatch is False


# --- Engine integration --------------------------------------------------------------------------------------------

def _engine(tmp_path, *, dispatch, load):
    (tmp_path / "jobs").mkdir(parents=True, exist_ok=True)
    return FastClassificationEngine(
        tmp_path / "jobs", load_row=load, config=EngineConfig(media_revision="sha"),
        runtime_factory=lambda _: runtime(FakeQwen(batched=True)),
        fast=FastConfig(media_workers=6, host_limit=2, host_dispatch=dispatch))


def _run(engine, rows, **budget):
    job = engine.start(rows, **budget)
    while engine.status(job)["state"] in ("STARTING", "RUNNING"):
        time.sleep(0.01)
    return job


def _blocked_host_scenario(tmp_path, dispatch):
    """6 rows on an unresponsive host first, then 6 on a healthy one. The unresponsive loads only return once every
    healthy row was loaded, or after 2 s. Production shape of the 816-row v18 normal phase (section 19)."""
    rows = [item("slow.example", f"fix s{i}") for i in range(6)] + [item("fast.example", f"fix f{i}") for i in range(6)]
    loads, released, lock = Counter(), threading.Event(), threading.Lock()
    fast_done, early = [], []

    def load(index, row):
        with lock:
            loads[index] += 1
        if "slow" in row["designs"]:
            early.append(released.wait(2.0))  # True: every healthy row was loaded while this one hung.
        else:
            with lock:
                fast_done.append(index)
                if len(fast_done) == 6:
                    released.set()
        return media(index, row)

    engine = _engine(tmp_path, dispatch=dispatch, load=load)
    began = time.perf_counter()
    job = _run(engine, rows)
    return engine, job, loads, all(early) and len(early) == 6, time.perf_counter() - began


def test_host_dispatch_lets_healthy_hosts_progress_while_one_host_hangs(tmp_path):
    engine, job, loads, released, seconds = _blocked_host_scenario(tmp_path / "on", dispatch=True)
    assert released, "healthy-host rows must load while the unresponsive host holds its loaders"
    assert engine.status(job)["state"] == "COMPLETED" and engine.status(job)["processed"] == 12
    assert set(loads) == set(range(12)) and set(loads.values()) == {1}  # Every row loaded exactly once.
    assert engine.perf["dispatch"]["host_dispatch"]["cap"] == 3 and engine.perf["dispatch"]["host_dispatch"][
        "held_rows"] >= 3
    assert seconds < 1.9


def test_without_host_dispatch_the_frozen_order_reproduces_the_block(tmp_path):
    engine, job, loads, released, seconds = _blocked_host_scenario(tmp_path / "off", dispatch=False)
    assert not released  # All 6 loaders took the hanging rows first (the measured production pathology).
    assert engine.status(job)["processed"] == 12 and set(loads.values()) == {1}
    assert "dispatch" not in engine.perf
    assert seconds >= 2.0


def test_host_dispatch_results_are_identical_to_the_frozen_order(tmp_path):
    rows = [item(f"h{i % 3}.example", f"{'per' if i % 4 == 0 else 'fix'} {i}") for i in range(30)]
    results = {}
    for dispatch in (False, True):
        engine = _engine(tmp_path / str(dispatch), dispatch=dispatch, load=media)
        job = _run(engine, rows)
        assert engine.status(job)["state"] == "COMPLETED"
        results[dispatch] = {r["row_index"]: (r["status"], r["classification"]) for r in engine.results(job)}
    assert results[True] == results[False] and len(results[True]) == 30


def test_held_rows_survive_window_deadlines_and_are_processed_once(tmp_path):
    rows = [item("slow.example", f"fix s{i}") for i in range(5)] + [item("fast.example", f"fix f{i}") for i in range(5)]
    loads = Counter()

    def load(index, row):
        loads[index] += 1
        time.sleep(0.3 if "slow" in row["designs"] else 0.01)
        return media(index, row)

    engine = _engine(tmp_path, dispatch=True, load=load)
    job = None
    for _ in range(20):
        job = engine.resume(job, max_seconds=1) if job else engine.start(rows, max_seconds=1)
        while engine.status(job)["state"] in ("STARTING", "RUNNING"):
            time.sleep(0.01)
        if engine.status(job)["state"] == "COMPLETED":
            break
    assert engine.status(job)["state"] == "COMPLETED" and engine.status(job)["processed"] == 10
    assert sorted(r["row_index"] for r in engine.results(job)) == list(range(10))
    assert set(loads.values()) == {1}  # Carry keeps drained media; held rows are simply loaded in a later window.


def test_recovery_phase_never_uses_host_dispatch(monkeypatch):
    monkeypatch.setenv("PC_ENGINE", "fast")
    monkeypatch.delenv("PC_FAST_HOST_DISPATCH", raising=False)
    assert modal_background._engine_options("normal") == {} and modal_background._engine_options("retry") == {}
    monkeypatch.setenv("PC_FAST_HOST_DISPATCH", "1")
    assert modal_background._engine_options("normal") == {}  # make_engine reads the env: dispatch on.
    retry = modal_background._engine_options("retry")["fast"]
    assert retry.host_dispatch is False and retry == FastConfig(**{**FastConfig.from_env().__dict__,
                                                                   "host_dispatch": False})


# --- Declared Content-Length precheck -----------------------------------------------------------------------------

class _Response:
    def __init__(self, body, headers):
        self.body, self.headers, self.read_calls = body, headers, 0

    def getheader(self, name, default=None):
        return self.headers.get(name, default)

    def read(self, amount):
        self.read_calls += 1
        return self.body[:amount]


class _Transport(ApprovedMedia):
    """The real ``ApprovedMedia`` with ``open_response`` answering from a table (no socket)."""

    def __init__(self, table, limit=100):
        super().__init__({"img.example"}, limit)
        self.table, self.opened = table, []

    def open_response(self, url):
        transport = self

        class Opened:
            def __enter__(self):
                response = _Response(*transport.table[url])
                transport.opened.append(response)
                return response

            def __exit__(self, *exc):
                return False

        return Opened()


CASES = {
    "https://img.example/small": (b"x" * 10, {"Content-Type": "image/png", "Content-Length": "10"}),
    "https://img.example/no-length": (b"x" * 10, {"Content-Type": "image/png"}),
    "https://img.example/declared-large": (b"x" * 500, {"Content-Length": "500"}),
    "https://img.example/understated": (b"x" * 500, {"Content-Length": "50"}),
    "https://img.example/malformed": (b"x" * 10, {"Content-Length": "ten"}),
    "https://img.example/negative": (b"x" * 10, {"Content-Length": "-5"}),
    "https://img.example/unicode-digits": (b"x" * 10, {"Content-Length": "５００"}),
    "https://img.example/huge": (b"x" * 500, {"Content-Length": "9" * 40}),
    # Protocol violation: declares more than the limit, sends less and closes (CPython ``read(amt)`` returns the
    # short body without IncompleteRead). The one documented difference, see OVERSTATED.
    "https://img.example/overstated": (b"x" * 10, {"Content-Type": "image/png", "Content-Length": "500"}),
    "https://img.example/exact": (b"x" * 100, {"Content-Length": "100"}),
    "https://img.example/empty": (b"", {"Content-Length": "0"}),
}


def _outcome(fetch, url):
    try:
        return ("ok", *fetch(url))
    except MediaResponseError as exc:
        return ("error", exc.reason)


OVERSTATED = "https://img.example/overstated"


@pytest.mark.parametrize("url", sorted(CASES))
def test_precheck_matches_approved_media_fetch_except_it_skips_declared_oversized_bodies(url):
    frozen, checked = _Transport(CASES), _Transport(CASES)
    expected = _outcome(frozen.fetch, url)
    if url == OVERSTATED:  # Frozen: small body accepted. Precheck: BYTE_LIMIT, so Recovery streams it (next test).
        assert expected[0] == "ok" and _outcome(declared_length_fetch(checked), url) == ("error", "too_large")
        return
    assert _outcome(declared_length_fetch(checked), url) == expected
    if url.endswith(("declared-large", "huge")):
        assert expected == ("error", "too_large") and checked.opened[-1].read_calls == 0  # Body never read.
    else:
        assert checked.opened[-1].read_calls == frozen.opened[-1].read_calls == 1


def _first_pass(transport, *, precheck):
    recovery = RecoveryMedia({"img.example"})
    recovery.transport = transport
    accel = accelerate(recovery, host_limit=4, mode="fixed", dedup_bytes=0, large_downloads=4,
                       length_precheck=precheck)
    rows = [{"designs": url, "thumbnail": ""} for url in sorted(CASES)]
    loaded = [bool(recovery.load_row(index, row)["artworks"]) for index, row in enumerate(rows)]
    return loaded, recovery.eligible, recovery.oversized, recovery.causes, accel


def test_precheck_keeps_first_pass_eligibility_and_oversized_marks(monkeypatch):
    monkeypatch.setattr(RecoveryMedia, "_decode_bytes", lambda self, data, ctype: ([("image", 1)], False, 1),
                        raising=False)
    off = _first_pass(_Transport(CASES), precheck=False)
    on = _first_pass(_Transport(CASES), precheck=True)
    overstated = sorted(CASES).index(OVERSTATED)
    assert off[0][overstated] and not on[0][overstated]
    # The overstated row is not lost: it becomes oversized + Recovery-eligible, i.e. streamed like any large file.
    assert overstated in on[1] and overstated in on[2] and set(on[3][overstated].values()) == {"BYTE_LIMIT"}
    drop = lambda value: ({k: v for k, v in value.items() if k != overstated} if isinstance(value, dict)
                          else [v for i, v in enumerate(value) if i != overstated])
    assert [drop(v) for v in on[:4]] == [drop(v) for v in off[:4]]  # Every other row: identical outcome.
    assert off[4].stats().get("length_rejects") is None and on[4].stats()["length_rejects"] == 3
    assert any(cause == "BYTE_LIMIT" for causes in on[3].values() for cause in causes.values())


def test_precheck_is_inert_for_replaced_or_foreign_transports():
    recovery = RecoveryMedia({"img.example"})
    recovery.transport.fetch = lambda url: (b"x", "image/png")  # A test fake / already wrapped transport.
    accel = accelerate(recovery, host_limit=4, mode="fixed", dedup_bytes=0, length_precheck=True)
    assert accel.length_rejects is None and "length_rejects" not in accel.stats()


def test_precheck_is_inert_when_the_transport_class_fetch_is_replaced(monkeypatch):
    import product_classifier.production_media as pm

    monkeypatch.setattr(pm.ApprovedMedia, "fetch", lambda self, url: (b"fake", "image/png"))
    recovery = RecoveryMedia({"img.example"})
    accel = accelerate(recovery, host_limit=4, mode="fixed", dedup_bytes=0, length_precheck=True)
    assert accel.length_rejects is None and recovery.transport.fetch("https://img.example/a") == (b"fake",
                                                                                                    "image/png")


def test_production_hook_passes_precheck_only_when_requested(monkeypatch):
    from product_classifier.fast_v2 import media as fast_media

    seen = {}
    monkeypatch.setattr(fast_media, "accelerate", lambda media, **kw: seen.update(kw) or "accel")
    target = type("Media", (), {"transport": object(), "media": object()})()
    monkeypatch.setenv("PC_ENGINE", "fast")
    monkeypatch.setenv("PC_FAST_HOST_LIMIT", "4")
    monkeypatch.delenv("PC_FAST_LENGTH_PRECHECK", raising=False)
    modal_background._accelerated(target)
    assert "length_precheck" not in seen  # Unchanged call: v18 behaviour byte for byte.
    for value, expected in (("1", True), ("0", None), ("true", None)):
        seen.clear()
        monkeypatch.setenv("PC_FAST_LENGTH_PRECHECK", value)
        modal_background._accelerated(target)
        assert seen.get("length_precheck") is expected


# --- Release deployment profiles ---------------------------------------------------------------------------------

def test_release_profile_is_v19_plus_the_parallel_scope_check():
    # RC.28 (research section 22): l4-v20 = v19 + PC_FAST_PARALLEL_SCOPE, measured on L4, rows identical to v19.
    assert deploy_profiles.RELEASE_PROFILE == "l4-v20"
    assert deploy_config.expected_sha256(deploy_profiles.PROFILES["l4-v20"]) == V20_DIGEST
    assert deploy_profiles.PROFILES["l4-v20"] == dict(deploy_profiles.PROFILES["l4-v19"], PC_FAST_PARALLEL_SCOPE="1")
    assert deploy_profiles.PROFILES["l4-v20-candidate"] == deploy_profiles.PROFILES["l4-v20"]  # Research name.
    warm = deploy_profiles.PROFILES["l4-v20-warm"]
    assert warm == dict(deploy_profiles.PROFILES["l4-v20"], PC_FAST_WARM_REUSE="1", PC_MODAL_WARM_SECONDS="120")
    assert "PC_FAST_PREWARM" not in warm and "PC_MODAL_CPU" not in warm  # No measured benefit (phase 2).
    assert deploy_config.expected_sha256(deploy_profiles.PROFILES["l4-v19"]) == V19_DIGEST  # RC.27 rollback.
    assert deploy_profiles.PROFILES["l4-v19-candidate"] == deploy_profiles.PROFILES["l4-v19"]  # Old name still works.
    assert deploy_config.expected_sha256(deploy_profiles.PROFILES["l4-v18"]) == V18_DIGEST  # Rollback unchanged.
    for name, mapping in deploy_profiles.PROFILES.items():
        report = deploy_config.describe(mapping)
        assert report["applied"] == mapping and report["ignored"] == {}, name  # Every value is valid and baked.
    candidate, v18 = deploy_profiles.PROFILES["l4-v19"], deploy_profiles.PROFILES["l4-v18"]
    assert {k: v for k, v in candidate.items() if k not in v18} == {"PC_FAST_HOST_DISPATCH": "1",
                                                                    "PC_FAST_LENGTH_PRECHECK": "1"}
    assert all(candidate[k] == v for k, v in v18.items())
    assert deploy_config.expected_sha256(candidate) != V18_DIGEST
    assert "PC_FAST_HOST_DISPATCH" not in v18 and "PC_FAST_LENGTH_PRECHECK" not in v18


def test_profiles_are_desktop_only_and_outside_the_worker_fingerprint():
    """Choosing or renaming a profile must never change the worker fingerprint (section 20, finding P2)."""
    import ast

    package = Path(__file__).resolve().parents[2] / "src/product_classifier"
    rules = (package / "deploy_config.py").read_text(encoding="utf-8")
    assert "PROFILES" not in rules and "RELEASE_PROFILE" not in rules and "l4-v1" not in rules
    for name in _worker_import_closure(package):
        tree = ast.parse((package / f"{name}.py").read_text(encoding="utf-8"))
        imported = {alias.name for node in ast.walk(tree) if isinstance(node, (ast.Import, ast.ImportFrom))
                    for alias in node.names} | {node.module or "" for node in ast.walk(tree)
                                                if isinstance(node, ast.ImportFrom)}
        assert not any("deploy_profiles" in item for item in imported), name


def test_profile_precedence(tmp_path):
    resolve = deploy_profiles.resolve_profile
    assert resolve({})["profile"] == "l4-v20" and resolve({})["source"] == "default"
    manual = resolve({"PC_FAST_BATCH": "12"}, requested="l4-v18", config_dir=tmp_path)
    assert manual == {"profile": "env", "source": "environment", "variables": ["PC_FAST_BATCH"], "error": None}
    (tmp_path / deploy_profiles.PROFILE_FILE).write_text('{"profile": "t4-v13"}', encoding="utf-8")
    assert resolve({}, config_dir=tmp_path)["profile"] == "t4-v13"
    assert resolve({}, requested="l4-v19-candidate", config_dir=tmp_path)["profile"] == "l4-v19-candidate"
    (tmp_path / deploy_profiles.PROFILE_FILE).write_bytes(b'\xef\xbb\xbf{"profile": "env"}')  # Notepad BOM.
    assert resolve({}, config_dir=tmp_path) == {"profile": "env", "source": "file", "variables": [], "error": None}


@pytest.mark.parametrize("content", [b"{", b'{"profile": "nope"}', b'{"profile": 1}', b'["l4-v18"]',
                                     b'{"profile": "l4-v18", "PC_FAST_BATCH": "32"}', b" " * 5000, b"\xff\xfe"])
def test_bad_profile_file_applies_nothing(tmp_path, content):
    (tmp_path / deploy_profiles.PROFILE_FILE).write_bytes(content)
    environ = {}
    resolution = deploy_profiles.apply_desktop_profile(environ, config_dir=tmp_path)
    assert resolution["profile"] is None and resolution["error"] and environ == {}
    assert resolution["sha256"] is None  # No configuration expressed: never redeploys over a worker on a guess.


def test_apply_never_overwrites_and_logs_one_line(caplog):
    environ = {"PC_MODAL_APP": "pc-c05-r03-v1"}
    with caplog.at_level(logging.INFO):
        resolution = deploy_profiles.apply_desktop_profile(environ, logger=logging.getLogger("t"))
    assert resolution["sha256"] == V20_DIGEST and environ == {"PC_MODAL_APP": "pc-c05-r03-v1",
                                                              **deploy_profiles.PROFILES["l4-v20"]}
    assert any("Deploy profile: l4-v20 (source=default) deploy_config=" + V20_DIGEST in r.message
               for r in caplog.records)
    assert deploy_profiles.apply_profile(environ, {"profile": "t4-v13"}) == {}  # Already set: untouched.
    assert environ["PC_MODAL_GPU"] == "L4"


@pytest.mark.skipif(sys.platform != "win32", reason="Windows desktop host")
@pytest.mark.parametrize("argv, preset, expected", [
    ([], {}, "l4-v20"),
    (["--deploy-profile", "l4-v18"], {}, "l4-v18"),
    (["--deploy-profile", "t4-v13"], {}, "t4-v13"),
    ([], {"PC_ENGINE": "fast", "PC_FAST_BATCH": "12"}, "env"),
])
def test_desktop_applies_the_profile_before_the_backend_reads_the_environment(tmp_path, monkeypatch, argv, preset,
                                                                               expected):
    root = Path(__file__).resolve().parents[2] / "packaging" / "windows"
    monkeypatch.syspath_prepend(str(root))
    import desktop

    environ = {k: v for k, v in os.environ.items() if k not in deploy_profiles.manual_variables(os.environ)}
    environ.update(preset)
    monkeypatch.setattr(os, "environ", environ)
    seen = {}

    def build_backend(data):
        seen["env"] = dict(os.environ)
        raise RuntimeError("stop before starting the UI")

    monkeypatch.setattr(desktop, "build_backend", build_backend)
    assert desktop.main(["--no-browser", "--data-dir", str(tmp_path), *argv]) == 1
    profile = {} if expected == "env" else deploy_profiles.PROFILES[expected]
    assert {k: seen["env"].get(k) for k in profile} == profile
    if expected == "env":
        assert deploy_profiles.manual_variables(seen["env"]) == sorted(preset)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows desktop host")
def test_desktop_smoke_test_keeps_its_environment(tmp_path, monkeypatch):
    root = Path(__file__).resolve().parents[2] / "packaging" / "windows"
    monkeypatch.syspath_prepend(str(root))
    import desktop

    environ = {k: v for k, v in os.environ.items() if k not in deploy_profiles.manual_variables(os.environ)}
    monkeypatch.setattr(os, "environ", environ)
    seen = {}

    def build_backend(data):
        seen["env"] = dict(os.environ)
        raise RuntimeError("stop")

    monkeypatch.setattr(desktop, "build_backend", build_backend)
    desktop.main(["--data-dir", str(tmp_path), "--smoke-test", str(tmp_path / "r.json")])
    assert deploy_profiles.manual_variables(seen["env"]) == []


# --- Telemetry -------------------------------------------------------------------------------------------------------

def test_timeline_separates_native_launchers(tmp_path, monkeypatch):
    from product_classifier.fast_v2.batching import BatchingQwen

    monkeypatch.setenv("TRITON_CACHE_DIR", str(tmp_path))

    class Compiling(FakeQwen):
        def __init__(self):
            super().__init__(batched=True)
            self.generate_batch = self.compile_then_generate

        def compile_then_generate(self, images, contexts, *, image_limit):
            n = len(self.batch_sizes)
            (tmp_path / f"k{n}.cubin").write_bytes(b"k")
            if n == 0:
                (tmp_path / "launcher.so").write_bytes(b"\x7fELF")
            return self._generate_batch(images, contexts, image_limit=image_limit)

    proxy = BatchingQwen(Compiling(), max_batch=4, max_wait=0.01)
    proxy.generate(None, "fix", image_limit=768)
    proxy.generate(None, "fix again", image_limit=768)
    proxy.close()
    timeline = proxy.stats["timeline"]
    assert [(e["new_kernel_files"], e["new_native_files"]) for e in timeline] == [(2, 1), (1, 0)]


def test_triton_restore_reports_key_time(tmp_path, capsys, monkeypatch):
    from product_classifier.fast_v2 import triton_cache
    from product_classifier.fast_v2.triton_cache import TritonCache

    monkeypatch.setattr(triton_cache, "environment_key", lambda: "0" * 64)  # No torch/CUDA in this test.
    cache = TritonCache(tmp_path / "store", tmp_path / "local")
    modal_background._restore_triton(cache)
    line = capsys.readouterr().out.strip()
    assert line.startswith("PC_FAST_TRITON_CACHE restore ")
    report = json.loads(line.split(" ", 2)[2])
    assert report["status"] == "empty" and report["key_seconds"] >= 0


# --- Packaging: the worker image source set -------------------------------------------------------------------------

def _worker_import_closure(package):
    """Every product_classifier module reachable from the Modal entry point by static imports (module level and
    function level). Optional heavy imports are included: shipping an unused source file is harmless."""
    import ast

    seen, todo = set(), ["modal_app_entry"]
    while todo:
        name = todo.pop()
        if name in seen or not (package / f"{name}.py").exists():
            continue
        seen.add(name)
        base = name.rsplit("/", 1)[0] if "/" in name else ""
        for node in ast.walk(ast.parse((package / f"{name}.py").read_text(encoding="utf-8"))):
            if not isinstance(node, ast.ImportFrom):
                continue
            module = node.module or ""
            if node.level:
                parts = base.split("/") if base else []
                parts = parts[:len(parts) - (node.level - 1)] if node.level > 1 else parts
                prefix = "/".join(parts + module.split(".")) if module else "/".join(parts)
            elif module == "product_classifier" or module.startswith("product_classifier."):
                prefix = module[len("product_classifier"):].lstrip(".").replace(".", "/")
            else:
                continue
            if prefix and (package / f"{prefix}.py").exists():
                todo.append(prefix)
            for alias in node.names:
                candidate = f"{prefix}/{alias.name}" if prefix else alias.name
                if (package / f"{candidate}.py").exists():
                    todo.append(candidate)
            if prefix and (package / prefix / "__init__.py").exists():
                todo.append(f"{prefix}/__init__")
    return seen


def test_packaged_build_ships_every_worker_source_in_its_package_folder():
    import re
    import subprocess

    root = Path(__file__).resolve().parents[2]
    script = (root / "packaging/windows/build.ps1").read_text(encoding="utf-8")
    snippet = re.search(r'\$workerFiles = & \$Python -c "(.*?)"\r?\n', script).group(1).replace("$root", str(root))
    listed = set(subprocess.run([sys.executable, "-c", snippet], check=True, capture_output=True,
                                text=True).stdout.split())
    package = root / "src/product_classifier"
    needed = {f"{name}.py" for name in _worker_import_closure(package)}
    needed |= {"deploy_config.py", "user_messages.py"} | {f"fast_v2/{p.name}" for p in (package / "fast_v2").glob("*.py")}
    assert needed <= listed, sorted(needed - listed)
    assert "dest = 'product_classifier/' + (Split-Path -Parent $file)" in script  # fast_v2/*.py keeps its folder.


@pytest.mark.skipif(sys.platform != "win32", reason="Windows desktop host")
def test_desktop_starts_from_a_source_checkout_without_pythonpath(tmp_path):
    r"""``python packaging\windows\desktop.py`` must not need ``$env:PYTHONPATH = "src"`` (section 20, finding P1),
    and must import this checkout's sources, never another installed copy."""
    import subprocess

    root = Path(__file__).resolve().parents[2]
    probe = ("import runpy, sys; sys.argv = ['desktop.py', '--help']\n"
             "try:\n    runpy.run_path(sys.argv0, run_name='__main__')\nexcept SystemExit as exc:\n"
             "    assert exc.code == 0, exc.code\n"
             "import product_classifier; print(product_classifier.__file__)")
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    done = subprocess.run([sys.executable, "-c", probe.replace("sys.argv0", repr(str(root / "packaging/windows/desktop.py")))],
                          cwd=tmp_path, env=env, capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr[-2000:]
    assert Path(done.stdout.strip().splitlines()[-1]).resolve() == root / "src/product_classifier/__init__.py"
    assert "l4-v20" in done.stdout  # The help names the release profile.


@pytest.mark.parametrize("argv, preset, expected", [
    ([], {}, "l4-v20"),
    (["--deploy-profile", "t4-v13"], {}, "t4-v13"),
    ([], {"PC_ENGINE": "fast"}, "env"),
])
def test_local_ui_entry_point_applies_the_same_profile(tmp_path, monkeypatch, argv, preset, expected):
    """``python -m product_classifier.local_ui`` must express the release configuration too (section 20, finding P1):
    otherwise the optional "Cập nhật AI" offered for a legacy v19 worker deploys the default non-fast image."""
    from product_classifier import local_ui

    environ = {k: v for k, v in os.environ.items() if k not in deploy_profiles.manual_variables(os.environ)}
    environ.update(preset)
    monkeypatch.setattr(os, "environ", environ)
    seen = {}

    def stop(*args, **kwargs):
        seen["env"] = dict(os.environ)
        raise RuntimeError("stop before serving")

    monkeypatch.setattr(local_ui, "build_c05_engine_if_authorized", stop)
    with pytest.raises(RuntimeError, match="stop before serving"):
        local_ui.main(["--work-dir", str(tmp_path / "w"), "--admin-config", str(tmp_path / "cfg" / "admin.json"), *argv])
    profile = {} if expected == "env" else deploy_profiles.PROFILES[expected]
    assert {k: seen["env"].get(k) for k in profile} == profile
    if expected == "env":
        assert deploy_profiles.manual_variables(seen["env"]) == sorted(preset)
