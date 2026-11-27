"""Build the self-contained C06 notebook from an allowlisted source bundle."""

import base64
import json
import zlib
from pathlib import Path
from textwrap import wrap

ROOT = Path(__file__).resolve().parents[2]
OUT = Path(__file__).with_name("C06_GPU_Benchmark.ipynb")
ENGINE_MODULES = (
    "__init__", "captions", "checkpoint", "classifier", "classifier_v2", "config",
    "dataset", "engine", "engine_v2", "evidence", "media", "policy_v2", "profile_v2",
    "prompt", "qwen", "quality_v21", "remote_artifacts", "runtime_v2",
)
KIT_FILES = (
    "c04/benchmark.py", "c06/benchmark.py", "c06/corpus.py",
    "g1b/verify.py", "g1b/corpus.py", "g1b/locks.py",
)
SETTINGS = """RUN_GPU = False  # Enable only after PO and provider authorization.
ROWS = 72         # 72–144 synthetic rows. Each arm receives identical bytes.
"""
EXECUTION = """if not RUN_GPU:
    print("GPU execution disabled. Review the settings after authorization.")
else:
    import base64
    import json
    import subprocess
    import sys
    import tempfile
    import zlib
    from pathlib import Path
    from zipfile import ZIP_DEFLATED, ZipFile

    from IPython.display import FileLink, display

    if type(ROWS) is not int or not 72 <= ROWS <= 144:
        raise ValueError("Choose 72–144 synthetic rows")
    output = Path("/kaggle/working")
    root = Path(tempfile.mkdtemp(prefix="c06-"))
    source, work = root / "source", root / "work"
    work.mkdir()
    for relative, code in json.loads(zlib.decompress(base64.b64decode(BUNDLE))).items():
        file = source / relative
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(code.encode("utf-8"))
    child = subprocess.run(
        [sys.executable, "-m", "verification.c06.benchmark", "gpu",
         str(work), "--rows", str(ROWS)], cwd=source,
    )
    archive = output / "C06_gpu_report.zip"
    with ZipFile(archive, "w", compression=ZIP_DEFLATED) as result:
        for pattern in ("comparison.json", "*/arm.json", "*/trace.json"):
            for file in sorted(work.glob(pattern)):
                result.write(file, file.relative_to(work))
    display(FileLink(archive.name, url_prefix="/kaggle/working/"))
    report_path = work / "comparison.json"
    if not report_path.is_file():
        raise RuntimeError(f"No comparison report. Benchmark process exit code: {child.returncode}")
    report = json.loads(report_path.read_bytes())
    for arm, state in report["arms"].items():
        if state == "completed":
            run = json.loads((work / arm / "arm.json").read_bytes())
            print(arm, run["counts"], round(run["rows_per_hour"], 2), "rows/hour")
    if report["status"] != "completed":
        raise RuntimeError("Benchmark incomplete. Download C06_gpu_report.zip for diagnostics.")
    print("Differing public records:", {arm: len(rows) for arm, rows in report["parity"].items()})
"""


def source_bundle():
    files = {}
    for module in ENGINE_MODULES:
        relative = f"product_classifier/{module}.py"
        files[relative] = (ROOT / "src" / relative).read_text(encoding="utf-8")
    for item in KIT_FILES:
        relative = f"verification/{item}"
        files[relative] = (ROOT / relative).read_text(encoding="utf-8")
    return files


def notebook_bytes():
    def cell(kind, identity, source, metadata=None):
        value = {"cell_type": kind, "id": identity, "metadata": metadata or {},
                 "source": source.splitlines(keepends=True)}
        if kind == "code":
            value.update(execution_count=None, outputs=[])
        return value

    intro = """# C06 · V2 GPU performance QA

Use an authorized private Kaggle notebook, a fresh **GPU T4 ×2** session and Internet for pinned public packages and models. Set `RUN_GPU = True`, then select **Run All**. This notebook generates synthetic media locally and tests Single, Dual Qwen and Hybrid Qwen/CLIP in separate processes. Both engine caches are disabled. Use the 72-row default for the first run.

Download **C06_gpu_report.zip** from notebook output. It contains the comparison, each arm's metrics and the timing traces. The kit has no customer media or historical dataset.
"""
    payload = json.dumps(source_bundle(), ensure_ascii=False, sort_keys=True).encode()
    encoded = base64.b64encode(zlib.compress(payload, level=9)).decode()
    bundle = "BUNDLE = (\n" + "".join(f'    "{line}"\n' for line in wrap(encoded, 112)) + ")\n"
    notebook = {
        "nbformat": 4, "nbformat_minor": 5,
        "metadata": {"kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"}},
        "cells": [cell("markdown", "instructions", intro), cell("code", "settings", SETTINGS),
                  cell("code", "bundle", bundle, {"jupyter": {"source_hidden": True}}),
                  cell("code", "benchmark", EXECUTION)],
    }
    return (json.dumps(notebook, ensure_ascii=False, indent=1) + "\n").encode()


if __name__ == "__main__":
    OUT.write_bytes(notebook_bytes())
    print(OUT.name)
