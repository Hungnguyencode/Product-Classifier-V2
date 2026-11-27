import json
import sys
import time
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from PIL import Image, ImageDraw

from product_classifier.config import V1Config
from product_classifier.engine_v2 import ClassificationEngine, EngineConfig
from product_classifier.media import MediaLoader
from product_classifier.policy_v2 import SYSTEM_PROMPT, parse_assessment
from product_classifier.quality_v21 import CANDIDATES, CandidateMediaLoader, parse_candidate
from product_classifier.remote_artifacts import json_bytes, sha256
from product_classifier.runtime_v2 import Runtime
from tests.parity.test_engine_v2 import helpers
from tests.parity.test_quality_benchmark import cohort, create_media, po_manifest, wire_run
from verification.c08 import attempt_ledger, gpu_bundle, gpu_worker
from verification.c09.experiment import evaluate


@pytest.mark.parametrize("ink,background", [("white", 40), ("black", 255), ("mixed", 119)])
def test_alpha_retains_ink_and_semitransparent_edges(ink, background):
    img = Image.new("RGBA", (40, 20), (1, 2, 3, 0))
    draw = ImageDraw.Draw(img)
    draw.rectangle((5, 5, 14, 14), fill="black" if ink == "black" else "white")
    if ink == "mixed":
        draw.rectangle((20, 5, 29, 14), fill="black")
    draw.point((4, 5), fill=(255, 255, 255, 64) if ink != "black" else (0, 0, 0, 64))
    actual = CandidateMediaLoader(V1Config()).image_to_rgb(img)
    assert actual.getpixel((0, 0)) == (background,) * 3
    assert actual.getpixel((6, 6)) == ((0,) * 3 if ink == "black" else (255,) * 3)
    assert 0 < actual.getpixel((4, 5))[0] < 255
    if ink == "mixed":
        assert actual.getpixel((21, 6)) == (0,) * 3
    if ink == "white":
        legacy = MediaLoader(V1Config()).image_to_rgb(img)
        assert legacy.getpixel((0, 0)) == legacy.getpixel((6, 6)) == (255,) * 3


@pytest.mark.parametrize("mode,color", [("RGB", (12, 34, 56)), ("RGBA", (12, 34, 56, 255)), ("L", 77)])
def test_opaque_control_images_keep_exact_v1_pixels(mode, color):
    image = Image.new(mode, (80, 30), color)
    assert CandidateMediaLoader(V1Config()).image_to_rgb(image).tobytes() == (
        MediaLoader(V1Config()).image_to_rgb(image).tobytes()
    )


def test_palette_and_grayscale_alpha_decode():
    loader = CandidateMediaLoader(V1Config())
    gray = Image.new("LA", (2, 2), (255, 0))
    gray.putpixel((0, 0), (255, 255))
    palette = Image.new("P", (2, 2))
    palette.putpalette([0, 0, 0, 255, 255, 255] + [0] * 762)
    palette.info["transparency"] = 0
    palette.putpixel((0, 0), 1)
    for img in (gray, palette):
        rgb = loader.image_to_rgb(img)
        assert rgb.getpixel((0, 0)) == (255, 255, 255)
        assert rgb.getpixel((1, 1)) == (40, 40, 40)


def raw_result(**fields):
    return json.dumps(dict({"classification": "FIX", "confidence": 0.9, "needs_review": False,
                            "evidence": ["generic_design"]}, **fields))


def test_candidate_parser_recovers_ambiguity_free_output_without_storing_text():
    raw = "Here is the result\n```json\n" + raw_result(evidence=["personal_name", "religious_art", "customer text"]) + "\n```"
    assessment, codes = parse_candidate(raw)
    assert assessment.classification == "FIX" and assessment.needs_review
    assert assessment.evidence == ("personal_text",)
    assert set(codes) == {"QWEN_JSON_WRAPPED", "QWEN_EVIDENCE_ALIAS", "QWEN_EVIDENCE_OMITTED"}
    assert parse_assessment(raw) is None
    no_evidence = '{"classification":"PER","confidence":1,"needs_review":false}'
    assert parse_candidate(no_evidence)[0].evidence == ()


@pytest.mark.parametrize("raw", [
    raw_result() + raw_result(classification="PER"),
    '{"classification":"PER","classification":"FIX","confidence":0.9,"needs_review":false}',
    raw_result(confidence=True), raw_result(confidence=float("nan")), raw_result(needs_review=None),
    raw_result(evidence=[3]), raw_result(classification="FAILED"), raw_result()[:-1],
    "classification is PER. " + raw_result(), "[" + raw_result() + "]",
    raw_result(label="PER"), " " * 9000 + raw_result(),
])
def test_candidate_parser_rejects_invalid_or_conflicting_output(raw):
    assert parse_candidate(raw) == (None, ("QWEN_INVALID_OUTPUT",))


def wait(engine, job):
    deadline = time.monotonic() + 5
    while True:
        status = engine.status(job)
        if status["state"] not in ("STARTING", "RUNNING"):
            return status
        assert time.monotonic() < deadline
        time.sleep(0.02)


def test_candidate_isolation_checkpoint_resume_and_diagnostic_cache(tmp_path):
    calls = Mock()

    class Qwen:
        system_prompt = SYSTEM_PROMPT
        oom_error = MemoryError

        def generate(self, *_args, **_kwargs):
            calls(self.system_prompt)
            return "Result: " + raw_result()

    adapter = Qwen()
    runtime = Runtime((adapter,), helpers(), (0,))

    def load_media(*_):
        return {"artworks": [{"image": Image.new("RGB", (2, 2)), "source": "design"}], "errors": []}

    def engine(candidate):
        return ClassificationEngine(tmp_path, load_row=load_media, config=EngineConfig(candidate=candidate),
                                    runtime_factory=lambda _: runtime)

    rows = [dict.fromkeys(("provider", "title", "product_type", "size", "thumbnail", "designs"), "")] * 3
    baseline = engine(None)
    research = {key: engine(key) for key in CANDIDATES}
    assert len({baseline.signature, *(job.signature for job in research.values())}) == 5
    assert CANDIDATES["A"].prompt == SYSTEM_PROMPT
    assert CANDIDATES["B"].prompt.startswith(SYSTEM_PROMPT) and CANDIDATES["C"].prompt.startswith(CANDIDATES["B"].prompt)
    job = research["B"].start(rows, max_rows=2)
    assert wait(research["B"], job)["state"] == "INTERRUPTED"
    assert calls.call_count == 1
    committed = research["B"].results(job)
    assert {row["classification"] for row in committed} == {"FIX"}
    assert {tuple(row["errors"]) for row in committed} == {("QWEN_JSON_WRAPPED",)}
    for other in (baseline, research["A"], research["C"], research["B2"]):
        with pytest.raises(ValueError, match="fingerprint"):
            other.resume(job)
    research["B"].resume(job)
    assert wait(research["B"], job)["state"] == "COMPLETED"
    assert research["B"].results(job)[:2] == committed
    assert adapter.system_prompt == SYSTEM_PROMPT
    baseline_job = baseline.start(rows[:1])
    assert wait(baseline, baseline_job)["state"] == "COMPLETED"
    assert baseline.results(baseline_job)[0]["status"] == "failed"
    assert calls.call_args.args == (SYSTEM_PROMPT,)


def test_challenge_bundle_runs_distinct_candidate_and_scores_saved_v2(tmp_path, monkeypatch, cohort):
    media_dir = tmp_path / "media"
    media_dir.mkdir()
    media = create_media(media_dir, cohort)
    media_sha = sha256(json_bytes(media))
    saved = wire_run(cohort, "v2", ("PER", "FIX", None))
    saved["media_sha256"] = media_sha
    saved["rows"][0].update(media_cohort="degraded_media_or_thumbnail", source_used="thumbnail")
    saved["rows"][2].update(media_cohort="no_decodable_media", errors=["NO_DECODABLE_MEDIA"])
    saved_sha = sha256(json_bytes(saved))
    selection = {"version": 1, "purpose": "c09_development_only", "cohort_sha256": "cohort",
                 "media_sha256": media_sha, "baseline_sha256": saved_sha, "job_row_indices": [0, 2],
                 "groups": {"0": "per_control", "2": "technical_control"}}
    approval = {"version": 1, "provider": "kaggle", "provider_permitted": True, "run_approval_ref": "fixture",
                "data_approval_ref": "fixture", "cohort_sha256": "cohort", "media_sha256": media_sha,
                "transfer": ["rows", "media", "checkpoints", "predictions"]}
    root = tmp_path / "bundle"
    with pytest.raises(ValueError, match="explicitly cover"):
        gpu_bundle.pack(cohort, "cohort", media, media_sha, media_dir, approval, root, selection=selection)
    approval["selection_sha256"] = sha256(json_bytes(selection))
    packed = gpu_bundle.pack(cohort, "cohort", media, media_sha, media_dir, approval, root, selection=selection)
    assert packed["media_files"] == 1 and packed["rows"] == 2
    manifest = json.loads((root / "bundle.json").read_bytes())
    rows = json.loads((root / "input.json").read_bytes())["entries"]
    assert [row["original_row_index"] for row in rows] == [99, 97]
    assert rows[1]["job_row_index"] == 1 and all("weight" not in row for row in rows)
    assert not (root / "verification/c09").exists()

    monkeypatch.setitem(sys.modules, "torch", SimpleNamespace(cuda=SimpleNamespace(synchronize=Mock())))
    monkeypatch.setenv("HF_HUB_OFFLINE", "0")
    monkeypatch.setenv("TRANSFORMERS_OFFLINE", "0")
    monkeypatch.setattr(gpu_worker, "prepare_runtime", lambda *_: {"fixture": True})
    monkeypatch.setattr(gpu_worker, "environment", lambda *_, **__: saved["environment"])
    called = Mock()

    class Qwen:
        system_prompt = SYSTEM_PROMPT
        oom_error = MemoryError

        def generate(self, *_args, **_kwargs):
            called(self.system_prompt)
            return raw_result(classification="PER")

    monkeypatch.setattr(gpu_worker, "load_runtime", lambda *_a, **_k: Runtime((Qwen(),), helpers(), (0,)))
    digest = packed["bundle_sha256"]
    ledger = {"bundle_sha256": digest, "row_count": 2, "max_rows": 1,
              "arms": {"v2-B": {"pending": None, "accepted": []}, "v2-C": {"pending": None, "accepted": []}}}
    first = attempt_ledger.reserve(ledger, "v2-B")
    path = tmp_path / first["output"]
    a1 = gpu_worker.attempt(root, digest, "v2", path, 1, ticket=first)
    attempt_ledger.accept(ledger, "v2-B", path, a1["attempt_sha256"])
    second = attempt_ledger.reserve(ledger, "v2-B")
    out = tmp_path / second["output"]
    with pytest.raises(ValueError, match="matching partial checkpoint"):
        gpu_worker.attempt(root, digest, "v2", out, 1, resume=path, resume_sha256=a1["attempt_sha256"],
                           ticket=dict(second, candidate="C"))
    a2 = gpu_worker.attempt(root, digest, "v2", out, 1, resume=path, resume_sha256=a1["attempt_sha256"],
                            ticket=second)
    attempt_ledger.accept(ledger, "v2-B", out, a2["attempt_sha256"])
    called.assert_called_once_with(CANDIDATES["B"].prompt)
    candidate = json.loads((out / "predictions.json").read_bytes())
    result = evaluate(cohort, "cohort", po_manifest(cohort), saved, saved_sha, candidate, manifest, digest, selection)
    assert result["scope"] == "development_challenge"
    assert result["metrics"]["candidate_v21"]["raw"]["total"] == 2
    assert result["metrics"]["candidate_v21"]["raw"]["failed"] == 1
    with pytest.raises(ValueError, match="identified V2.1"):
        evaluate(cohort, "cohort", po_manifest(cohort), saved, saved_sha,
                 dict(candidate, candidate="A"), manifest, digest, selection)
