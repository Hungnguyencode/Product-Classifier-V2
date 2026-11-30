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


def desktop(root, data_dir, open_browser):
    config_path = data_dir / "config" / "admin.json"
    config_path.parent.mkdir(exist_ok=True)
    config = AdminRemoteConfig.load(config_path) if config_path.is_file() else AdminRemoteConfig()
    work = data_dir / "jobs"
    engine = build_c05_engine_if_authorized(config, work)
    app = LocalUIApp(work, admin_config=config, classification_engine=engine,
                     engine_poll_interval=config.poll_interval_seconds)
    port_path = data_dir / "port.txt"
    try:
        preferred = int(port_path.read_text(encoding="ascii"))
    except (ValueError, FileNotFoundError):
        preferred = PORTS.start
    with bind_local(app, preferred) as server:
        port = server.server_address[1]
        url = f"http://127.0.0.1:{port}"
        root.title(TITLE)
        root.resizable(False, False)
        if getattr(sys, "frozen", False):
            root.iconbitmap(str(Path(sys._MEIPASS) / "app.ico"))
        frame = ttk.Frame(root, padding=22)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text=TITLE, font=("Segoe UI", 16, "bold")).pack(anchor="w")
        mode = "C05 đã cấu hình" if engine is not None else "Demo cục bộ"
        ttk.Label(frame, text=f"{mode}  ·  {url}").pack(anchor="w", pady=(8, 16))
        ttk.Button(frame, text="Mở giao diện", command=lambda: webbrowser.open(url)).pack(side="left", padx=(0, 12))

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
            worker.join()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--no-browser", action="store_true", help="Start the desktop host without opening a browser")
    args = parser.parse_args()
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
        data = Path(os.environ["LOCALAPPDATA"]) / "ProductClassifierV2"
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
