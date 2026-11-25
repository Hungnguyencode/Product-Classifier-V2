import ast
import json
from types import SimpleNamespace
from unittest.mock import Mock
from zipfile import ZipFile

import pytest

from product_classifier import V1Classifier, V1Config
from product_classifier.media import MediaLoader
from verification.g1b import build_notebook, corpus, verify


def test_reproducible_notebook_only_bundles_selected_source():
    raw = build_notebook.OUT.read_text(encoding="utf-8").encode("utf-8")
    assert raw == build_notebook.notebook_bytes()
    notebook = json.loads(raw)
    cells = {cell["id"]: cell for cell in notebook["cells"]}
    for cell in cells.values():
        if cell["cell_type"] == "code":
            ast.parse("".join(cell["source"]))
            assert cell["execution_count"] is None and cell["outputs"] == []
    payload = ast.literal_eval(ast.parse("".join(cells["bundle"]["source"])).body[0].value)
    provenance = json.loads(payload.pop("provenance.json"))
    assert provenance["files"] == {name: corpus.digest(data.encode()) for name, data in payload.items()}
    assert set(payload) == {"reference.txt", "g1b_kit/verify.py", "g1b_kit/corpus.py", "g1b_kit/locks.py",
                            *[f"product_classifier/{name}" for name in build_notebook.ENGINE_FILES]}
    reference = payload["reference.txt"]
    assert "EMBEDDED_CSV" not in reference and "_PREVIOUS_RESULTS" not in reference
    assert "https://" not in reference
    assert len(reference) < 20_000


def test_snapshot_rejects_unauthorized_paths_and_mutated_bytes(tmp_path):
    path = tmp_path / "asset.png"
    path.write_bytes(b"fixture")
    row = dict(provider="", title="s", product_type="", size="", thumbnail="", designs="a | a")
    manifest = {"scope": "authorized", "authorization_id": "approval-01", "rows": [row] * 20,
                "assets": {"a": {"path": path.name, "sha256": corpus.digest(path.read_bytes()),
                                 "content_type": "image/png"}}}
    with pytest.raises(ValueError, match="authorization"):
        corpus.freeze(manifest, tmp_path)
    assert corpus.freeze(manifest, tmp_path, "approval-01")[2]["a"][0] == b"fixture"
    path.write_bytes(b"changed")
    with pytest.raises(ValueError, match="SHA-256"):
        corpus.freeze(manifest, tmp_path, "approval-01")
    manifest["assets"]["a"]["path"] = "../escape.png"
    with pytest.raises(ValueError, match="escapes"):
        corpus.freeze(manifest, tmp_path, "approval-01")


def test_synthetic_comparison_preserves_differences_and_redacts(tmp_path):
    scope, rows, assets, sha = corpus.synthetic_snapshot(tmp_path / "fixtures")
    assert scope == "synthetic" and len(rows) == 24 and len(sha) == 64

    def pdf_backend():
        try:
            import fitz
        except ImportError:
            class Pdf:
                needs_pass = False

                def __len__(self):
                    return 6

                def load_page(self, index):
                    pixels = SimpleNamespace(width=2, height=2, samples=bytes([index] * 12))
                    return SimpleNamespace(rect=SimpleNamespace(width=2, height=2),
                                           get_pixmap=lambda **kwargs: pixels)

                def close(self):
                    pass

            return SimpleNamespace(open=lambda **kwargs: Pdf(), Matrix=lambda *args: args, csRGB=1)
        return fitz

    class StubOOM(RuntimeError):
        pass

    def predict(image, row, *args, image_limit=768):
        if row["title"] == "placeholder":
            return None, "PRIVATE fixture raw model text"
        if row["title"] == "new home" and image_limit == 768:
            raise StubOOM("PRIVATE OOM detail")
        return {"label": "fixed", "confidence": 0.88, "reason": "PRIVATE fixture evidence"}, ""

    torch = SimpleNamespace(cuda=SimpleNamespace(
        synchronize=Mock(), empty_cache=Mock(), reset_peak_memory_stats=Mock(),
        max_memory_allocated=Mock(return_value=42), max_memory_reserved=Mock(return_value=99),
        OutOfMemoryError=StubOOM,
    ))
    fake = SimpleNamespace(model=None, processor=None, oom_error=StubOOM,
                           empty_cache=torch.cuda.empty_cache, infer=predict)
    ocr = SimpleNamespace(engine=Mock(return_value=SimpleNamespace(txts=["PRIVATE OCR"])),
                          read=lambda image: "PRIVATE OCR")
    face_model = SimpleNamespace(setInputSize=Mock(), detect=Mock(return_value=(None, None)))
    face = SimpleNamespace(model=face_model, count=lambda image: 0)
    clip = SimpleNamespace(model=None, text_features=None, processor=None,
                           score=lambda image: ({}, "unavailable", 0.0))
    classifier = V1Classifier(fake, ocr=ocr, face=face, clip=clip)
    np = SimpleNamespace(asarray=lambda image: SimpleNamespace(shape=(image.height, image.width, 3)))
    cv2 = SimpleNamespace(COLOR_RGB2BGR=1, cvtColor=lambda image, flag: image)
    source = build_notebook.reference_source().encode()
    fetch, pdf = verify.snapshot_fetch(assets), pdf_backend()
    namespace = verify.legacy_namespace(source, corpus.digest(source), classifier, fetch,
                                        pdf=pdf, cv2=cv2, np=np, torch=torch)
    # A placeholder CLIP object enables the same review behavior and delegates only its score in this smoke test.
    namespace["clip_model"] = object()
    namespace["get_clip_results"] = clip.score
    legacy_events, engine_events = [], []
    namespace["qwen_inference"] = verify.trace_qwen(predict, legacy_events)
    classifier.qwen.infer = verify.trace_qwen(predict, engine_events)
    loader = MediaLoader(V1Config(), pdf=pdf)
    loader.fetch_bytes = fetch
    report = {"rows": [], "passes": {}}
    verify.compare(rows, [("legacy", namespace["load_row_artworks"], namespace["combine_row"], legacy_events),
                          ("engine", loader.load_row, classifier.combine_row, engine_events)], torch, report)
    assert len(report["rows"]) == len(rows)
    assert all(not row["differences"] for row in report["rows"])
    events = [event["exception"] for item in report["rows"] for event in item["legacy"]["model_events"]]
    assert {"StubOOM", "INVALID_JSON"} <= set(events)
    assert any("PDF_TRUNCATED" in item["engine"]["media_issues"] for item in report["rows"])
    assert any(item["engine"]["source"] == "thumbnail" for item in report["rows"])
    assert "PRIVATE" not in json.dumps(report)
    for item in report["passes"].values():
        assert item["PER"] + item["FIX"] + item["failed"] == len(rows) == item["rows"]
    assert verify.differences({"reason": "left"}, {"reason": "right"}) == ["reason"]
    assert verify.differences({"reason": None}, {}) == ["reason"]


def test_no_t4_exports_failure_without_installing(tmp_path, monkeypatch):
    def no_t4():
        raise verify.VerificationError("Select a T4 accelerator in Kaggle")

    install = Mock()
    monkeypatch.setattr(verify, "check_host", no_t4)
    monkeypatch.setattr(verify, "install_pins", install)
    path = tmp_path / "result.zip"
    report = verify.run(tmp_path, path)
    install.assert_not_called()
    assert report["run_status"] == "failed"
    assert report["fatal_error"]["stage"] == "runtime"
    assert report["parity_gate"] == "pending_PO_review"
    with ZipFile(path) as output:
        assert output.namelist() == ["verification.json"]
        assert json.loads(output.read("verification.json")) == report


def test_model_revision_requires_exact_snapshot(tmp_path):
    revision = "a" * 40
    download = Mock(return_value=str(tmp_path / revision / "config.json"))
    verify.confirm_revision(download, "fixture/model", revision)
    download.assert_called_once_with("fixture/model", "config.json", revision=revision)
    download.return_value = str(tmp_path / ("b" * 40) / "config.json")
    with pytest.raises(verify.VerificationError, match="revision"):
        verify.confirm_revision(download, "fixture/model", revision)
