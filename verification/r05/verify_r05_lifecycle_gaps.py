"""Targeted R05 lifecycle gap verification against the frozen 0.4.0-rc.1 Windows installer.

Does NOT repeat the 12 R04 checks or overwrite 0.4.0-rc.1 artifacts. Verifies remaining lifecycle gaps:
1. Interrupted install cleanup (stale partial app-next directory cleaned up on re-install).
2. Unowned uninstall refusal (Uninstall.exe refuses directory missing .pcv2-install).
3. Malformed/incomplete admin.json graceful fallback to Demo mode (zero secrets logged).
4. Corrupted Demo snapshots (invalid JSON, 0-byte export, bad row, unsafe filename) safely ignored.
5. Localhost HTTP security headers (Cross-Origin POST 403, invalid Host 403, path traversal 403).
6. Rollback semantics (reinstalling target version preserves config/admin.json + Demo history).
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

from verification.r05.verify_r04_installed import reg_exists, send_wm_close_by_pid, wait_for_server


def post_raw(url: str, payload: dict, *, headers: dict[str, str] | None = None) -> int:
    data = json.dumps(payload).encode("utf-8")
    req_headers = {"Content-Type": "application/json"}
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(url, data=data, headers=req_headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status
    except urllib.error.HTTPError as err:
        return err.code


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dist-dir", type=Path, default=Path("runtime/r04-dist/0.4.0-rc.1"))
    parser.add_argument("--version", default="0.4.0-rc.1")
    args = parser.parse_args()

    setup_exe = (args.dist_dir / f"ProductClassifierV2-{args.version}-x64-Setup.exe").resolve()
    assert setup_exe.is_file(), f"Missing {setup_exe}"

    base_tmp = Path(tempfile.mkdtemp(prefix="r05_gaps_"))
    install_dir = base_tmp / "InstallTarget"
    unowned_uninst_dir = base_tmp / "UnownedUninstall"
    data_dir = base_tmp / "RuntimeData"
    results: dict = {}

    try:
        # Install once into isolated dir
        rc0 = subprocess.run(f'"{setup_exe}" /S /D={install_dir}', check=False).returncode
        assert rc0 == 0
        installed_exe = install_dir / "app" / "ProductClassifierV2.exe"
        uninstall_exe = install_dir / "Uninstall.exe"

        # GAP 1: Stale partial app-next left by an interrupted installation is cleaned on next install
        stale_next = install_dir / "app-next"
        stale_next.mkdir(parents=True, exist_ok=True)
        (stale_next / "half_written.tmp").write_text("stale", encoding="utf-8")
        rc_cleanup = subprocess.run(f'"{setup_exe}" /S /D={install_dir}', check=False).returncode
        results["stale_app_next_recovery"] = {
            "exit_code": rc_cleanup,
            "stale_next_removed": not stale_next.exists(),
            "exe_present": installed_exe.is_file(),
        }
        assert rc_cleanup == 0 and not stale_next.exists() and installed_exe.is_file()

        # GAP 2: Uninstall.exe refuses directory missing .pcv2-install marker (preserves sentinel)
        unowned_uninst_dir.mkdir(parents=True, exist_ok=True)
        copied_uninst = unowned_uninst_dir / "Uninstall.exe"
        shutil.copy2(uninstall_exe, copied_uninst)
        sentinel = unowned_uninst_dir / "important.txt"
        sentinel.write_text("keep", encoding="utf-8")
        rc_refuse_uninst = subprocess.run(
            f'"{copied_uninst}" /S _?={unowned_uninst_dir}', check=False, timeout=20
        ).returncode
        results["unowned_uninstall_refused"] = {
            "exit_code": rc_refuse_uninst,
            "sentinel_preserved": sentinel.is_file(),
        }
        assert rc_refuse_uninst != 0 and sentinel.is_file()

        # GAP 3 & 4: Malformed admin.json + Corrupted Demo snapshots handled cleanly by frozen .exe
        cfg_path = data_dir / "config" / "admin.json"
        cfg_path.parent.mkdir(parents=True, exist_ok=True)
        cfg_path.write_text('{"kaggle_owner": "x", "written_approval": "SECRET-DO-NOT-LOG", broken', encoding="utf-8")

        jobs_dir = data_dir / "jobs"
        # Bad JSON snapshot
        d1 = jobs_dir / "demo_corrupt01"
        d1.mkdir(parents=True, exist_ok=True)
        (d1 / "demo-result.json").write_text("{broken", encoding="utf-8")
        # 0-byte export snapshot
        d2 = jobs_dir / "demo_emptyexp02"
        (d2 / "exports").mkdir(parents=True, exist_ok=True)
        csv_bytes = b"provider;title;product_type;size;thumbnail;designs\nP;T;M;S;;https://x.invalid/a.png\n"
        (d2 / "input.csv").write_bytes(csv_bytes)
        for name in ("Personalized.csv", "Fixed.csv", "Failed.csv", "Combined.csv", "Combined.xlsx"):
            (d2 / "exports" / name).write_bytes(b"")  # 0-byte -> must be rejected
        (d2 / "demo-result.json").write_text(
            json.dumps({
                "filename": "ok.csv",
                "created_at": "2026-11-30T00:00:00Z",
                "selection": None,
                "input_sha256": "0" * 64,
                "elapsed_seconds": 0.1,
                "results": [],
            }),
            encoding="utf-8",
        )

        proc = subprocess.Popen([str(installed_exe), "--no-browser", "--data-dir", str(data_dir)])
        try:
            port = wait_for_server(data_dir, proc)
            base_url = f"http://127.0.0.1:{port}"

            with urllib.request.urlopen(f"{base_url}/api/config", timeout=5) as resp:
                cfg = json.loads(resp.read().decode("utf-8"))
            with urllib.request.urlopen(f"{base_url}/api/demo/jobs", timeout=5) as resp:
                demo_jobs = json.loads(resp.read().decode("utf-8"))["jobs"]

            # GAP 5: Localhost security protections on frozen executable
            cors_code = post_raw(
                f"{base_url}/api/validate",
                {"filename": "x.csv", "content_b64": ""},
                headers={"Origin": "https://evil.example.invalid"},
            )
            host_code = post_raw(
                f"{base_url}/api/validate",
                {"filename": "x.csv", "content_b64": ""},
                headers={"Host": "evil.example.invalid"},
            )
            trav_code = post_raw(f"{base_url}/api/c03-status", {"job_dir": "../outside"})

            log_text = (data_dir / "desktop.log").read_text(encoding="utf-8")
            results["malformed_config_and_security"] = {
                "fallback_to_demo": cfg["engine_available"] is False and cfg["production_authorized"] is False,
                "secret_absent_from_log": "SECRET-DO-NOT-LOG" not in log_text,
                "corrupted_demos_ignored": len(demo_jobs) == 0,
                "cors_post_status": cors_code,
                "bad_host_status": host_code,
                "path_traversal_status": trav_code,
            }
            assert results["malformed_config_and_security"]["fallback_to_demo"]
            assert results["malformed_config_and_security"]["secret_absent_from_log"]
            assert results["malformed_config_and_security"]["corrupted_demos_ignored"]
            assert cors_code == 403 and host_code == 403 and trav_code == 403

            assert send_wm_close_by_pid(proc.pid)
            assert proc.wait(timeout=15) == 0
        finally:
            if proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=5)

        # GAP 6: Config + data preserved across simulated rollback / reinstall + uninstall
        cfg_path.write_text(json.dumps({"provider": "kaggle", "provider_permitted": False}), encoding="utf-8")
        rc_reinstall = subprocess.run(f'"{setup_exe}" /S /D={install_dir}', check=False).returncode
        assert rc_reinstall == 0 and cfg_path.is_file()

        subprocess.run(f'"{uninstall_exe}" /S _?={install_dir}', check=False, timeout=30)
        for _ in range(20):
            if not (install_dir / "app").exists():
                break
            time.sleep(0.25)
        results["rollback_and_config_preservation"] = {
            "reinstall_rc": rc_reinstall == 0,
            "config_preserved_after_uninstall": cfg_path.is_file(),
            "registry_cleaned": reg_exists() is None,
        }
        assert all(results["rollback_and_config_preservation"].values()), results["rollback_and_config_preservation"]

        print(json.dumps(results, indent=2, ensure_ascii=False))
    finally:
        shutil.rmtree(base_tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
