"""Notebook reference functions. Verify hashes before selecting audited code."""

import ast
import hashlib
import json
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PRIVATE = ROOT / "legacy/private"
SOURCES = {
    "M": ("Product_Classifier_Kaggle_Qwen35_Multivision_FIXED.ipynb",
          "50608c830222302744e91206a0eeb13f8ea8cfa748cac29c923b99f32f5108dd"),
    "R": ("Product_Classifier_Kaggle_RESUME_4015_DETAILED_LOG.ipynb",
          "19da24af95eee22be030aa95e48d818a3520b424bdcd009faf84b7be347b01b0"),
}
CELLS = {
    ("M", 5): "5696e66b631a90a4789756acdb6d24cf2e78c27d0262108f43bb9a7c044ec72a",
    ("M", 7): "19edde25ee14e9fc22764014fc5419c8507408135499a94da72eded190e228ba",
    ("M", 9): "7d37e5f82d0871c12f5709aca55ae71f0c13f2804ad4ff49a006f5a0acf8d00b",
    ("M", 11): "da9f24033787f71bc73ecd4def715d2bdff572506c51c3129e26f4b6a7115cd4",
    ("M", 13): "4504970a02081408b0809394dbcacd845a65f5a90c641f1a1e08fc010f1959b6",
    ("M", 15): "ac0999490a1edcac6ebaeaa41d33eafdeed5d610da566f819f74ece1458e6f1e",
    ("M", 17): "eebc7da191cb9989601542d71322ebc22c561902967826f5b7400cf74ec8fa0c",
    ("M", 19): "20ef27d8a7575441ef24df6edb2b3584ea800c048a20777d94af8f8a5971cdfe",
    ("M", 21): "ed646251443e02414f7fbb2a89a61812405efa109ba04c748a8cb57961569b8e",
    ("R", 9): "7797f5ddfd9f5a2bdee8962aa9557ebe4b4396d9c2dd88a6ddfd99b06b3327fe",
    ("R", 21): "8ab053fa2776303eb70519bf3137cb083131066649aed3a69ecf69c74358c476",
}


@lru_cache
def notebook(alias):
    name, digest = SOURCES[alias]
    raw = (PRIVATE / name).read_bytes()
    if hashlib.sha256(raw).hexdigest() != digest:
        raise AssertionError(f"Notebook integrity check failed: {name}")
    return json.loads(raw)


@lru_cache
def cell(alias, index):
    item = notebook(alias)["cells"][index]
    source = "".join(item["source"])
    if item["cell_type"] != "code" or hashlib.sha256(source.encode()).hexdigest() != CELLS[alias, index]:
        raise AssertionError(f"Cell integrity check failed: {alias}{index}")
    return source


def run_cell(alias, index, namespace, *, first=1, last=None, omit_lines=()):
    """Execute only selected complete AST statements on injected synthetic inputs."""
    tree = ast.parse(cell(alias, index))
    tree.body = [
        node for node in tree.body
        if first <= node.lineno and (last is None or node.end_lineno <= last) and node.lineno not in omit_lines
    ]
    if not tree.body:
        raise AssertionError(f"No verified statements selected in {alias}{index}")
    exec(compile(tree, f"<audited {alias}{index}>", "exec"), namespace)
    return namespace
