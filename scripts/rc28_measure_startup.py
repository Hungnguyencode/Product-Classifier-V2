"""Measure how long the Desktop app takes from launch to a usable Modal connection (RC.28, PO 2026-12-11).

Launches the given ProductClassifierV2.exe (the real data directory, the saved connection), polls the loopback
GET /api/modal/connection and records, from the launch:

* ui_s: the local UI answers;
* usable_s: the connection is shown as usable (CONNECTED and can_start), possibly while it is verified again;
* verified_s: the connection is verified (CONNECTED, can_start, not verifying);
* the first state shown (to see "Đang kết nối lại…" instead of "Chưa kết nối · Demo").

It then closes only the instance it started. It refuses to run while another instance is open, and sends no data:
each start makes the same read-only scope check on Modal as any app start (a small CPU call, no GPU, no rows).
Output: one JSON line per run plus a median summary, printed and appended to --out.
"""
from __future__ import annotations

import argparse
import json
import os
import statistics
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

DATA = Path(os.environ.get("LOCALAPPDATA", "")) / "ProductClassifierV2"


def running(image="ProductClassifierV2.exe"):
    listing = subprocess.run(["tasklist", "/FI", f"IMAGENAME eq {image}", "/FO", "CSV", "/NH"],
                             capture_output=True, text=True, check=False).stdout
    return [line for line in listing.splitlines() if line.startswith(f'"{image}"')]


def connection(port):
    request = urllib.request.Request(f"http://127.0.0.1:{port}/api/modal/connection")
    with urllib.request.urlopen(request, timeout=2) as response:
        return json.loads(response.read())


def shown(status):
    if status.get("state") == "CONNECTED" and status.get("verifying"):
        return "CONNECTED_VERIFYING"
    if status.get("restoring") and status.get("state") != "CONNECTED":
        return "RECONNECTING"
    return status.get("state")


def measure(exe, timeout):
    port_file = DATA / "port.txt"
    started = time.perf_counter()
    process = subprocess.Popen([str(exe)])
    result = {"ui_s": None, "usable_s": None, "verified_s": None, "states": []}
    try:
        while time.perf_counter() - started < timeout:
            try:
                status = connection(int(port_file.read_text(encoding="ascii").strip()))
            except (OSError, ValueError):
                time.sleep(0.1)
                continue
            elapsed = round(time.perf_counter() - started, 2)  # When the answer arrived.
            result["ui_s"] = result["ui_s"] or elapsed
            label = shown(status)
            if not result["states"] or result["states"][-1][0] != label:
                result["states"].append([label, elapsed])
            ready = status.get("state") == "CONNECTED" and status.get("can_start")
            if ready and result["usable_s"] is None:
                result["usable_s"] = elapsed
            if ready and not status.get("verifying"):
                result["verified_s"] = elapsed
                break
            if not status.get("restoring") and status.get("state") != "CONNECTED" and elapsed > 5:
                result["failure"] = status.get("restore_failure") or status.get("error")
                break
            time.sleep(0.1)
    finally:
        subprocess.run(["taskkill", "/PID", str(process.pid), "/T"], capture_output=True, check=False)
        try:
            process.wait(15)
        except subprocess.TimeoutExpired:
            subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], capture_output=True, check=False)
            process.wait(15)
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--exe", required=True, type=Path)
    parser.add_argument("--label", required=True, help="before / after, written with each run")
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--timeout", type=float, default=180)
    parser.add_argument("--pause", type=float, default=5, help="Seconds between runs")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    if running():
        sys.exit("ProductClassifierV2.exe is open: close it first (this script never closes an app it did not start)")
    runs = []
    for number in range(1, args.runs + 1):
        run = {"label": args.label, "run": number, **measure(args.exe, args.timeout)}
        runs.append(run)
        print(json.dumps(run, ensure_ascii=False), flush=True)
        with args.out.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(run, ensure_ascii=False) + "\n")
        time.sleep(args.pause)
    summary = {"label": args.label, "runs": len(runs)}
    for key in ("ui_s", "usable_s", "verified_s"):
        values = [run[key] for run in runs if run[key] is not None]
        summary[key] = {"median": statistics.median(values), "min": min(values), "max": max(values)} if values else None
    print(json.dumps(summary, ensure_ascii=False))
    with args.out.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps({"summary": summary}, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
