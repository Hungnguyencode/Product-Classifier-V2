"""Windows desktop host for the existing localhost UI."""

import argparse
import ctypes
import logging
import os
import sys
import threading
import tkinter as tk
import webbrowser
from ctypes import wintypes
from logging.handlers import RotatingFileHandler
from pathlib import Path
from tkinter import messagebox, ttk

from product_classifier.local_ui import LocalUIApp, create_server
from product_classifier.ui_backend import AdminRemoteConfig, build_c05_engine_if_authorized


MUTEX = r"Local\ProductClassifierV2-Desktop-cfa521"
PORTS = range(8595, 8616)
TITLE = "Product Classifier V2"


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
    from product_classifier.production import WORKER_MODULES, _worker_files

    assert '<html lang="vi">' in INDEX_HTML and 'id="view-dashboard"' in INDEX_HTML
    worker_bundle = _worker_files()
    expected = {f"product_classifier/{name}.py" for name in WORKER_MODULES} | {"c05_worker.py"}
    assert set(worker_bundle) == expected and all(worker_bundle.values())
    assert version("modal") == SDK_VERSION and hasattr(modal, "Function")
    assert Path(certifi.where()).is_file()
    assert openpyxl.__version__
    if getattr(sys, "frozen", False):
        assert (Path(sys._MEIPASS) / "app.ico").is_file()
    return 0


def desktop(root, data_dir, open_browser):
    config_path = data_dir / "config" / "admin.json"
    config_path.parent.mkdir(parents=True, exist_ok=True)
    config = AdminRemoteConfig()
    if config_path.is_file():
        try:
            config = AdminRemoteConfig.load(config_path)
        except (OSError, OverflowError, TypeError, ValueError) as exc:
            logging.warning("Invalid admin.json ignored (%s); falling back to Demo mode", type(exc).__name__)
    work = data_dir / "jobs"
    engine = build_c05_engine_if_authorized(config, work)
    app = LocalUIApp(work, admin_config=config, classification_engine=engine,
                     engine_poll_interval=config.poll_interval_seconds)
    port_path = data_dir / "port.txt"
    try:
        preferred = int(port_path.read_text(encoding="ascii").strip())
    except (ValueError, FileNotFoundError):
        preferred = PORTS.start
    with bind_local(app, preferred) as server:
        port = server.server_address[1]
        url = f"http://127.0.0.1:{port}"
        root.title(TITLE)
        root.resizable(False, False)
        if getattr(sys, "frozen", False):
            ico = Path(sys._MEIPASS) / "app.ico"
            if ico.is_file():
                root.iconbitmap(str(ico))
        frame = ttk.Frame(root, padding=22)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text=TITLE, font=("Segoe UI", 16, "bold")).pack(anchor="w")
        mode = "C05 đã cấu hình" if engine is not None else "Demo cục bộ"
        ttk.Label(frame, text=f"{mode}  ·  {url}").pack(anchor="w", pady=(8, 16))
        ttk.Button(frame, text="Mở giao diện", command=lambda: webbrowser.open(url)).pack(side="left", padx=(0, 10))
        ttk.Button(frame, text="Thư mục dữ liệu", command=lambda: os.startfile(str(data_dir))).pack(side="left", padx=(0, 10))

        def close():
            if any(job["state"] == "RUNNING" for job in app.list_demo_jobs()):
                messagebox.showinfo(TITLE, "Chờ phiên Demo hoàn tất rồi thoát ứng dụng.", parent=root)
                return
            logging.info("UI stopped; remote attempts, if any, were not cancelled")
            root.quit()

        ttk.Button(frame, text="Thoát ứng dụng", command=close).pack(side="left")
        root.protocol("WM_DELETE_WINDOW", close)
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            port_path.write_text(str(port), encoding="ascii")
            logging.info("UI started on loopback port %d", port)
            root.deiconify()
            if open_browser:
                root.after(0, lambda: webbrowser.open(url))
            root.mainloop()
        finally:
            server.shutdown()
            worker.join(timeout=5)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--no-browser", action="store_true", help="Start the desktop host without opening a browser")
    parser.add_argument("--data-dir", type=Path, default=None, help="Override writable runtime data directory")
    parser.add_argument("--self-check", action="store_true", help="Run offline frozen bundle integrity check and exit")
    args = parser.parse_args()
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
    guard = kernel.CreateMutexW(None, False, MUTEX)
    duplicate = ctypes.get_last_error() == 183
    root = None
    try:
        root = tk.Tk()
        root.withdraw()
        if not guard:
            raise OSError("Application lock unavailable")
        if duplicate:
            if not args.no_browser:
                messagebox.showinfo(TITLE, "Ứng dụng đang chạy. Dùng cửa sổ Product Classifier V2 hiện có.")
            return 2
        data = args.data_dir if args.data_dir is not None else Path(os.environ["LOCALAPPDATA"]) / "ProductClassifierV2"
        data.mkdir(parents=True, exist_ok=True)
        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
                            handlers=[RotatingFileHandler(data / "desktop.log", maxBytes=256_000,
                                                          backupCount=2, encoding="utf-8")])
        desktop(root, data, not args.no_browser)
        return 0
    except Exception as exc:
        logging.error("Desktop startup or shutdown failed (%s)", type(exc).__name__)
        if root is not None and not args.no_browser:
            messagebox.showerror(TITLE, "Không thể chạy ứng dụng. Xem desktop.log trong %LOCALAPPDATA%\\ProductClassifierV2.")
        return 1
    finally:
        if root is not None:
            root.destroy()
        if guard:
            kernel.CloseHandle(guard)


if __name__ == "__main__":
    raise SystemExit(main())
