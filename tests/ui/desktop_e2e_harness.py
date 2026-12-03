"""RC.25 Desktop Edition end-to-end harness (manual QA tool, NOT collected by pytest, NOT bundled).

Drives the real Edge WebView2 window from source with synthetic data only (no Modal, no network):

1. CSV and XLSX import through the real browse button and the native file picker.
2. Export download through an ``<a download>`` link and the native "Save as" dialog.
3. ``window.open`` / ``target=_blank`` (Modal sign-in page) handed to the default browser, not the window.
4. The local Modal credential dialog (Tk) opens visible and topmost from the UI button's API call.
5. Close guard: busy Cloud session asks to confirm; "No" keeps the window open.

Usage (Windows, from the repository root, with the RC.25 build venv)::

    $env:PYTHONPATH = "src"
    runtime/r25-build-env/Scripts/python.exe tests/ui/desktop_e2e_harness.py <empty-output-dir>

Mouse clicks are trusted CDP input events (user activation), so Chromium opens the real file picker.
The output dir receives ``report.json``. Exit code 0 only if every check passed.
"""

from __future__ import annotations

import ctypes
import json
import os
import sys
import threading
import time
import traceback
from ctypes import wintypes
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "packaging" / "windows"))

import desktop  # noqa: E402

user32 = ctypes.WinDLL("user32", use_last_error=True)
user32.FindWindowW.restype = wintypes.HWND
user32.GetDlgItem.restype = wintypes.HWND
user32.GetParent.restype = wintypes.HWND
user32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.SendMessageW.restype = wintypes.LPARAM
WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
WM_SETTEXT, BM_CLICK, WM_CLOSE = 0x000C, 0x00F5, 0x0010

CSV = ("﻿provider;title;product_type;size;thumbnail;designs\n"
       "Synthetic;Desktop CSV Row;Poster;A4;;https://images.example.invalid/a.png\n"
       "Synthetic;Desktop CSV Row 2;Mug;11oz;;https://images.example.invalid/b.png\n")


def class_name(hwnd) -> str:
    buf = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, buf, 256)
    return buf.value


def own_dialogs() -> list:
    """Visible native dialogs of this app: ours (WinForms Save as) or WebView2's (file picker, owned by our window)."""
    pid, main, found = os.getpid(), user32.FindWindowW(None, desktop.TITLE), []
    user32.GetAncestor.restype = wintypes.HWND

    def cb(hwnd, _):
        owner = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        ours = owner.value == pid or (main and user32.GetAncestor(hwnd, 3) == main)  # GA_ROOTOWNER
        if ours and user32.IsWindowVisible(hwnd) and class_name(hwnd) == "#32770":
            found.append(hwnd)
        return True

    user32.EnumWindows(WNDENUMPROC(cb), 0)
    return found


def filename_edit(dialog):
    edits = []

    def cb(hwnd, _):
        if class_name(hwnd) == "Edit" and user32.IsWindowVisible(hwnd) and class_name(user32.GetParent(hwnd)) == "ComboBox":
            edits.append(hwnd)
        return True

    user32.EnumChildWindows(dialog, WNDENUMPROC(cb), 0)
    return edits[0] if edits else None


def complete_file_dialog(path: Path, timeout=20.0) -> bool:
    """Type a full path into the visible native Open/Save dialog of this process and press OK."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        for dialog in own_dialogs():
            edit = filename_edit(dialog)
            if edit:
                time.sleep(0.5)
                text = ctypes.create_unicode_buffer(str(path))  # Kept alive across the (marshalled) call.
                user32.SendMessageW(edit, WM_SETTEXT, 0, ctypes.addressof(text))
                time.sleep(0.5)
                user32.PostMessageW(user32.GetDlgItem(dialog, 1), BM_CLICK, 0, 0)
                return True
        time.sleep(0.25)
    return False


SHOTS: list = []


def snapshot(out: Path, name: str) -> None:
    """Evidence image of the app window area only (with any dialog on top); never the rest of the desktop."""
    try:
        from PIL import ImageGrab

        rect = wintypes.RECT()
        user32.GetWindowRect(user32.FindWindowW(None, desktop.TITLE), ctypes.byref(rect))
        path = out / "screens" / f"{len(SHOTS):02d}_{name}.png"
        path.parent.mkdir(parents=True, exist_ok=True)
        ImageGrab.grab((rect.left, rect.top, rect.right, rect.bottom), all_screens=True).save(path)
        SHOTS.append(path.name)
    except Exception as exc:
        print("snapshot failed", type(exc).__name__, flush=True)


class Driver:
    def __init__(self, window):
        self.window = window

    def js(self, script, timeout=30.0):
        done, box = threading.Event(), {}
        self.window.evaluate_js(script, lambda value: (box.update(value=value), done.set()))
        if not done.wait(timeout):
            raise TimeoutError(script[:60])
        return box.get("value")

    def wait_js(self, predicate, timeout=20.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.js(f"Promise.resolve({predicate}).then(v => !!v)"):
                return True
            time.sleep(0.25)
        return False

    def click(self, selector):
        """Trusted mouse click (CDP Input.dispatchMouseEvent) at the element centre, like a real user."""
        print("click", selector, flush=True)
        rect = self.js(f"""Promise.resolve((() => {{ const el = document.querySelector({json.dumps(selector)});
            el.scrollIntoView({{block: "center"}}); const r = el.getBoundingClientRect();
            return {{x: r.left + r.width / 2, y: r.top + r.height / 2}}; }})())""")
        from System import Action

        form = self.window.native
        for kind in ("mousePressed", "mouseReleased"):
            params = json.dumps({"type": kind, "x": rect["x"], "y": rect["y"], "button": "left", "clickCount": 1})
            # WebView2 objects are UI-thread bound; BeginInvoke so a modal dialog opened by the click cannot block us.
            form.BeginInvoke(Action(lambda p=params: form.webview.CoreWebView2.CallDevToolsProtocolMethodAsync(
                "Input.dispatchMouseEvent", p)))
            time.sleep(0.05)


def scenario(window, backend, out: Path, report: dict, external: list, prompts: list):
    d = Driver(window)
    try:
        assert d.wait_js("document.getElementById('browseBtn')", 30), "UI not loaded"
        # 1. Imports through the real file picker.
        csv_path = out / "inputs" / "desktop_e2e.csv"
        xlsx_path = out / "inputs" / "desktop_e2e.xlsx"
        csv_path.parent.mkdir(parents=True, exist_ok=True)
        csv_path.write_text(CSV, encoding="utf-8")
        from openpyxl import Workbook

        wb = Workbook()
        ws = wb.active
        for line in CSV.lstrip("﻿").strip().splitlines():
            ws.append(line.split(";"))
        wb.save(xlsx_path)
        for key, path in (("import_csv", csv_path), ("import_xlsx", xlsx_path)):
            d.click("#nav-new")
            time.sleep(0.5)
            if key == "import_xlsx":
                d.js("Promise.resolve(document.getElementById('resetDraftBtn').click())")
                time.sleep(0.5)
            d.click("#browseBtn")
            print("waiting for file dialog", flush=True)
            time.sleep(1.5)
            snapshot(out, f"{key}_dialog_open")
            picked = complete_file_dialog(path)
            time.sleep(1.0)
            snapshot(out, f"{key}_after_ok")
            print("file dialog", picked, flush=True)
            shown = picked and d.wait_js(
                f"!document.getElementById('draftConfigCard').classList.contains('hidden') && document.body.innerText.includes({json.dumps(path.name)})")
            report[key] = {"file_dialog_completed": picked, "draft_shown_in_ui": bool(shown)}
            print("checkpoint", key, report[key], flush=True)

        # 2. Download through an <a download> link (same markup as the export centre) + native Save dialog.
        up = d.js("""fetch('/api/validate', {method: 'POST', headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({filename: 'download_e2e.csv', content_b64: btoa(unescape(encodeURIComponent(%s)))})})
            .then(r => r.json())""" % json.dumps(CSV))
        d.js(f"fetch('/api/start-demo', {{method: 'POST', headers: {{'Content-Type': 'application/json'}}, body: JSON.stringify({{job_id: {json.dumps(up['job_id'])}}})}}).then(r => r.status)")
        assert d.wait_js(f"fetch('/api/demo/jobs').then(r => r.json()).then(j => j.jobs.some(x => x.job_id === {json.dumps(up['job_id'])} && x.export_ready))", 30)
        target = out / "downloads" / "Combined_from_desktop.xlsx"
        target.parent.mkdir(parents=True, exist_ok=True)
        d.js(f"""Promise.resolve((() => {{ const a = document.createElement('a');
            a.id = 'e2eDownload'; a.className = 'btn btn-primary btn-sm';
            a.href = '/api/export/demo/{up['job_id']}/combined_xlsx'; a.download = 'Combined.xlsx'; a.textContent = 'Tải xuống';
            a.style.position = 'fixed'; a.style.left = '40%'; a.style.top = '40%'; a.style.zIndex = 99999;
            document.body.appendChild(a); return true; }})())""")
        d.click("#e2eDownload")
        time.sleep(1.5)
        snapshot(out, "save_dialog_open")
        saved = complete_file_dialog(target)
        time.sleep(1.0)
        snapshot(out, "save_after_ok")
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline and not (target.is_file() and target.stat().st_size):
            time.sleep(0.25)
        source = backend.app.get_export_file("demo", up["job_id"], "combined_xlsx")
        report["download_xlsx"] = {"save_dialog_completed": saved, "saved": target.is_file(),
                                   "identical_to_backend_export": target.is_file() and target.read_bytes() == source.read_bytes()}
        report["download_refetch_status"] = d.js(f"fetch('/api/export/demo/{up['job_id']}/combined_xlsx').then(r => r.status)")
        print("checkpoint download", report["download_xlsx"], flush=True)
        d.js("Promise.resolve(document.getElementById('e2eDownload').remove())")

        # 3. External links (Modal sign-in) go to the default browser; the app window stays on the UI.
        d.js("Promise.resolve(window.open('https://modal.com/token-flow/e2e-check', '_blank', 'noopener,noreferrer'))")
        time.sleep(1.5)
        stayed = d.js("Promise.resolve(location.origin)") == backend.url
        report["external_link"] = {"opened_in_default_browser": "https://modal.com/token-flow/e2e-check" in external,
                                   "window_stayed_on_ui": stayed}

        # 4. "Modal credentials" from the UI (same fetch as app.js) opens the native, visible, topmost Tk dialog.
        status = d.js("""fetch('/api/modal/onboarding/native-credential', {method: 'POST',
            headers: {'Content-Type': 'application/json'}, body: JSON.stringify({})}).then(r => r.status)""")
        title = "Chứng thực tài khoản Modal cục bộ (Bảo mật)"
        dialog = None
        for _ in range(40):
            dialog = user32.FindWindowW(None, title)
            if dialog:
                break
            time.sleep(0.25)
        time.sleep(0.8)
        snapshot(out, "credential_dialog")
        report["credential_dialog"] = {"api_status_ok": status == 200, "dialog_visible": bool(dialog and user32.IsWindowVisible(dialog)),
                                       "dialog_topmost": bool(dialog and user32.GetWindowLongW(dialog, -20) & 0x8)}
        if dialog:
            user32.PostMessageW(dialog, WM_CLOSE, 0, 0)
            time.sleep(0.5)

        # 5. Close guard with a (simulated) busy Cloud session: answer "No" keeps the window open.
        desktop.busy_cloud_jobs = lambda app: 1
        hwnd = user32.FindWindowW(None, desktop.TITLE)
        user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)
        time.sleep(2)
        report["close_guard"] = {"prompted": len(prompts) == 1 and "Cloud" in prompts[0],
                                 "window_still_open": bool(user32.IsWindow(hwnd))}
    except Exception:
        report["error"] = traceback.format_exc()
    finally:
        desktop.busy_cloud_jobs = lambda app: 0
        window.destroy()


def main() -> int:
    import logging

    import faulthandler

    faulthandler.dump_traceback_later(150, exit=True)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(threadName)s %(message)s")
    out = Path(sys.argv[1]).resolve()
    out.mkdir(parents=True, exist_ok=True)
    backend = desktop.start_backend(desktop.build_backend(out / "data"))
    report, external, prompts = {}, [], []
    served = backend.app.get_export_file

    def traced_export(mode, job_id, key):
        try:
            path = served(mode, job_id, key)
        except Exception as exc:
            report.setdefault("export_lookups", []).append(f"{key}: {type(exc).__name__}: {exc}")
            raise
        report.setdefault("export_lookups", []).append(f"{key}: ok")
        return path

    backend.app.get_export_file = traced_export

    import webview.platforms.edgechromium as edge

    edge.webbrowser.open = lambda url, *a, **k: external.append(url) or True  # Record instead of launching.
    original_download = edge.EdgeChrome.on_download_starting

    def traced_download(self, sender, args):
        original_download(self, sender, args)  # The production handler (native Save as dialog).
        operation = args.DownloadOperation
        report.setdefault("download_trace", []).append(f"start {operation.Uri} -> {Path(str(args.ResultFilePath)).name}")
        operation.StateChanged += lambda s, e: report["download_trace"].append(
            f"state {s.State} reason {s.InterruptReason} bytes {s.BytesReceived}")

    edge.EdgeChrome.on_download_starting = traced_download

    def fake_box(text, flags, owner=None):
        prompts.append(text)
        return 7  # IDNO

    desktop.message_box = fake_box
    started = threading.Event()

    def on_start():
        import webview

        window = webview.windows[0]
        threading.Thread(target=scenario, args=(window, backend, out, report, external, prompts), daemon=True).start()
        started.set()

    import webview

    original_create = webview.create_window

    def create_window(*args, **kwargs):
        window = original_create(*args, **kwargs)
        window.events.response_received += lambda response: "/api/export/" in response.url and report.setdefault(
            "export_responses", []).append(f"{response.status_code} {response.url.rsplit('/', 2)[-1]}")
        window.events.loaded += lambda: started.is_set() or on_start()
        return window

    webview.create_window = create_window
    try:
        desktop.run_webview(backend)
    finally:
        desktop.stop_backend(backend)
    checks = [v for section in report.values() if isinstance(section, dict) for v in section.values()]
    report["screens"] = SHOTS
    report["passed"] = bool(checks) and all(checks) and "error" not in report
    (out / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
