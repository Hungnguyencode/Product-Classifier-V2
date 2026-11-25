"""Derive the reviewed C07 fixture from C06, for offline provenance only."""

import csv
from pathlib import Path

from product_classifier.remote_artifacts import json_bytes, sha256
from verification.c06.corpus import make_smoke

BASE = "https://c07.example.test/media"


def freeze(folder):
    source = make_smoke(folder, BASE)
    with source.open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    assets = {f"{BASE}/{path.name}": sha256(path.read_bytes())
              for path in sorted((folder / "media").iterdir())}
    manifest = json_bytes({"version": 1, "origin": "C06 make_smoke", "rows": rows, "assets": assets})
    (folder / "manifest.json").write_bytes(manifest)
    source.unlink()
    return sha256(manifest)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    print(freeze(parser.parse_args().folder))
