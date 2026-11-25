"""Rebuild the self-contained Kaggle notebook from audited, allowlisted inputs."""

import ast
import hashlib
import json
from pathlib import Path
from pprint import pformat

KIT = Path(__file__).resolve().parent
ROOT = KIT.parents[1]
OUT = KIT / "G1b_Kaggle_Verification.ipynb"
MAIN = "Product_Classifier_Kaggle_Qwen35_Multivision_FIXED.ipynb"
NOTEBOOK_SHA = "50608c830222302744e91206a0eeb13f8ea8cfa748cac29c923b99f32f5108dd"
CELL_SHA = {
    11: "da9f24033787f71bc73ecd4def715d2bdff572506c51c3129e26f4b6a7115cd4",
    13: "4504970a02081408b0809394dbcacd845a65f5a90c641f1a1e08fc010f1959b6",
    15: "ac0999490a1edcac6ebaeaa41d33eafdeed5d610da566f819f74ece1458e6f1e",
}
SELECTIONS = {
    11: ("CLIP_CAPTIONS",),
    13: ("split_urls", "image_to_rgb", "bytes_to_images", "load_row_artworks"),
    15: ("CLASSIFICATION_RULES", "image_key", "get_ocr_text", "get_face_count", "get_clip_results",
         "json_from_qwen", "qwen_inference", "image_cache", "classify_one_image", "combine_row"),
}
ENGINE_FILES = (
    "__init__.py", "captions.py", "checkpoint.py", "classifier.py", "config.py",
    "dataset.py", "engine.py", "evidence.py", "media.py", "prompt.py", "qwen.py",
)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def reference_source():
    raw = (ROOT / "legacy/private" / MAIN).read_bytes()
    if digest(raw) != NOTEBOOK_SHA:
        raise ValueError("Main notebook SHA-256 mismatch")
    cells = json.loads(raw)["cells"]
    blocks = []
    for index, names in SELECTIONS.items():
        cell = cells[index]
        source = "".join(cell["source"])
        if cell["cell_type"] != "code" or digest(source.encode()) != CELL_SHA[index]:
            raise ValueError(f"Main cell {index} SHA-256 mismatch")
        selected = {}
        for node in ast.parse(source).body:
            name = None
            if isinstance(node, ast.FunctionDef):
                name = node.name
            elif isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
                name = node.targets[0].id
            if name in names:
                selected[name] = ast.get_source_segment(source, node)
        if tuple(selected) != names:
            raise ValueError(f"Unexpected reference declarations in Main cell {index}")
        blocks.extend(selected.values())
    return "\n\n".join(blocks) + "\n"


def package_files():
    files = {f"product_classifier/{name}": (ROOT / "src/product_classifier" / name).read_text(encoding="utf-8")
             for name in ENGINE_FILES}
    files.update({f"g1b_kit/{name}": (KIT / name).read_text(encoding="utf-8")
                  for name in ("verify.py", "corpus.py", "locks.py")})
    files["reference.txt"] = reference_source()
    files["provenance.json"] = json.dumps({
        "reference_notebook_sha256": NOTEBOOK_SHA,
        "reference_cells_sha256": CELL_SHA,
        "reference_selections": SELECTIONS,
        "files": {path: digest(text.encode()) for path, text in files.items()},
    }, indent=2) + "\n"
    return files


def notebook_bytes():
    def cell(kind, identity, content, metadata=None):
        value = {"cell_type": kind, "id": identity, "metadata": metadata or {},
                 "source": content.splitlines(keepends=True)}
        if kind == "code":
            value.update(execution_count=None, outputs=[])
        return value

    intro = """# G1b · V1 inference verification

Use a private Kaggle notebook, a T4 accelerator, and Internet for public packages and model artifacts. Use a fresh session, then select **Run All**. Only logical CUDA device 0 is used.

The default corpus is synthetic. To compare an explicitly authorized local snapshot, set both fields below. This notebook reads bytes from the attached snapshot during that run.

Download **G1b_verification_report.zip** from the output files. Keep a copy even if setup fails. This run is evidence for PO review.
"""
    settings = """AUTHORIZED_MANIFEST = None  # Default: synthetic. Set the attached manifest path only after approval.
AUTHORIZATION_ID = None    # Must match the manifest's non-secret approval reference.
EXPECTED_PLATFORM = None   # Optional example for a repeat: {"python": "...", "torch": "...", "cuda": "..."}
"""
    payload = "FILES = " + pformat(package_files(), width=112, sort_dicts=False) + "\n"
    execution = """import json
import subprocess
import sys
import tempfile
from pathlib import Path
from zipfile import ZipFile

from IPython.display import FileLink, display

work = Path(tempfile.mkdtemp(prefix="g1b-"))
for relative, source in FILES.items():
    path = work / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(source.encode("utf-8"))
archive = Path("/kaggle/working/G1b_verification_report.zip")
(work / "settings.json").write_text(json.dumps(dict(authorized_manifest=AUTHORIZED_MANIFEST,
    authorization_id=AUTHORIZATION_ID, expected_platform=EXPECTED_PLATFORM)), encoding="utf-8")
subprocess.run([sys.executable, "-m", "g1b_kit.verify", str(archive)], cwd=work, check=True)
with ZipFile(archive) as result:
    report = json.loads(result.read("verification.json"))
print(f"Scope: {report['scope']} | Status: {report['run_status']} | Stage: {report['stage']}")
print(f"Differing rows: {report.get('differing_rows', 'unavailable')}")
display(FileLink(archive.name))
if report["run_status"] != "completed":
    raise RuntimeError("Verification stopped. Download the report to see the failing stage.")
"""
    notebook = {
        "nbformat": 4, "nbformat_minor": 5,
        "metadata": {"kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
                     "language_info": {"name": "python"}},
        "cells": [cell("markdown", "instructions", intro), cell("code", "settings", settings),
                  cell("code", "bundle", payload, {"jupyter": {"source_hidden": True}}),
                  cell("code", "verification", execution)],
    }
    return (json.dumps(notebook, ensure_ascii=False, indent=1) + "\n").encode()


if __name__ == "__main__":
    OUT.write_bytes(notebook_bytes())
    print(OUT.name)
