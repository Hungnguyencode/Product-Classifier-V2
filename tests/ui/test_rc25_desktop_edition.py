"""RC.25 Desktop Edition: offline tests for the WebView2 host lifecycle in packaging/windows/desktop.py.

No window is opened here (the real WebView2 window is covered by ``--smoke-test`` and
``tests/ui/desktop_e2e_harness.py``). No network, Modal, GPU or customer data.
"""

from __future__ import annotations

import ctypes
import hashlib
import json
import subprocess
import sys
import threading
import uuid
from ctypes import wintypes
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
PACKAGING = ROOT / "packaging" / "windows"
if str(PACKAGING) not in sys.path:
    sys.path.insert(0, str(PACKAGING))

import desktop  # noqa: E402

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows desktop host")


class _App:
    def __init__(self, demo=(), engine=(), engine_error=False):
        self._demo, self._engine, self._engine_error = list(demo), list(engine), engine_error

    def list_demo_jobs(self):
        return self._demo

    def list_engine_jobs(self):
        if self._engine_error:
            raise OSError("disk")
        return self._engine


def test_busy_cloud_jobs_counts_only_possibly_running_remote_sessions():
    app = _App(engine=[{"state": s} for s in ("RUNNING", "STARTING", "UNKNOWN", "COMPLETED", "FAILED", "INTERRUPTED")])
    assert desktop.busy_cloud_jobs(app) == 3
    assert desktop.busy_cloud_jobs(_App(engine_error=True)) == 0  # Never blocks exit on a read error.
    assert desktop.demo_running(_App(demo=[{"state": "RUNNING"}])) is True
    assert desktop.demo_running(_App(demo=[{"state": "COMPLETED"}])) is False


def test_backend_lifecycle_sticky_port_and_clean_shutdown(tmp_path, monkeypatch):
    backend = desktop.start_backend(desktop.build_backend(tmp_path))
    try:
        port = int((tmp_path / "port.txt").read_text(encoding="ascii"))
        assert backend.url == f"http://127.0.0.1:{port}"
        assert (tmp_path / "config").is_dir() and (tmp_path / "jobs").is_dir()
        import urllib.request

        with urllib.request.urlopen(backend.url + "/", timeout=5) as resp:
            assert resp.status == 200 and b'id="view-dashboard"' in resp.read()
    finally:
        desktop.stop_backend(backend)
    assert backend.server is None
    desktop.stop_backend(backend)  # Idempotent.


def test_run_webview_refuses_without_webview2_runtime(tmp_path, monkeypatch):
    monkeypatch.setattr(desktop, "webview2_runtime_version", lambda: None)
    with pytest.raises(desktop.WebViewUnavailable, match="WebView2 Runtime"):
        desktop.run_webview(desktop.Backend(tmp_path, tmp_path, object(), _App()))


def test_webview2_runtime_detection_reads_registry_version():
    version = desktop.webview2_runtime_version()
    assert version is None or all(part.isdigit() for part in version.split("."))


def _locked(path: Path):
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                                   wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    kernel.CreateFileW.restype = wintypes.HANDLE
    handle = kernel.CreateFileW(str(path), 0xC0000000, 0, None, 4, 0x80, None)  # No sharing, like Chromium.
    assert handle not in (None, wintypes.HANDLE(-1).value)
    return handle, kernel


def test_wait_for_webview_profile_waits_for_lingering_lock(tmp_path):
    assert desktop.wait_for_webview_profile(tmp_path, timeout=0.1) is True  # No profile yet.
    lock = tmp_path / "EBWebView" / "lockfile"
    lock.parent.mkdir(parents=True)
    handle, kernel = _locked(lock)
    try:
        assert desktop.wait_for_webview_profile(tmp_path, timeout=0.5) is False
        threading.Timer(0.5, kernel.CloseHandle, args=(handle,)).start()
        assert desktop.wait_for_webview_profile(tmp_path, timeout=5) is True
    finally:
        kernel.CloseHandle(handle)


def test_dialog_host_runs_tasks_on_its_own_tk_thread_and_stops():
    host = desktop.DialogHost().start()
    try:
        assert host.root is not None
        seen = threading.Event()
        info = []
        # Only touch Tk from its own thread (as the production credential dialog does).
        assert host.submit(lambda root: (info.append((threading.current_thread().name, root.winfo_viewable())),
                                         seen.set()))
        assert seen.wait(5) and info == [("pcv2-dialogs", 0)]  # Hidden host; the dialog is made topmost instead.
    finally:
        host.stop()
    assert not host._thread.is_alive() and host.root is None
    assert host.submit(lambda root: None) is False


def _main_with(monkeypatch, tmp_path, argv, *, webview_error=None):
    calls = {"launcher": [], "boxes": [], "webview": 0}
    monkeypatch.setattr(desktop, "MUTEX", rf"Local\ProductClassifierV2-test-{uuid.uuid4().hex}")

    def fake_webview(backend, smoke_path=None):
        calls["webview"] += 1
        if webview_error:
            raise desktop.WebViewUnavailable(webview_error)

    monkeypatch.setattr(desktop, "run_webview", fake_webview)
    monkeypatch.setattr(desktop, "run_browser_launcher", lambda backend, open_browser: calls["launcher"].append(open_browser))
    monkeypatch.setattr(desktop, "message_box", lambda text, flags, owner=None: calls["boxes"].append(text) or 1)
    # main() applies the deploy profile (PC_ENGINE, PC_FAST_*, PC_RECOVERY_POLICY) to the process environment; keep
    # it out of the tests that run after this one.
    monkeypatch.setattr(desktop.os, "environ", desktop.os.environ.copy())
    code = desktop.main(argv + ["--data-dir", str(tmp_path)])
    return code, calls


def test_main_uses_desktop_window_and_never_the_browser_when_webview2_works(monkeypatch, tmp_path, caplog):
    caplog.set_level("INFO")
    code, calls = _main_with(monkeypatch, tmp_path, [])
    assert (code, calls["webview"], calls["launcher"], calls["boxes"]) == (0, 1, [], [])
    assert "remote attempts, if any, were not cancelled" in caplog.text  # Backend stopped; Cloud work untouched.


def test_main_falls_back_to_browser_launcher_when_webview2_unavailable(monkeypatch, tmp_path, caplog):
    caplog.set_level("INFO")
    code, calls = _main_with(monkeypatch, tmp_path, [], webview_error="Microsoft Edge WebView2 Runtime not installed")
    assert code == 0 and calls["launcher"] == [True]
    assert len(calls["boxes"]) == 1 and "trình duyệt" in calls["boxes"][0]
    assert "using browser launcher" in caplog.text


def test_main_browser_flag_and_quiet_fallback(monkeypatch, tmp_path):
    code, calls = _main_with(monkeypatch, tmp_path, ["--browser", "--no-browser"])
    assert (code, calls["webview"], calls["launcher"], calls["boxes"]) == (0, 0, [False], [])
    code, calls = _main_with(monkeypatch, tmp_path, ["--no-browser"], webview_error="x")
    assert (code, calls["launcher"], calls["boxes"]) == (0, [False], [])


def test_main_smoke_reports_fallback_instead_of_opening_browser(monkeypatch, tmp_path):
    report = tmp_path / "smoke.json"
    code, calls = _main_with(monkeypatch, tmp_path, ["--smoke-test", str(report)], webview_error="no runtime")
    assert code == 3 and calls["launcher"] == [] and json.loads(report.read_text())["fallback"] == "no runtime"


def test_smoke_test_requires_separate_data_dir():
    with pytest.raises(SystemExit):
        desktop.main(["--smoke-test", "report.json"])


def test_second_instance_focuses_existing_window_and_exits(monkeypatch, tmp_path):
    name = rf"Local\ProductClassifierV2-test-{uuid.uuid4().hex}"
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
    kernel.CreateMutexW.restype = wintypes.HANDLE
    first = kernel.CreateMutexW(None, False, name)
    try:
        monkeypatch.setattr(desktop, "MUTEX", name)
        focused, boxes = [], []
        monkeypatch.setattr(desktop, "focus_existing_window", lambda: focused.append(1) or True)
        monkeypatch.setattr(desktop, "message_box", lambda *a, **k: boxes.append(a))
        monkeypatch.setattr(desktop, "start_backend", lambda b: pytest.fail("must not start a second backend"))
        assert desktop.main(["--data-dir", str(tmp_path)]) == 2
        assert focused == [1] and boxes == []
        monkeypatch.setattr(desktop, "focus_existing_window", lambda: False)
        assert desktop.main(["--data-dir", str(tmp_path)]) == 2
        assert len(boxes) == 1  # Window not found yet: tell the user instead of starting twice.
    finally:
        kernel.CloseHandle(first)


def test_installer_and_app_share_the_same_single_instance_mutex():
    nsi = (PACKAGING / "setup.nsi").read_text(encoding="utf-8")
    assert desktop.MUTEX in nsi and desktop.MUTEX == r"Local\ProductClassifierV2-Desktop-cfa521"


def test_desktop_edition_does_not_touch_worker_or_ui_sources():
    """Desktop Edition is packaging-only: worker/bundle fingerprints and UI assets stay byte-identical to RC.23."""
    base = "16d052e"
    # The Desktop Edition commit itself; later deliberate worker releases (fast engine) are checked elsewhere.
    changed = subprocess.run(["git", "-C", str(ROOT), "diff", "--name-only", base, "236f259", "--", "src"],
                             capture_output=True, text=True, check=True).stdout.split()
    assert changed == []
    from product_classifier.production import LEGACY_WORKER_BUNDLE_SHA256

    # RC.25's deployed worker stays an accepted legacy fingerprint after the deliberate fast-engine release.
    rc25 = "39f90a4ee65a732ce7bb487b6d9b3f47b0013f30a2fb6157d691533f3c73f4bd"
    assert LEGACY_WORKER_BUNDLE_SHA256[rc25] == "f0393884a4070175c335d97229ef5748865faefd6a507f75529db4bcebaf32d8"
    for name in ("index.html", "app.js", "styles.css"):
        # The Desktop Edition commit itself, like ``changed`` above: later deliberate UI releases (section 16:
        # confirmed "Bỏ phiên") are covered by their own tests and must not make this packaging guard fail.
        show = lambda rev: subprocess.run(  # noqa: E731
            ["git", "-C", str(ROOT), "show", f"{rev}:src/product_classifier/ui_assets/{name}"],
            capture_output=True, check=True).stdout
        current, original = show("236f259"), show(base)
        assert hashlib.sha256(current.replace(b"\r\n", b"\n")).digest() == hashlib.sha256(original.replace(b"\r\n", b"\n")).digest()
