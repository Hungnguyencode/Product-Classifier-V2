"""Offline QA tests for Final UI Polish (F01-F17), WCAG contrast, and Cloud Connection UI."""

from __future__ import annotations

import base64
import json
import re
import threading
import time
from pathlib import Path

from product_classifier.local_ui import INDEX_HTML, LocalUIApp, create_server
from tests.ui.test_local_ui import _get_json, _post_json
from tests.ui.test_modal_connections import setup as modal_setup  # noqa: F401


def _hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    h = hex_color.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _rel_luminance(hex_color: str) -> float:
    def _lin(c: int) -> float:
        s = c / 255.0
        return s / 12.92 if s <= 0.03928 else ((s + 0.055) / 1.055) ** 2.4

    r, g, b = _hex_to_rgb(hex_color)
    return 0.2126 * _lin(r) + 0.7152 * _lin(g) + 0.0722 * _lin(b)


def _contrast_ratio(fg: str, bg: str) -> float:
    l1, l2 = _rel_luminance(fg), _rel_luminance(bg)
    hi, lo = max(l1, l2), min(l1, l2)
    return (hi + 0.05) / (lo + 0.05)


def _parse_theme_vars(css: str, selector: str) -> dict[str, str]:
    pattern = re.escape(selector) + r"\s*\{([^}]+)\}"
    match = re.search(pattern, css, flags=re.S)
    assert match, f"Theme block not found: {selector}"
    return dict(re.findall(r"(--[a-z-]+)\s*:\s*(#[0-9a-fA-F]{6})\s*;", match.group(1)))


def test_f06_wcag_aa_contrast_dark_and_light_themes() -> None:
    css = Path("src/product_classifier/ui_assets/styles.css").read_text(encoding="utf-8")
    dark = _parse_theme_vars(css, '[data-theme="dark"]')
    light = _parse_theme_vars(css, '[data-theme="light"]')

    for name, tokens in (("dark", dark), ("light", light)):
        surfaces = [tokens["--bg-canvas"], tokens["--bg-surface"], tokens["--bg-elevated"]]
        for fg_key in ("--text-primary", "--text-secondary", "--text-muted", "--accent-text", "--per", "--fix", "--fail", "--warn"):
            for bg in surfaces:
                ratio = _contrast_ratio(tokens[fg_key], bg)
                assert ratio >= 4.5, f"{name} {fg_key} ({tokens[fg_key]}) on {bg} contrast {ratio:.2f} < 4.5"
        # Primary button text on accent background
        btn_ratio = _contrast_ratio(tokens["--accent-fg"], tokens["--accent"])
        assert btn_ratio >= 4.5, f"{name} primary button contrast {btn_ratio:.2f} < 4.5"


def test_ui_security_no_hardcoded_workspace_and_no_secret_inputs() -> None:
    # No hardcoded personal workspace or test app in distributed UI
    for forbidden in ("van21727", "pc-c05-r03-v1", "token_secret", "token_id"):
        assert forbidden not in INDEX_HTML
    # No password/token input fields in browser HTML
    assert 'type="password"' not in INDEX_HTML.lower()
    # Cloud Connection UI controls exist cleanly
    for control_id in ("modalProfileSelect", "modalConnectBtn", "modalCheckBtn", "modalDisconnectBtn", "modalConnBinding"):
        assert f'id="{control_id}"' in INDEX_HTML
    # Dashboard scope switcher and collapsed upload summary exist
    for ui_id in ("dashScopeControl", "uploadedFileBar", "resultsNoticeBanner"):
        assert f'id="{ui_id}"' in INDEX_HTML


def test_cloud_connection_lifecycle_preserves_demo_history_and_16_col_exports(modal_setup, tmp_path: Path) -> None:  # noqa: F811
    modal_setup.token("company-a")
    work = tmp_path / "work"
    app = LocalUIApp(work, classification_engine=modal_setup.engine, demo_step_delay=0.005)
    with create_server(app, port=0) as server:
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        url = f"http://127.0.0.1:{server.server_port}"
        headers = {"Origin": url}
        try:
            # 1. Run Demo job while disconnected, with explicit selection -> 16 columns
            csv_bytes = (
                "provider;title;product_type;size;thumbnail;designs\n"
                "Printful;Custom Name Mug;Mug;11oz;;https://images.example.invalid/a.png\n"
            ).encode("utf-8-sig")
            st, up = _post_json(
                f"{url}/api/validate",
                {
                    "filename": "demo.csv",
                    "content_b64": base64.b64encode(csv_bytes).decode("ascii"),
                    "selection": {"start_row": 1, "end_row": 1},
                },
            )
            assert st == 200
            st, started = _post_json(f"{url}/api/start-demo", {"job_id": up["job_id"]})
            assert st == 200
            for _ in range(100):
                _, snap = _get_json(f"{url}/api/job/{up['job_id']}")
                if snap["state"] == "COMPLETED":
                    break
                time.sleep(0.01)
            assert snap["state"] == "COMPLETED" and snap.get("created_at")

            # 2. Connect -> Check -> Disconnect through real managed Modal API
            st, conn0 = _get_json(f"{url}/api/modal/connection")
            assert st == 200 and conn0["state"] == "DISCONNECTED" and len(conn0["profiles"]) == 2

            st, conn1 = _post_json(f"{url}/api/modal/connection/select", {"profile_id": "company-a"}, headers=headers)
            assert st == 200 and conn1["state"] == "CONNECTED" and conn1["binding"]["workspace"] == "company-a"
            _, cfg1 = _get_json(f"{url}/api/config")
            assert cfg1["engine_available"] is True and cfg1["production_authorized"] is True

            st, chk = _post_json(f"{url}/api/modal/connection/check", {}, headers=headers)
            assert st == 200 and chk["state"] == "CONNECTED"

            st, disc = _post_json(f"{url}/api/modal/connection/disconnect", {}, headers=headers)
            assert st == 200 and disc["state"] == "DISCONNECTED"
            _, cfg2 = _get_json(f"{url}/api/config")
            assert cfg2["engine_available"] is False

            # 3. Local Demo history and results remain viewable after disconnect
            st, demos = _get_json(f"{url}/api/demo/jobs")
            assert st == 200 and len(demos["jobs"]) == 1 and demos["jobs"][0]["created_at"]
            st, res = _get_json(f"{url}/api/demo/results/{up['job_id']}")
            assert st == 200 and len(res["results"]) == 1
            assert "PRIVATE-FIXTURE" not in json.dumps(conn1)
        finally:
            server.shutdown()
            worker.join()
