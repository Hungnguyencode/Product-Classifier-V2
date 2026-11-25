"""Build the uploadable private script locally from the reviewed G1b kit."""

from pathlib import Path

from verification.g1b.build_notebook import ROOT, package_files


def source_bundle():
    files = package_files()
    files["product_classifier/remote_artifacts.py"] = (
        ROOT / "src/product_classifier/remote_artifacts.py"
    ).read_text(encoding="utf-8")
    files["c03_worker.py"] = Path(__file__).with_name("worker.py").read_text(encoding="utf-8")
    return files
