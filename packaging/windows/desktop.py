"""Windows desktop host for the existing localhost UI.

RC.25 Desktop Edition: the unchanged HTML/CSS/JS UI and loopback backend are shown in one native
Edge WebView2 window (pywebview). Without WebView2 the pre-RC.25 launcher + default browser is used.
"""

import argparse
import ctypes
import gc
import json
import logging
import os
import queue
import sys
import threading
import time
import tkinter as tk
import webbrowser
from ctypes import wintypes
from dataclasses import dataclass
from logging.handlers import RotatingFileHandler
from pathlib import Path
from tkinter import filedialog, messagebox, ttk


def _source_checkout_path():
    """``<repo>/src`` when this file runs from a source checkout (not the frozen build), else None.

    Running ``python packaging\\windows\\desktop.py`` used to need ``$env:PYTHONPATH = "src"``; without it the import
    failed, or a different installed copy of ``product_classifier`` could be imported and deploy other worker code.
    The checkout's own sources always win: the worker fingerprint and the deployed image come from these files.
    """
    if getattr(sys, "frozen", False):
        return None
    src = Path(__file__).resolve().parents[2] / "src"
    return src if (src / "product_classifier" / "__init__.py").is_file() else None


_SOURCE = _source_checkout_path()
if _SOURCE is not None and str(_SOURCE) not in sys.path:
    sys.path.insert(0, str(_SOURCE))

from product_classifier import deploy_profiles  # noqa: E402
from product_classifier.local_ui import LocalUIApp, create_server  # noqa: E402
from product_classifier.modal_connection import ConnectionError as ModalConnectionError  # noqa: E402
from product_classifier.modal_onboarding import (  # noqa: E402
    _default_expires_at,
    _sanitize_slug,
    build_profile_scope,
    inspect_workspace,
    parse_it_json_file,
    save_profile_entry,
    verify_credentials_identity,
    write_credentials_atomic,
)
from product_classifier.ui_backend import AdminRemoteConfig, build_managed_modal_engine  # noqa: E402


MUTEX = r"Local\ProductClassifierV2-Desktop-cfa521"
PORTS = range(8595, 8616)
TITLE = "Product Classifier V2"
BUSY_STATES = ("STARTING", "RUNNING", "UNKNOWN")
LOAD_TIMEOUT_SECONDS = 45
PROFILE_WAIT_SECONDS = 15
WEBVIEW2_CLIENTS = (
    "{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}",  # Evergreen runtime
    "{2CD8A007-E189-409D-A2C8-9AF4EF3C72AA}",  # Beta
    "{0D50BFEC-CD6A-4F9A-964C-C7416E3ACB10}",  # Dev
    "{65C35B14-6C1D-4122-AC46-7148CC9D6497}",  # Canary
)
MB_OK, MB_YESNO = 0x0, 0x4
MB_ICONERROR, MB_ICONWARNING, MB_ICONINFORMATION = 0x10, 0x30, 0x40
MB_DEFBUTTON2, MB_TASKMODAL, MB_SETFOREGROUND = 0x100, 0x2000, 0x10000
IDYES = 6
SW_SHOW, SW_RESTORE = 5, 9


def bind_local(app, preferred):
    for port in sorted(PORTS, key=lambda port: port != preferred):
        try:
            return create_server(app, host="127.0.0.1", port=port)
        except OSError as exc:
            if exc.winerror not in (10013, 10048):
                raise
    raise RuntimeError("No local UI port available")


def run_self_check():
    """Verify frozen bundle assets, worker sources, openpyxl, and pinned Modal SDK offline."""
    from importlib.metadata import version

    import certifi
    import modal
    import openpyxl

    from product_classifier.local_ui import INDEX_HTML
    from product_classifier.modal_backend import SDK_VERSION
    from product_classifier.production import WORKER_MODULES, _worker_files, worker_compatibility_sha256

    assert '<html lang="vi">' in INDEX_HTML and 'id="view-dashboard"' in INDEX_HTML
    worker_bundle = _worker_files()
    expected = {f"product_classifier/{name}.py" for name in WORKER_MODULES} | {"c05_worker.py"}
    assert set(worker_bundle) == expected and all(worker_bundle.values())
    assert len(worker_compatibility_sha256()) == 64
    assert version("modal") == SDK_VERSION and hasattr(modal, "Function")
    import aiohttp.web  # Required by modal.token_flow._TokenFlow for official browser auth.
    from modal._image import LATEST_IMAGE_BUILDER_VERSION, LOCAL_REQUIREMENTS_DIR, _base_image_config
    from modal.token_flow import _TokenFlow
    from product_classifier import modal_app_entry
    from product_classifier.modal_app_entry import resolve_package_source_dir

    assert hasattr(aiohttp.web, "Application") and hasattr(_TokenFlow, "start")
    src_dir = resolve_package_source_dir()
    assert (src_dir / "modal_worker.py").is_file() and (src_dir / "modal_app_entry.py").is_file()
    # The Modal image is built from src_dir as plain .py files: the frozen client imports these from its archive, so
    # a source missing here passes every check above and only fails inside the container (section 20, finding P1).
    for name in ("deploy_config.py", "user_messages.py", "fast_v2/__init__.py", "fast_v2/engine.py",
                 "fast_v2/media.py", "fast_v2/triton_cache.py"):
        assert (src_dir / name).is_file(), name
    # Verify packaged Modal SDK builder data files (modal/builder/base-images.json) are readable offline.
    assert (LOCAL_REQUIREMENTS_DIR / "base-images.json").is_file()
    assert (LOCAL_REQUIREMENTS_DIR / f"{LATEST_IMAGE_BUILDER_VERSION}.txt").is_file()
    assert _base_image_config("debian", LATEST_IMAGE_BUILDER_VERSION)
    assert modal_app_entry.image is not None
    assert Path(certifi.where()).is_file()
    assert openpyxl.__version__
    # RC.25 Desktop Edition: pywebview + pythonnet + bundled WebView2 SDK assemblies (runtime itself is OS-provided).
    import clr_loader
    import webview

    webview_lib = Path(webview.__file__).parent / "lib"
    for name in ("Microsoft.Web.WebView2.Core.dll", "Microsoft.Web.WebView2.WinForms.dll",
                 "WebBrowserInterop.x64.dll", "runtimes/win-x64/native/WebView2Loader.dll"):
        assert (webview_lib / name).is_file(), name
    assert (Path(webview.__file__).parent / "js").is_dir()
    assert version("pywebview") == "6.2.1" and clr_loader
    if getattr(sys, "frozen", False):
        assert (Path(sys._MEIPASS) / "app.ico").is_file()
    return 0


def open_native_credential_dialog(root, config_dir: Path, engine, defaults: dict | None = None):
    """OS-native Tkinter dialog for local Modal Token ID/Secret or IT JSON import.

    Raw tokens stay strictly inside the local desktop process and never cross
    the localhost browser HTTP API, browser DOM, or desktop logs.
    """
    defaults = defaults or {}
    if getattr(root, "_cred_dialog", None) is not None and root._cred_dialog.winfo_exists():
        root._cred_dialog.lift()
        root._cred_dialog.focus_force()
        return

    win = tk.Toplevel(root)
    root._cred_dialog = win
    win.title("Chứng thực tài khoản Modal cục bộ (Bảo mật)")
    win.resizable(False, False)
    if root.winfo_viewable():
        win.transient(root)
    else:
        # Desktop Edition: the Tk root is a hidden dialog host; a transient of a withdrawn
        # master stays withdrawn, so keep the dialog visible above the WebView2 window instead.
        win.attributes("-topmost", True)
    win.lift()
    win.focus_force()

    frame = ttk.Frame(win, padding=18)
    frame.pack(fill="both", expand=True)

    ttk.Label(
        frame,
        text="Nhập chứng thực Modal cục bộ (không đi qua trình duyệt)",
        font=("Segoe UI", 11, "bold"),
    ).grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 6))
    ttk.Label(
        frame,
        text=(
            "Chỉ nhập API Token (ak-... / as-...) hoặc chọn tệp JSON do IT cấp. "
            "Không nhập mật khẩu Modal. Tệp lưu cục bộ với quyền chỉ tài khoản Windows hiện tại."
        ),
        wraplength=460,
    ).grid(row=1, column=0, columnspan=2, sticky="w", pady=(0, 12))

    vars_map = {
        "profile_id": tk.StringVar(value=str(defaults.get("profile_id") or "")),
        "token_id": tk.StringVar(),
        "token_secret": tk.StringVar(),
        "modal_app": tk.StringVar(value=str(defaults.get("modal_app") or "pc-c05-v2")),
        "modal_environment": tk.StringVar(value=str(defaults.get("modal_environment") or "main")),
    }
    status_var = tk.StringVar(value="")
    rows = [("Modal Token ID", "token_id", False), ("Modal Token Secret", "token_secret", True)]
    for idx, (label, key, masked) in enumerate(rows, start=2):
        ttk.Label(frame, text=label).grid(row=idx, column=0, sticky="w", pady=3, padx=(0, 10))
        entry = ttk.Entry(frame, textvariable=vars_map[key], width=38, show="*" if masked else "")
        entry.grid(row=idx, column=1, sticky="ew", pady=3)

    row_chk = len(rows) + 2
    status_lbl = ttk.Label(frame, textvariable=status_var, wraplength=460)
    status_lbl.grid(row=row_chk + 2, column=0, columnspan=2, sticky="w", pady=(2, 8))

    def import_json_file():
        selected = filedialog.askopenfilename(
            parent=win,
            title="Chọn tệp chứng thực hoặc hồ sơ JSON do IT cấp",
            filetypes=[("JSON files", "*.json"), ("All files", "*.*")],
        )
        if not selected:
            return
        try:
            parsed = parse_it_json_file(Path(selected))
            tid, tsec = parsed["credentials"]
            vars_map["token_id"].set(tid)
            vars_map["token_secret"].set(tsec)
            prof = parsed.get("profile")
            if isinstance(prof, dict):
                if prof.get("profile_id"):
                    vars_map["profile_id"].set(str(prof["profile_id"]))
                scope = prof.get("scope")
                if isinstance(scope, dict):
                    for field in ("modal_app", "modal_environment"):
                        if scope.get(field):
                            vars_map[field].set(str(scope[field]))
            status_var.set("Đã nạp tệp JSON cục bộ (chưa gửi mạng). Nhấn 'Xác minh & Lưu' để xác thực với Modal.")
        except Exception:
            status_var.set("Tệp JSON không đúng định dạng chứng thực IT hợp lệ.")

    btn_frame = ttk.Frame(frame)
    btn_frame.grid(row=row_chk + 3, column=0, columnspan=2, sticky="e", pady=(6, 0))
    import_btn = ttk.Button(btn_frame, text="Nhập tệp JSON do IT cấp...", command=import_json_file)
    import_btn.pack(side="left", padx=(0, 8))
    save_btn = ttk.Button(btn_frame, text="Xác minh & Lưu hồ sơ")
    save_btn.pack(side="left", padx=(0, 8))
    cancel_btn = ttk.Button(btn_frame, text="Đóng", command=win.destroy)
    cancel_btn.pack(side="left")

    def on_save():
        tid = vars_map["token_id"].get().strip()
        tsec = vars_map["token_secret"].get().strip()
        desired_pid = vars_map["profile_id"].get().strip().lower()
        app_name = vars_map["modal_app"].get().strip().lower()
        env_name = vars_map["modal_environment"].get().strip() or "main"
        if not tid or not tsec:
            status_var.set("Vui lòng nhập đủ Modal Token ID và Token Secret (hoặc chọn tệp JSON do IT cấp).")
            return
        try:
            scope = build_profile_scope(modal_app=app_name, modal_environment=env_name)
        except ModalConnectionError as exc:
            status_var.set(f"Cấu hình phê duyệt chưa hợp lệ ({exc.code}). Không dùng chuỗi giữ chỗ.")
            return
        except Exception:
            status_var.set("Cấu hình hồ sơ (app, môi trường hoặc tên miền ảnh) chưa hợp lệ.")
            return

        save_btn.configure(state="disabled")
        import_btn.configure(state="disabled")
        status_var.set("Đang xác minh danh tính workspace với máy chủ Modal...")

        def _worker():
            try:
                actual_ws = verify_credentials_identity(tid, tsec)
                pid = desired_pid or _sanitize_slug(actual_ws, "modal-account")
                saved = save_profile_entry(
                    config_dir,
                    profile_id=pid,
                    workspace=actual_ws,
                    scope=scope,
                    expires_at=_default_expires_at(),
                    replace=False,
                )
                write_credentials_atomic(config_dir, pid, tid, tsec)
                insp = inspect_workspace(saved, (tid, tsec))
                engine._inspections[pid] = insp

                def _done():
                    vars_map["token_id"].set("")
                    vars_map["token_secret"].set("")
                    messagebox.showinfo(
                        TITLE,
                        (
                            f"Đã xác thực và lưu hồ sơ '{pid}' cho workspace '{actual_ws}'.\n"
                            f"Trạng thái hạ tầng: {insp['readiness_state']}.\n"
                            "Mở lại Cài đặt & Kết nối để chọn hồ sơ."
                        ),
                        parent=win,
                    )
                    win.destroy()

                root.after(0, _done)
            except ModalConnectionError as exc:
                code = exc.code
                root.after(0, lambda: _fail(f"Xác minh hoặc lưu thất bại ({code}). Kiểm tra chứng thực hoặc tên hồ sơ."))
            except Exception:
                root.after(0, lambda: _fail("Không thể xác minh hoặc lưu chứng thực cục bộ."))

        def _fail(msg):
            if win.winfo_exists():
                status_var.set(msg)
                save_btn.configure(state="normal")
                import_btn.configure(state="normal")

        threading.Thread(target=_worker, daemon=True).start()

    save_btn.configure(command=on_save)
    if not root.winfo_viewable():
        # Desktop Edition: no visible Tk master to sit on, so centre the dialog on the screen.
        win.update_idletasks()
        x = max(0, (win.winfo_screenwidth() - win.winfo_reqwidth()) // 2)
        y = max(0, (win.winfo_screenheight() - win.winfo_reqheight()) // 3)
        win.geometry(f"+{x}+{y}")


@dataclass
class Backend:
    """The single local backend (engine + LocalUIApp + loopback HTTP server) shared by both front ends."""

    data_dir: Path
    config_dir: Path
    engine: object
    app: LocalUIApp
    server: object = None
    thread: threading.Thread | None = None
    url: str = ""


def process_uptime() -> float:
    """Seconds since this process was created (Windows clock), for startup measurements; -1 if unavailable."""
    try:
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.GetCurrentProcess.restype = wintypes.HANDLE
        kernel.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
        times = [wintypes.FILETIME() for _ in range(4)]
        if not kernel.GetProcessTimes(kernel.GetCurrentProcess(), *(ctypes.byref(t) for t in times)):
            return -1.0
        now = wintypes.FILETIME()
        kernel.GetSystemTimePreciseAsFileTime(ctypes.byref(now))
        ticks = lambda t: (t.dwHighDateTime << 32) | t.dwLowDateTime  # noqa: E731
        return round((ticks(now) - ticks(times[0])) / 1e7, 3)
    except (OSError, AttributeError):
        return -1.0


def build_backend(data_dir: Path) -> Backend:
    config_dir = data_dir / "config"
    config_dir.mkdir(parents=True, exist_ok=True)
    work = data_dir / "jobs"
    engine = build_managed_modal_engine(work, config_dir)
    app = LocalUIApp(work, admin_config=AdminRemoteConfig(provider="modal", auto_resume=False),
                     classification_engine=engine)
    return Backend(data_dir=data_dir, config_dir=config_dir, engine=engine, app=app)


def start_backend(backend: Backend) -> Backend:
    """Bind the loopback UI (sticky port), serve it, and reconnect a saved Modal session in the background."""
    port_path = backend.data_dir / "port.txt"
    try:
        preferred = int(port_path.read_text(encoding="ascii").strip())
    except (ValueError, OSError):
        preferred = PORTS.start
    server = bind_local(backend.app, preferred)
    port = server.server_address[1]
    backend.server = server
    backend.url = f"http://127.0.0.1:{port}"
    backend.thread = threading.Thread(target=server.serve_forever, daemon=True, name="pcv2-http")
    backend.thread.start()
    threading.Thread(target=backend.app.restore_modal_session, daemon=True, name="pcv2-restore").start()
    try:
        port_path.write_text(str(port), encoding="ascii")
    except OSError:
        pass  # A sticky port only keeps the WebView origin (theme storage) stable; not required.
    logging.info("UI started on loopback port %d (%.2f s after process start)", port, process_uptime())
    return backend


def stop_backend(backend: Backend) -> None:
    server, backend.server = backend.server, None
    if server is None:
        return
    server.shutdown()
    server.server_close()
    if backend.thread is not None:
        backend.thread.join(timeout=5)
    logging.info("UI stopped; remote attempts, if any, were not cancelled")


def demo_running(app) -> bool:
    return any(job["state"] == "RUNNING" for job in app.list_demo_jobs())


def busy_cloud_jobs(app) -> int:
    """Count Cloud (Modal) sessions that may still be running remotely; closing the app never cancels them."""
    try:
        jobs = app.list_engine_jobs()
    except Exception:
        return 0
    return sum(1 for job in jobs if job.get("state") in BUSY_STATES)


def message_box(text: str, flags: int, owner=None) -> int:
    """Native Win32 message box: safe on any thread (pumps its own loop), no Tk or WinForms required."""
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.MessageBoxW.argtypes = [wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.UINT]
    user32.MessageBoxW.restype = ctypes.c_int
    if owner is None:
        flags |= MB_TASKMODAL
    return user32.MessageBoxW(owner, text, TITLE, flags | MB_SETFOREGROUND)


def focus_existing_window() -> bool:
    """Bring the running instance's main window (Desktop window or fallback launcher) to the foreground."""
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
    user32.FindWindowW.restype = wintypes.HWND
    hwnd = user32.FindWindowW(None, TITLE)
    if not hwnd:
        return False
    user32.ShowWindow(hwnd, SW_RESTORE if user32.IsIconic(hwnd) else SW_SHOW)
    user32.SetForegroundWindow(hwnd)
    return True


def webview2_runtime_version() -> str | None:
    """Installed Microsoft Edge WebView2 Runtime version (stable/beta/dev/canary), or None."""
    import winreg

    for client in WEBVIEW2_CLIENTS:
        for hive, base in ((winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients"),
                           (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\EdgeUpdate\Clients"),
                           (winreg.HKEY_CURRENT_USER, r"Software\Microsoft\EdgeUpdate\Clients")):
            try:
                with winreg.OpenKey(hive, rf"{base}\{client}") as key:
                    version = str(winreg.QueryValueEx(key, "pv")[0])
            except OSError:
                continue
            if version and version != "0.0.0.0":
                return version
    return None


def wait_for_webview_profile(storage: Path, timeout: float = PROFILE_WAIT_SECONDS) -> bool:
    """Wait until WebView2 processes of a just-closed instance release the profile lock (fast close/reopen).

    Chromium holds ``EBWebView/lockfile`` open exclusively while its browser process lives; starting a new
    WebView2 on the same profile before that fails with 0x800700AA. Returns False if still locked.
    """
    lock = storage / "EBWebView" / "lockfile"
    deadline = time.monotonic() + timeout
    while True:
        try:
            with open(lock, "ab"):
                return True
        except FileNotFoundError:
            return True
        except OSError:
            if time.monotonic() > deadline:
                logging.warning("WebView2 profile still locked after %.0f s", timeout)
                return False
            time.sleep(0.25)


class WebViewUnavailable(RuntimeError):
    """The Desktop window cannot be shown here; the caller falls back to the browser launcher."""


class DialogHost:
    """Hidden Tk root on its own thread, hosting the native Modal credential dialog next to WebView2."""

    def __init__(self, icon: Path | None = None):
        self._icon = icon
        self._queue: queue.Queue = queue.Queue()
        self._ready = threading.Event()
        self.root = None
        self._thread = threading.Thread(target=self._run, daemon=True, name="pcv2-dialogs")

    def start(self) -> "DialogHost":
        self._thread.start()
        self._ready.wait(10)
        return self

    def _run(self) -> None:
        try:
            root = tk.Tk()
            root.withdraw()
            root.title("Product Classifier V2 dialogs")  # Distinct from TITLE: single-instance focus finds the main window.
            if self._icon is not None and self._icon.is_file():
                root.iconbitmap(default=str(self._icon))
            self.root = root
        except Exception as exc:
            logging.error("Native dialog host unavailable (%s)", type(exc).__name__)
            return
        finally:
            self._ready.set()

        def pump():
            while True:
                try:
                    task = self._queue.get_nowait()
                except queue.Empty:
                    break
                if task is None:
                    root.quit()
                    return
                try:
                    task(root)
                except Exception as exc:  # Never log dialog contents (may hold tokens).
                    logging.error("Native dialog failed (%s)", type(exc).__name__)
            root.after(100, pump)

        root.after(100, pump)
        try:
            root.mainloop()
        finally:
            # Tcl objects must die on the thread that created them, or the interpreter aborts the process
            # ("Tcl_AsyncDelete: async handler deleted by the wrong thread"): drop every reference here.
            self.root = None
            try:
                root.destroy()
            except tk.TclError:
                pass
            del root, pump
            gc.collect()

    def submit(self, task) -> bool:
        if self.root is None or not self._thread.is_alive():
            return False
        self._queue.put(task)
        return True

    def stop(self) -> None:
        if self._thread.is_alive():
            self._queue.put(None)
            self._thread.join(timeout=5)


SMOKE_JS = r"""
(async () => {
  const out = {title: document.title, href: location.href,
               has_dashboard: !!document.getElementById("view-dashboard"),
               has_file_input: !!document.getElementById("fileInput"),
               styles_loaded: Array.from(document.styleSheets).some(s => { try { return s.cssRules.length > 50; } catch (_) { return false; } })};
  try { localStorage.setItem("pcv2_smoke", "1"); out.local_storage = localStorage.getItem("pcv2_smoke") === "1"; localStorage.removeItem("pcv2_smoke"); }
  catch (_) { out.local_storage = false; }
  const csv = "﻿provider;title;product_type;size;thumbnail;designs\n" +
              "Synthetic;Smoke Row A;Poster;A4;;https://images.example.invalid/a.png\n" +
              "Synthetic;Smoke Row B;Mug;11oz;;https://images.example.invalid/b.png\n";
  const b64 = btoa(unescape(encodeURIComponent(csv)));
  const post = (path, body) => fetch(path, {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)});
  const up = await (await post("/api/validate", {filename: "desktop_smoke.csv", content_b64: b64})).json();
  out.upload_rows = up.row_count; out.upload_job = !!up.job_id;
  if (up.job_id) {
    await post("/api/start-demo", {job_id: up.job_id});
    let job = null;
    for (let i = 0; i < 100; i++) {
      const jobs = (await (await fetch("/api/demo/jobs")).json()).jobs || [];
      job = jobs.find(j => j.job_id === up.job_id);
      if (job && job.state === "COMPLETED" && job.export_ready) break;
      await new Promise(r => setTimeout(r, 100));
    }
    out.demo_state = job && job.state;
    const keys = Object.keys((job && job.export_files) || {});
    out.export_keys = keys;
    if (keys.length) {
      const resp = await fetch(`/api/export/demo/${encodeURIComponent(up.job_id)}/${encodeURIComponent(keys[0])}`);
      out.download_status = resp.status;
      out.download_disposition = resp.headers.get("Content-Disposition");
      out.download_bytes = (await resp.arrayBuffer()).byteLength;
    }
  }
  return out;
})()
"""


def run_webview(backend: Backend, *, smoke_path: Path | None = None) -> None:
    """Show the existing HTML/CSS/JS UI in one native Edge WebView2 window until the user closes it.

    Raises WebViewUnavailable (before or instead of a usable window) so the caller can fall back to the
    browser launcher on the same backend. Never cancels remote work on close.
    """
    runtime_version = webview2_runtime_version()
    if runtime_version is None:
        raise WebViewUnavailable("Microsoft Edge WebView2 Runtime not installed")
    try:
        import webview
        from webview.guilib import initialize
        from webview.menu import Menu, MenuAction, MenuSeparator

        if initialize("edgechromium").renderer != "edgechromium":
            raise WebViewUnavailable("WebView2 renderer not selected")
    except WebViewUnavailable:
        raise
    except Exception as exc:  # pythonnet/.NET Framework missing or broken.
        raise WebViewUnavailable(f"pywebview unavailable ({type(exc).__name__})") from exc
    logging.info("Desktop window: Edge WebView2 Runtime %s", runtime_version)

    webview.settings["ALLOW_DOWNLOADS"] = True  # Native "Save as" dialog for every export download.
    webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = True  # Modal sign-in pages open in the default browser.
    icon = Path(sys._MEIPASS) / "app.ico" if getattr(sys, "frozen", False) else None
    dialogs = DialogHost(icon).start()
    if dialogs.root is not None:
        backend.engine.set_native_credential_opener(lambda meta: dialogs.submit(
            lambda root, m=dict(meta): open_native_credential_dialog(root, backend.config_dir, backend.engine, m)))
    else:
        backend.engine.set_native_credential_opener(None)

    loaded = threading.Event()
    startup = {}
    outcome = {"fallback": None}
    window_ref = {}

    def owner_hwnd():
        try:
            return wintypes.HWND(int(window_ref["window"].native.Handle.ToInt64()))
        except Exception:
            return None

    def open_credentials():
        if not dialogs.submit(lambda root: open_native_credential_dialog(root, backend.config_dir, backend.engine)):
            message_box("Không mở được hộp thoại chứng thực cục bộ. Xem desktop.log.", MB_OK | MB_ICONERROR,
                        owner_hwnd())

    def open_data_folder():
        os.startfile(str(backend.data_dir))

    def open_in_browser():
        webbrowser.open(backend.url)

    def reload_ui():
        window_ref["window"].load_url(backend.url)

    def exit_app():
        window_ref["window"].destroy()  # Goes through the same close guard as the title-bar X.

    menu = [Menu("Ứng dụng", [
        MenuAction("Chứng thực Modal (cục bộ)...", open_credentials),
        MenuAction("Mở thư mục dữ liệu", open_data_folder),
        MenuSeparator(),
        MenuAction("Tải lại giao diện", reload_ui),
        MenuAction("Mở giao diện trong trình duyệt", open_in_browser),
        MenuSeparator(),
        MenuAction("Thoát ứng dụng", exit_app),
    ])]

    def on_closing():
        if outcome["fallback"] or smoke_path is not None:
            return True
        owner = owner_hwnd()
        if demo_running(backend.app):
            message_box("Phiên Demo đang chạy. Chờ phiên Demo hoàn tất rồi thoát ứng dụng.",
                        MB_OK | MB_ICONINFORMATION, owner)
            return False
        busy = busy_cloud_jobs(backend.app)
        if busy:
            answer = message_box(
                f"Có {busy} phiên Cloud đang chạy hoặc chưa xác định trạng thái trên Modal.\n\n"
                "Thoát ứng dụng KHÔNG hủy phiên: Modal tiếp tục xử lý (và tiếp tục tính phí) đến khi xong "
                "hoặc được Tạm dừng. Mở lại ứng dụng để tự kết nối lại, theo dõi và tải kết quả.\n\n"
                "Vẫn thoát ứng dụng?",
                MB_YESNO | MB_ICONWARNING | MB_DEFBUTTON2, owner)
            if answer != IDYES:
                return False
        return True

    def on_loaded():
        if not loaded.is_set():
            startup["ui_loaded_seconds"] = process_uptime()
            logging.info("Desktop window: UI loaded %.2f s after process start", startup["ui_loaded_seconds"])
        loaded.set()

    init_failed = threading.Event()

    class _InitFailure(logging.Handler):
        # pywebview only logs a failed CoreWebView2 initialisation and leaves a blank window: fall back at once.
        def emit(self, record):
            if "WebView2 initialization failed" in record.getMessage():
                init_failed.set()

    failure_hook = _InitFailure(level=logging.ERROR)
    logging.getLogger("pywebview").addHandler(failure_hook)

    def watchdog():
        deadline = time.monotonic() + LOAD_TIMEOUT_SECONDS
        while not loaded.wait(0.25):
            if init_failed.is_set() or time.monotonic() > deadline:
                outcome["fallback"] = ("WebView2 initialization failed" if init_failed.is_set()
                                       else "WebView2 did not load the UI in time")
                logging.warning("Desktop window unusable: %s", outcome["fallback"])
                window_ref["window"].destroy()
                return

    def smoke():
        if not loaded.wait(LOAD_TIMEOUT_SECONDS):
            return  # Watchdog records the failure.
        report = {"renderer": "edgechromium", "webview2_runtime": runtime_version, **startup}
        try:
            time.sleep(1.0)  # Let app.js finish its first render.
            done, result = threading.Event(), {}
            window_ref["window"].evaluate_js(SMOKE_JS, lambda value: (result.update(value or {}), done.set()))
            report["completed"] = done.wait(60)
            report.update(result)
            report["window_title"] = window_ref["window"].title
        except Exception as exc:
            report["error"] = type(exc).__name__
        smoke_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        window_ref["window"].destroy()

    window = webview.create_window(
        TITLE, backend.url, width=1366, height=860, min_size=(1024, 640), resizable=True,
        text_select=True, zoomable=True, background_color="#0B1117", menu=menu,
    )
    window_ref["window"] = window
    window.events.closing += on_closing
    window.events.loaded += on_loaded
    window.events.shown += lambda: threading.Thread(target=watchdog, daemon=True, name="pcv2-watchdog").start()
    if smoke_path is not None:
        window.events.shown += lambda: threading.Thread(target=smoke, daemon=True, name="pcv2-smoke").start()
    storage = backend.data_dir / "webview2"
    storage.mkdir(parents=True, exist_ok=True)
    wait_for_webview_profile(storage)
    try:
        # Persistent profile under the data dir: keeps theme (localStorage) and WebView2 cache out of the install dir.
        webview.start(gui="edgechromium", private_mode=False, storage_path=str(storage), debug=False)
    except Exception as exc:
        if loaded.is_set() and not outcome["fallback"]:
            raise
        raise WebViewUnavailable(f"WebView2 window failed ({type(exc).__name__})") from exc
    finally:
        logging.getLogger("pywebview").removeHandler(failure_hook)
        dialogs.stop()
        backend.engine.set_native_credential_opener(None)
    if outcome["fallback"]:
        raise WebViewUnavailable(outcome["fallback"])
    logging.info("Desktop window closed")


def desktop(root, data_dir, open_browser, backend: Backend | None = None):
    """Fallback launcher (pre-RC.25 behaviour): small Tk window that opens the UI in the default browser."""
    owns_backend = backend is None
    if owns_backend:
        backend = start_backend(build_backend(data_dir))
    config_dir, engine, app, url = backend.config_dir, backend.engine, backend.app, backend.url
    engine.set_native_credential_opener(
        lambda meta: root.after(0, lambda m=meta: open_native_credential_dialog(root, config_dir, engine, m))
    )
    try:
        root.title(TITLE)
        root.resizable(False, False)
        if getattr(sys, "frozen", False):
            ico = Path(sys._MEIPASS) / "app.ico"
            if ico.is_file():
                root.iconbitmap(str(ico))
        frame = ttk.Frame(root, padding=22)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text=TITLE, font=("Segoe UI", 16, "bold")).pack(anchor="w")
        ttk.Label(frame, text=url).pack(anchor="w", pady=(8, 16))
        ttk.Button(frame, text="Mở giao diện", command=lambda: webbrowser.open(url)).pack(side="left", padx=(0, 10))
        ttk.Button(
            frame,
            text="Chứng thực Modal",
            command=lambda: open_native_credential_dialog(root, config_dir, engine),
        ).pack(side="left", padx=(0, 10))
        ttk.Button(frame, text="Thư mục dữ liệu", command=lambda: os.startfile(str(data_dir))).pack(side="left", padx=(0, 10))

        def close():
            if demo_running(app):
                messagebox.showinfo(TITLE, "Chờ phiên Demo hoàn tất rồi thoát ứng dụng.", parent=root)
                return
            root.quit()

        ttk.Button(frame, text="Thoát ứng dụng", command=close).pack(side="left")
        root.protocol("WM_DELETE_WINDOW", close)
        root.deiconify()
        if open_browser:
            root.after(0, lambda: webbrowser.open(url))
        root.mainloop()
    finally:
        engine.set_native_credential_opener(None)
        if owns_backend:
            stop_backend(backend)


def run_browser_launcher(backend: Backend, open_browser: bool) -> None:
    root = tk.Tk()
    root.withdraw()
    try:
        desktop(root, backend.data_dir, open_browser, backend=backend)
    finally:
        root.destroy()


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--no-browser", action="store_true",
                        help="Fallback launcher only: do not open the browser automatically; no startup dialogs")
    parser.add_argument("--browser", action="store_true",
                        help="Use the pre-RC.25 launcher + default browser instead of the Desktop window")
    parser.add_argument("--data-dir", type=Path, default=None, help="Override writable runtime data directory")
    parser.add_argument("--self-check", action="store_true", help="Run offline frozen bundle integrity check and exit")
    parser.add_argument("--smoke-test", type=Path, default=None, metavar="REPORT_JSON",
                        help="QA: open the Desktop window, exercise the UI on synthetic Demo data, write a report, exit")
    parser.add_argument("--deploy-profile", default=None, metavar="NAME", choices=sorted(deploy_profiles.PROFILES),
                        help="Worker deployment profile for this run (default: config/deploy-profile.json, else "
                             f"{deploy_profiles.RELEASE_PROFILE}); ignored when PC_* deployment variables are set")
    args = parser.parse_args(argv)
    if args.smoke_test is not None and args.data_dir is None:
        parser.error("--smoke-test requires --data-dir (never runs against the real data directory)")
    if args.self_check:
        try:
            return run_self_check()
        except Exception as exc:
            sys.stderr.write(f"Self-check failed ({type(exc).__name__}): {exc}\n")
            return 1
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
    kernel.CreateMutexW.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    ctypes.set_last_error(0)
    # QA smoke runs use their own data dir and lock so they never touch or block a real instance.
    guard = kernel.CreateMutexW(None, False, MUTEX if args.smoke_test is None else MUTEX + "-smoke")
    duplicate = ctypes.get_last_error() == 183
    quiet = args.no_browser or args.smoke_test is not None
    try:
        if not guard:
            raise OSError("Application lock unavailable")
        if duplicate:
            if args.smoke_test is None and not focus_existing_window() and not quiet:
                message_box("Ứng dụng đang chạy. Dùng cửa sổ Product Classifier V2 hiện có.", MB_OK | MB_ICONINFORMATION)
            return 2
        data = args.data_dir if args.data_dir is not None else Path(os.environ["LOCALAPPDATA"]) / "ProductClassifierV2"
        data.mkdir(parents=True, exist_ok=True)
        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
                            handlers=[RotatingFileHandler(data / "desktop.log", maxBytes=256_000,
                                                          backupCount=2, encoding="utf-8")])
        if args.smoke_test is None:  # QA smoke runs (Demo data, own data dir) keep their environment untouched.
            # Release configuration without PowerShell variables (PERFORMANCE_OPTIMIZATION.md section 19): applied
            # before anything reads the environment, so digest, Update AI and the connection check use it as is.
            deploy_profiles.apply_desktop_profile(os.environ, requested=args.deploy_profile, config_dir=data / "config",
                                                logger=logging.getLogger("desktop"))
        backend = start_backend(build_backend(data))
        try:
            if not args.browser:
                try:
                    run_webview(backend, smoke_path=args.smoke_test)
                    return 0
                except WebViewUnavailable as exc:
                    logging.warning("Desktop window unavailable (%s); using browser launcher", exc)
                    if args.smoke_test is not None:
                        args.smoke_test.write_text(json.dumps({"fallback": str(exc)}), encoding="utf-8")
                        return 3
                    if not args.no_browser:
                        message_box(
                            "Không mở được cửa sổ Desktop (cần Microsoft Edge WebView2 Runtime).\n"
                            "Ứng dụng sẽ mở giao diện trong trình duyệt mặc định như các bản trước.",
                            MB_OK | MB_ICONWARNING)
            run_browser_launcher(backend, open_browser=not args.no_browser)
            return 0
        finally:
            stop_backend(backend)
    except Exception as exc:
        logging.error("Desktop startup or shutdown failed (%s)", type(exc).__name__)
        if not quiet:
            message_box("Không thể chạy ứng dụng. Xem desktop.log trong %LOCALAPPDATA%\\ProductClassifierV2.",
                        MB_OK | MB_ICONERROR)
        return 1
    finally:
        if guard:
            kernel.CloseHandle(guard)


if __name__ == "__main__":
    raise SystemExit(main())
