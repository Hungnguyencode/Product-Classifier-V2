"""Focused unit tests for R05 lifecycle edge cases (shutdown guard, malformed config, snapshot hygiene)."""

from __future__ import annotations

import json
import sys
import threading
import time
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from product_classifier.local_ui import LocalUIApp
from product_classifier.ui_backend import AdminRemoteConfig


@pytest.mark.parametrize("value", [None, False, 4, [], {}])
def test_r07_invalid_modal_approval_never_enables_local_backend(tmp_path, value):
    config = tmp_path / "admin.json"
    config.write_text(json.dumps({
        "provider": "modal", "kaggle_owner": "fixture-owner", "provider_permitted": True,
        "written_approval": value, "data_approval": "fixture-data-reference",
        "media_hosts": ["media.example.invalid"], "qwen_devices": [0], "max_seconds": 120,
        "modal_app": "fixture-app", "modal_environment": "main",
    }), encoding="utf-8")
    with pytest.raises(ValueError, match="approval references must be strings"):
        AdminRemoteConfig.load(config)


def test_r05_demo_recovery_rejects_zero_byte_export_unsafe_filename_and_bool_elapsed(tmp_path: Path) -> None:
    work = tmp_path / "jobs"
    csv_bytes = (
        "provider;title;product_type;size;thumbnail;designs\n"
        "Printful;Custom Mug;Mug;11oz;https://images.example.invalid/t.jpg;https://images.example.invalid/d.png\n"
    ).encode("utf-8-sig")

    app1 = LocalUIApp(work, demo_step_delay=0.001)
    up = app1.validate_upload("good.csv", csv_bytes)
    app1.start_demo_job(up.job_id)
    for _ in range(100):
        if app1.get_demo_job(up.job_id).state == "COMPLETED":
            break
        time.sleep(0.01)
    good_dir = work / f"demo_{up.job_id}"
    good_snap = json.loads((good_dir / "demo-result.json").read_text(encoding="utf-8"))

    # Case 1: Unsafe path traversal filename
    d_bad_name = work / "demo_badname01"
    (d_bad_name / "exports").mkdir(parents=True)
    (d_bad_name / "input.csv").write_bytes(csv_bytes)
    for f in (good_dir / "exports").iterdir():
        (d_bad_name / "exports" / f.name).write_bytes(f.read_bytes())
    (d_bad_name / "demo-result.json").write_text(
        json.dumps(dict(good_snap, filename="../escape.csv")), encoding="utf-8"
    )

    # Case 2: Boolean elapsed_seconds
    d_bad_bool = work / "demo_badbool02"
    (d_bad_bool / "exports").mkdir(parents=True)
    (d_bad_bool / "input.csv").write_bytes(csv_bytes)
    for f in (good_dir / "exports").iterdir():
        (d_bad_bool / "exports" / f.name).write_bytes(f.read_bytes())
    (d_bad_bool / "demo-result.json").write_text(
        json.dumps(dict(good_snap, elapsed_seconds=True)), encoding="utf-8"
    )

    # Case 3: 0-byte corrupted export file
    d_zero_exp = work / "demo_zeroexp03"
    (d_zero_exp / "exports").mkdir(parents=True)
    (d_zero_exp / "input.csv").write_bytes(csv_bytes)
    for f in (good_dir / "exports").iterdir():
        (d_zero_exp / "exports" / f.name).write_bytes(b"" if f.name == "Combined.xlsx" else f.read_bytes())
    (d_zero_exp / "demo-result.json").write_text(json.dumps(good_snap), encoding="utf-8")

    # Restart -> only the valid completed job survives recovery
    app2 = LocalUIApp(work, demo_step_delay=0.001)
    recovered = app2.list_demo_jobs()
    assert [j["job_id"] for j in recovered] == [up.job_id]


def test_r05_desktop_blocks_close_while_demo_running_and_falls_back_on_malformed_admin_json(tmp_path: Path) -> None:
    packaging_dir = Path(__file__).resolve().parents[2] / "packaging" / "windows"
    if str(packaging_dir) not in sys.path:
        sys.path.insert(0, str(packaging_dir))
    import desktop as desktop_mod

    # Write malformed admin.json containing a dummy secret -> must fall back to Demo and never raise
    data_dir = tmp_path / "app_data"
    cfg_path = data_dir / "config" / "admin.json"
    cfg_path.parent.mkdir(parents=True)
    cfg_path.write_text('{"written_approval": "TOP-SECRET-VALUE", invalid', encoding="utf-8")

    captured_close = {}

    class _FakeRoot:
        def title(self, *_a, **_kw): pass
        def resizable(self, *_a, **_kw): pass
        def iconbitmap(self, *_a, **_kw): pass
        def protocol(self, name, fn):
            if name == "WM_DELETE_WINDOW":
                captured_close["fn"] = fn
        def deiconify(self): pass
        def after(self, *_a, **_kw): pass
        def quit(self):
            captured_close["quit_called"] = True
        def mainloop(self):
            # Simulate user clicking close while a Demo job is RUNNING -> must NOT quit
            captured_close["fn"]()

    fake_frame = MagicMock()
    fake_msgbox = MagicMock()

    with patch.object(desktop_mod.ttk, "Frame", return_value=fake_frame), \
         patch.object(desktop_mod.ttk, "Label", return_value=MagicMock()), \
         patch.object(desktop_mod.ttk, "Button", return_value=MagicMock()), \
         patch.object(desktop_mod, "messagebox", fake_msgbox), \
         patch.object(LocalUIApp, "list_demo_jobs", return_value=[{"job_id": "abc", "state": "RUNNING"}]):
        desktop_mod.desktop(_FakeRoot(), data_dir, open_browser=False)

    assert not captured_close.get("quit_called", False)
    fake_msgbox.showinfo.assert_called_once()
    assert "hoàn tất" in fake_msgbox.showinfo.call_args[0][1].lower()
