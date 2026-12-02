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
from tkinter import filedialog, messagebox, ttk

from product_classifier.local_ui import LocalUIApp, create_server
from product_classifier.modal_connection import ConnectionError as ModalConnectionError
from product_classifier.modal_onboarding import (
    _default_expires_at,
    _sanitize_slug,
    build_profile_scope,
    inspect_workspace,
    parse_it_json_file,
    save_profile_entry,
    verify_credentials_identity,
    write_credentials_atomic,
)
from product_classifier.ui_backend import AdminRemoteConfig, build_managed_modal_engine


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
    import aiohttp.web  # Required by modal.token_flow._TokenFlow for official browser auth.
    from modal._image import LATEST_IMAGE_BUILDER_VERSION, LOCAL_REQUIREMENTS_DIR, _base_image_config
    from modal.token_flow import _TokenFlow
    from product_classifier import modal_app_entry
    from product_classifier.modal_app_entry import resolve_package_source_dir

    assert hasattr(aiohttp.web, "Application") and hasattr(_TokenFlow, "start")
    src_dir = resolve_package_source_dir()
    assert (src_dir / "modal_worker.py").is_file() and (src_dir / "modal_app_entry.py").is_file()
    # Verify packaged Modal SDK builder data files (modal/builder/base-images.json) are readable offline.
    assert (LOCAL_REQUIREMENTS_DIR / "base-images.json").is_file()
    assert (LOCAL_REQUIREMENTS_DIR / f"{LATEST_IMAGE_BUILDER_VERSION}.txt").is_file()
    assert _base_image_config("debian", LATEST_IMAGE_BUILDER_VERSION)
    assert modal_app_entry.image is not None
    assert Path(certifi.where()).is_file()
    assert openpyxl.__version__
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
    win.transient(root)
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

    raw_hosts = defaults.get("media_hosts")
    hosts_str = ", ".join(raw_hosts) if isinstance(raw_hosts, (list, tuple)) else str(raw_hosts or "")

    vars_map = {
        "profile_id": tk.StringVar(value=str(defaults.get("profile_id") or "")),
        "token_id": tk.StringVar(),
        "token_secret": tk.StringVar(),
        "modal_app": tk.StringVar(value=str(defaults.get("modal_app") or "pc-c05-v2")),
        "modal_environment": tk.StringVar(value=str(defaults.get("modal_environment") or "main")),
        "media_hosts": tk.StringVar(value=hosts_str),
        "kaggle_owner": tk.StringVar(value=str(defaults.get("kaggle_owner") or "company-ops")),
        "written_approval": tk.StringVar(value=str(defaults.get("written_approval") or "")),
        "data_approval": tk.StringVar(value=str(defaults.get("data_approval") or "")),
        "expires_at": tk.StringVar(value=str(defaults.get("expires_at") or _default_expires_at(90))),
    }
    permitted_var = tk.BooleanVar(value=bool(defaults.get("provider_permitted", False)))
    replace_var = tk.BooleanVar(value=False)
    status_var = tk.StringVar(value="")

    rows = [
        ("Tên hồ sơ (để trống = tự lấy theo workspace):", "profile_id", False),
        ("Modal Token ID (ak-...):", "token_id", False),
        ("Modal Token Secret (as-...):", "token_secret", True),
        ("Tên ứng dụng AI (modal_app):", "modal_app", False),
        ("Môi trường (environment):", "modal_environment", False),
        ("Tên miền HTTPS ảnh (tùy chọn khi chỉ liên kết):", "media_hosts", False),
        ("Mã đơn vị vận hành (owner):", "kaggle_owner", False),
        ("Mã phê duyệt hạ tầng (chỉ nhập mã thật):", "written_approval", False),
        ("Mã phê duyệt dữ liệu (chỉ nhập mã thật):", "data_approval", False),
        ("Hạn hiệu lực (ISO-8601 có múi giờ):", "expires_at", False),
    ]
    for idx, (label, key, masked) in enumerate(rows, start=2):
        ttk.Label(frame, text=label).grid(row=idx, column=0, sticky="w", pady=3, padx=(0, 10))
        entry = ttk.Entry(frame, textvariable=vars_map[key], width=38, show="*" if masked else "")
        entry.grid(row=idx, column=1, sticky="ew", pady=3)

    row_chk = len(rows) + 2
    ttk.Checkbutton(
        frame,
        text="Đã có phê duyệt thực tế cho phép chạy AI (yêu cầu mã phê duyệt & tên miền HTTPS)",
        variable=permitted_var,
    ).grid(row=row_chk, column=0, columnspan=2, sticky="w", pady=(6, 2))
    ttk.Checkbutton(frame, text="Ghi đè nếu hồ sơ đã tồn tại", variable=replace_var).grid(
        row=row_chk + 1, column=0, columnspan=2, sticky="w", pady=(2, 4)
    )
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
                if prof.get("expires_at"):
                    vars_map["expires_at"].set(str(prof["expires_at"]))
                scope = prof.get("scope")
                if isinstance(scope, dict):
                    for field in ("modal_app", "modal_environment", "kaggle_owner", "written_approval", "data_approval"):
                        if scope.get(field):
                            vars_map[field].set(str(scope[field]))
                    if scope.get("media_hosts"):
                        hosts = scope["media_hosts"]
                        vars_map["media_hosts"].set(", ".join(hosts) if isinstance(hosts, list) else str(hosts))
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
        hosts_text = vars_map["media_hosts"].get().strip()
        owner = vars_map["kaggle_owner"].get().strip()
        w_app = vars_map["written_approval"].get().strip()
        d_app = vars_map["data_approval"].get().strip()
        exp = vars_map["expires_at"].get().strip()
        permitted = bool(permitted_var.get())
        replace = bool(replace_var.get())

        if not tid or not tsec:
            status_var.set("Vui lòng nhập đủ Modal Token ID và Token Secret (hoặc chọn tệp JSON do IT cấp).")
            return
        try:
            scope = build_profile_scope(
                modal_app=app_name,
                modal_environment=env_name,
                kaggle_owner=owner,
                written_approval=w_app,
                data_approval=d_app,
                media_hosts=hosts_text,
                provider_permitted=permitted,
                require_approval=permitted,
            )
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
                    expires_at=exp,
                    replace=replace,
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
                            "Hãy nhấn Làm mới / Kiểm tra trong trình duyệt ở mục Kết nối Cloud."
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


def desktop(root, data_dir, open_browser):
    config_dir = data_dir / "config"
    config_dir.mkdir(parents=True, exist_ok=True)
    work = data_dir / "jobs"
    engine = build_managed_modal_engine(work, config_dir)
    engine.set_native_credential_opener(
        lambda meta: root.after(0, lambda m=meta: open_native_credential_dialog(root, config_dir, engine, m))
    )
    app = LocalUIApp(work, admin_config=AdminRemoteConfig(provider="modal", auto_resume=False),
                     classification_engine=engine)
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
        ttk.Label(frame, text=url).pack(anchor="w", pady=(8, 16))
        ttk.Button(frame, text="Mở giao diện", command=lambda: webbrowser.open(url)).pack(side="left", padx=(0, 10))
        ttk.Button(
            frame,
            text="Chứng thực Modal",
            command=lambda: open_native_credential_dialog(root, config_dir, engine),
        ).pack(side="left", padx=(0, 10))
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
