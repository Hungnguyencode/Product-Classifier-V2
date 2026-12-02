"""Reproducible 12-point verification script for the built Windows installer and installed app.

Uses synthetic Demo data and isolated Unicode directories only. Zero GPU/cloud calls.
Preserved from R04 development-machine verification for independent audit and re-execution.
"""

from __future__ import annotations

import argparse
import base64
import csv
import ctypes
import io
import json
import os
import shutil
import socket
import subprocess
import tempfile
import time
import urllib.request
import winreg
import zipfile
from pathlib import Path

from openpyxl import Workbook, load_workbook

REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\ProductClassifierV2"


def post_json(url: str, payload: dict) -> tuple[int, dict]:
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=10) as resp:
        return resp.status, json.loads(resp.read().decode("utf-8"))


def get_json(url: str) -> tuple[int, dict]:
    with urllib.request.urlopen(url, timeout=10) as resp:
        return resp.status, json.loads(resp.read().decode("utf-8"))


def make_demo_xlsx() -> bytes:
    wb = Workbook()
    ws0 = wb.active
    ws0.title = "GhiChu"
    ws0.append(["Key", "Val"])
    ws0.append(["Batch", "R04"])

    ws = wb.create_sheet("SanPham")
    ws.append(["Vendor", "Ten SP", "Loai", "KichCo", "LinkDesign", "LinkThumb"])
    ws.append([
        "Printful",
        "Ignored Row 1",
        "Mug",
        "11oz",
        "https://images.example.invalid/r1.png",
        "",
    ])
    ws.append([
        "Printful",
        "@SUM(A1:A2) Custom Family Portrait",
        "Mug",
        "11oz",
        "https://images.example.invalid/family.png",
        "https://images.example.invalid/thumb.jpg",
    ])
    ws.append([None, None, None, None, None, None])  # blank row 3 preserved
    ws.append([
        "Printify",
        "Minimalist Landscape Poster",
        "Poster",
        "18x24",
        "https://images.example.invalid/land.png",
        "",
    ])
    ws.append([
        "ShineOn",
        "+SUM(A1:A2) Broken 404 Media",
        "Tee",
        "L",
        "https://images.example.invalid/404-broken.png",
        "",
    ])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def wait_for_server(data_dir: Path, proc: subprocess.Popen, timeout: float = 25.0) -> int:
    port_file = data_dir / "port.txt"
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise RuntimeError(f"App exited prematurely with code {proc.returncode}")
        if port_file.is_file():
            try:
                port = int(port_file.read_text(encoding="ascii").strip())
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/config", timeout=2) as resp:
                    if resp.status == 200:
                        return port
            except Exception:
                pass
        time.sleep(0.25)
    raise TimeoutError("Timed out waiting for installed ProductClassifierV2.exe to bind loopback")


def send_wm_close_by_pid(pid: int) -> bool:
    user32 = ctypes.windll.user32
    WM_CLOSE = 0x0010
    closed = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    def enum_cb(hwnd, _lparam):
        win_pid = ctypes.c_ulong()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(win_pid))
        if win_pid.value == pid and user32.IsWindowVisible(hwnd):
            user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)
            closed.append(hwnd)
        return True

    user32.EnumWindows(enum_cb, 0)
    return bool(closed)


def reg_exists() -> dict | None:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, REG_PATH) as key:
            out = {}
            for name in ("DisplayName", "DisplayVersion", "InstallLocation", "UninstallString", "QuietUninstallString"):
                try:
                    out[name] = winreg.QueryValueEx(key, name)[0]
                except FileNotFoundError:
                    pass
            return out
    except FileNotFoundError:
        return None


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dist-dir", type=Path, default=Path("runtime/r04-dist/0.4.0-rc.1"))
    parser.add_argument("--version", default="0.4.0-rc.1")
    args = parser.parse_args()

    dist = args.dist_dir.resolve()
    setup_exe = dist / f"ProductClassifierV2-{args.version}-x64-Setup.exe"
    portable_zip = dist / f"ProductClassifierV2-{args.version}-x64-Portable.zip"
    manifest_json = dist / "SHA256.json"
    assert setup_exe.is_file(), f"Missing {setup_exe}"
    assert portable_zip.is_file(), f"Missing {portable_zip}"
    manifest = json.loads(manifest_json.read_text(encoding="utf-8"))

    results: dict = {"manifest": manifest}
    base_tmp = Path(tempfile.mkdtemp(prefix="r04_verify_"))
    install_dir = base_tmp / "Cài Đặt Sản Phẩm" / "ProductClassifierV2"
    unowned_dir = base_tmp / "UnownedDir"
    unowned_dir.mkdir(parents=True)
    sentinel = unowned_dir / "keep_me.txt"
    sentinel.write_text("do-not-delete", encoding="utf-8")
    data_dir = base_tmp / "Dữ Liệu Người Dùng" / "ProductClassifierV2"
    portable_dir = base_tmp / "PortableExtract"

    desktop_lnk = Path(os.environ["USERPROFILE"]) / "Desktop" / "Product Classifier V2.lnk"
    startmenu_lnk = (
        Path(os.environ["APPDATA"]) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Product Classifier V2.lnk"
    )

    try:
        # 1. Ownership check: installer MUST refuse non-empty unowned target directory
        rc_unowned = subprocess.run(f'"{setup_exe}" /S /D={unowned_dir}', check=False).returncode
        results["refuse_unowned_dir"] = {"exit_code": rc_unowned, "sentinel_preserved": sentinel.is_file()}
        assert rc_unowned != 0 and sentinel.is_file()

        # 2. Silent install into Unicode path with spaces (non-admin)
        rc_install = subprocess.run(f'"{setup_exe}" /S /D={install_dir}', check=False).returncode
        installed_exe = install_dir / "app" / "ProductClassifierV2.exe"
        uninstall_exe = install_dir / "Uninstall.exe"
        reg_after_install = reg_exists()
        results["install"] = {
            "exit_code": rc_install,
            "exe_exists": installed_exe.is_file(),
            "uninstall_exists": uninstall_exe.is_file(),
            "marker_exists": (install_dir / ".pcv2-install").is_file(),
            "desktop_shortcut_exists": desktop_lnk.is_file(),
            "startmenu_shortcut_exists": startmenu_lnk.is_file(),
            "registry_version": reg_after_install.get("DisplayVersion") if reg_after_install else None,
        }
        assert rc_install == 0 and installed_exe.is_file() and uninstall_exe.is_file()
        assert desktop_lnk.is_file() and startmenu_lnk.is_file()
        assert reg_after_install and reg_after_install["DisplayVersion"] == args.version

        # 3. Frozen executable --self-check
        rc_self = subprocess.run([str(installed_exe), "--self-check"], capture_output=True, text=True).returncode
        results["installed_self_check"] = rc_self
        assert rc_self == 0

        # 4. Launch installed executable with isolated Unicode --data-dir
        proc1 = subprocess.Popen([str(installed_exe), "--no-browser", "--data-dir", str(data_dir)])
        try:
            port1 = wait_for_server(data_dir, proc1)
            base_url1 = f"http://127.0.0.1:{port1}"
            _, cfg = get_json(f"{base_url1}/api/config")
            with urllib.request.urlopen(f"{base_url1}/", timeout=5) as resp:
                html = resp.read().decode("utf-8")
            results["launch_1"] = {
                "port": port1,
                "engine_available": cfg["engine_available"],
                "production_authorized": cfg["production_authorized"],
                "ui_has_7_views": all(
                    f'id="view-{v}"' in html
                    for v in ("dashboard", "new", "processing", "history", "results", "exports", "settings")
                ),
            }
            assert cfg["engine_available"] is False and results["launch_1"]["ui_has_7_views"]

            # 5. Duplicate-instance protection
            rc_dup = subprocess.run([str(installed_exe), "--no-browser", "--data-dir", str(data_dir)], timeout=15).returncode
            results["duplicate_instance_exit_code"] = rc_dup
            assert rc_dup == 2

            # 6. Installer blocked while app is running
            rc_upgrade_running = subprocess.run(f'"{setup_exe}" /S /D={install_dir}', timeout=20).returncode
            results["installer_blocked_while_running_exit_code"] = rc_upgrade_running
            assert rc_upgrade_running == 2

            # 7. CSV + Multi-sheet XLSX import, mapping, custom row range, Demo run, 5 exports & Excel formatting
            csv_raw = (
                "provider;title;product_type;size;thumbnail;designs\n"
                "Printful;Custom Mug;Mug;11oz;https://images.example.invalid/t.jpg;https://images.example.invalid/d.png\n"
            ).encode("utf-8-sig")
            st_csv, csv_val = post_json(
                f"{base_url1}/api/validate",
                {"filename": "smoke.csv", "content_b64": base64.b64encode(csv_raw).decode("ascii")},
            )
            assert st_csv == 200 and csv_val["row_count"] == 1

            xlsx_b64 = base64.b64encode(make_demo_xlsx()).decode("ascii")
            st_i, insp = post_json(
                f"{base_url1}/api/input/inspect",
                {"filename": "don_hang.xlsx", "content_b64": xlsx_b64, "sheet": "SanPham"},
            )
            assert st_i == 200 and insp["worksheets"] == ["GhiChu", "SanPham"] and insp["last_data_row"] == 5

            selection = {
                "sheet": "SanPham",
                "mapping": {
                    "provider": "Vendor",
                    "title": "Ten SP",
                    "product_type": "Loai",
                    "size": "KichCo",
                    "designs": "LinkDesign",
                    "thumbnail": "LinkThumb",
                },
                "start_row": 2,
                "end_row": 5,
            }
            st_v, val = post_json(
                f"{base_url1}/api/validate",
                {"filename": "don_hang.xlsx", "content_b64": xlsx_b64, "selection": selection},
            )
            assert st_v == 200 and val["row_count"] == 3 and val["selection"]["source_data_rows"] == [2, 4, 5]
            job_id = val["job_id"]

            st_s, _ = post_json(f"{base_url1}/api/start-demo", {"job_id": job_id})
            assert st_s == 200
            final = {}
            for _ in range(100):
                _, final = get_json(f"{base_url1}/api/job/{job_id}")
                if final["state"] in ("COMPLETED", "FAILED"):
                    break
                time.sleep(0.05)
            assert final["state"] == "COMPLETED" and final["counts"] == {"PER": 1, "FIX": 1, "failed": 1}

            export_sizes = {}
            for key in ("personalized_csv", "fixed_csv", "failed_csv", "combined_csv", "combined_xlsx"):
                with urllib.request.urlopen(f"{base_url1}/api/export/demo/{job_id}/{key}", timeout=5) as resp:
                    blob = resp.read()
                    export_sizes[key] = len(blob)
                    if key == "failed_csv":
                        f_rows = list(csv.DictReader(blob.decode("utf-8-sig").splitlines(), delimiter=";"))
                        assert len(f_rows) == 1 and f_rows[0]["classification"] == ""
                    elif key == "combined_xlsx":
                        wb = load_workbook(io.BytesIO(blob))
                        ws = wb.active
                        hdr = [ws.cell(1, c).value for c in range(1, ws.max_column + 1)]
                        col = {n: i + 1 for i, n in enumerate(hdr)}
                        assert ws.freeze_panes == "A2" and ws.auto_filter.ref == ws.dimensions
                        assert ws.cell(1, 1).fill.fgColor.rgb.endswith("0F766E")
                        assert ws.cell(2, col["classification"]).fill.fgColor.rgb.endswith("DCFCE7")
                        assert ws.cell(3, col["classification"]).fill.fgColor.rgb.endswith("DBEAFE")
                        assert ws.cell(4, col["status"]).fill.fgColor.rgb.endswith("FEE2E2")
                        assert ws.cell(2, col["title"]).value == "'@SUM(A1:A2) Custom Family Portrait"
                        assert ws.cell(4, col["title"]).value == "'+SUM(A1:A2) Broken 404 Media"
                        assert ws.cell(2, col["confidence"]).number_format == "0.0%"
            results["demo_workflow"] = {"job_id": job_id, "counts": final["counts"], "export_sizes": export_sizes}

            # 8. Graceful shutdown via WM_CLOSE
            assert send_wm_close_by_pid(proc1.pid)
            rc_close1 = proc1.wait(timeout=15)
            results["graceful_shutdown_1"] = rc_close1
            assert rc_close1 == 0
        finally:
            if proc1.poll() is None:
                proc1.terminate()
                proc1.wait(timeout=5)

        # 9. Port conflict handling + Restart + Recovered Demo History
        blocker = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            blocker.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        blocker.bind(("127.0.0.1", port1))
        blocker.listen(1)
        proc2 = subprocess.Popen([str(installed_exe), "--no-browser", "--data-dir", str(data_dir)])
        try:
            port2 = wait_for_server(data_dir, proc2)
            assert port2 != port1
            _, jobs_after = get_json(f"http://127.0.0.1:{port2}/api/demo/jobs")
            assert len(jobs_after["jobs"]) == 1 and jobs_after["jobs"][0]["job_id"] == job_id
            _, res_after = get_json(f"http://127.0.0.1:{port2}/api/demo/results/{job_id}")
            assert len(res_after["results"]) == 3
            results["port_conflict_and_restart_recovery"] = {
                "blocked_port": port1,
                "fallback_port": port2,
                "recovered_jobs": len(jobs_after["jobs"]),
                "recovered_rows": len(res_after["results"]),
            }
            assert send_wm_close_by_pid(proc2.pid)
            assert proc2.wait(timeout=15) == 0
        finally:
            blocker.close()
            if proc2.poll() is None:
                proc2.terminate()
                proc2.wait(timeout=5)

        # 10. Upgrade & backup recovery
        rc_upgrade = subprocess.run(f'"{setup_exe}" /S /D={install_dir}', check=False).returncode
        assert rc_upgrade == 0 and installed_exe.is_file()
        shutil.move(str(install_dir / "app"), str(install_dir / "app-backup"))
        rc_recover_upgrade = subprocess.run(f'"{setup_exe}" /S /D={install_dir}', check=False).returncode
        assert rc_recover_upgrade == 0 and installed_exe.is_file() and not (install_dir / "app-backup").exists()
        results["upgrade_and_backup_recovery"] = {"upgrade_rc": rc_upgrade, "backup_recovery_rc": rc_recover_upgrade}

        # 11. Uninstall (in-place _?=) -> Reinstall into SAME dir -> Normal Uninstall -> Reinstall
        subprocess.run(f'"{uninstall_exe}" /S _?={install_dir}', check=False, timeout=30)
        for _ in range(20):
            if not (install_dir / "app").exists() and not desktop_lnk.exists():
                break
            time.sleep(0.25)
        rc_reinstall_after_inplace = subprocess.run(f'"{setup_exe}" /S /D={install_dir}', check=False).returncode
        assert rc_reinstall_after_inplace == 0 and installed_exe.is_file()

        subprocess.run(f'"{uninstall_exe}" /S', check=False, timeout=30)
        for _ in range(30):
            if not install_dir.exists() and not desktop_lnk.exists() and reg_exists() is None:
                break
            time.sleep(0.25)
        results["uninstall"] = {
            "app_removed": not (install_dir / "app").exists(),
            "dir_removed_after_normal_uninstall": not install_dir.exists(),
            "reinstall_after_inplace_uninstall_ok": rc_reinstall_after_inplace == 0,
            "desktop_shortcut_removed": not desktop_lnk.exists(),
            "startmenu_shortcut_removed": not startmenu_lnk.exists(),
            "registry_removed": reg_exists() is None,
            "runtime_data_preserved": (data_dir / "jobs" / f"demo_{job_id}" / "demo-result.json").is_file(),
            "desktop_log_preserved": (data_dir / "desktop.log").is_file(),
        }
        assert all(results["uninstall"].values()), f"Uninstall checks failed: {results['uninstall']}"

        # 12. Portable ZIP verification
        with zipfile.ZipFile(portable_zip) as zf:
            zf.extractall(portable_dir)
        portable_exe = portable_dir / "ProductClassifierV2" / "ProductClassifierV2.exe"
        rc_portable = subprocess.run([str(portable_exe), "--self-check"], check=False).returncode
        results["portable_zip_self_check"] = {"exe_exists": portable_exe.is_file(), "self_check_rc": rc_portable}
        assert portable_exe.is_file() and rc_portable == 0

        print(json.dumps(results, indent=2, ensure_ascii=False))
    finally:
        shutil.rmtree(base_tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
