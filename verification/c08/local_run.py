"""Run the frozen V1 or current V2 engine against an approved local media snapshot."""

import os
import platform
import subprocess
import tempfile
import time
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from threading import Lock
from types import SimpleNamespace

from product_classifier import V1Classifier, run_v1
from product_classifier.config import V1Config
from product_classifier.dataset import Dataset
from product_classifier.engine_v2 import ACTIVE, ClassificationEngine, EngineConfig
from product_classifier.policy_v2 import POLICY_VERSION, PROMPT_SHA256
from product_classifier.checkpoint import ResumeSeed
from product_classifier.production_worker import PACKAGES
from product_classifier.remote_artifacts import json_bytes, sha256
from product_classifier.runtime_v2 import MODEL_REVISIONS, RuntimeConfig, load_runtime

from verification.c08.predictions import prediction_rows


def environment(torch, *, portable=False):
    packages = {name: version(name) for name in PACKAGES}
    if packages != PACKAGES:
        raise RuntimeError("Install the reviewed C05 direct package pins before running C08")
    for name in ("torch", "torchvision", "tokenizers", "safetensors", "omegaconf", "hf-xet"):
        try:
            packages[name] = version(name)
        except PackageNotFoundError:
            packages[name] = None
    if not torch.cuda.is_available():
        raise RuntimeError("A local CUDA-enabled PyTorch runtime and GPU are required")
    gpu = torch.cuda.get_device_properties(0)
    return {"platform": platform.system() if portable else platform.platform(),
            "python": platform.python_version(), "packages": packages,
            "torch": torch.__version__, "cuda": torch.version.cuda,
            "gpu": {"device": 0, "name": gpu.name, "bytes": gpu.total_memory,
                    "capability": list(torch.cuda.get_device_capability(0)),
                    **({} if portable else {"uuid": str(getattr(gpu, "uuid", ""))})}}


def source_identity():
    from product_classifier.production import WORKER_MODULES

    project = Path(__file__).resolve().parents[2]
    commit = subprocess.run(["git", "rev-parse", "HEAD"], cwd=project, check=True,
                            capture_output=True, text=True, timeout=10).stdout.strip()
    paths = [project / f"src/product_classifier/{name}.py" for name in (*WORKER_MODULES, "production_worker")]
    paths.extend(Path(__file__).parent.glob("*.py"))
    hashes = {path.relative_to(project).as_posix(): sha256(path.read_text(encoding="utf-8").encode("utf-8"))
              for path in paths}
    return commit, sha256(json_bytes(hashes))


def v1_codes(value, media_errors):
    codes = {"MEDIA_ERROR"} if media_errors else set()
    for detail in value.get("details", []):
        error = detail["error"]
        if error.startswith("Qwen OOM"):
            codes.add("QWEN_RETRY_ERROR")
        elif error.startswith("Qwen error"):
            codes.add("QWEN_ERROR")
        elif error:
            codes.add("QWEN_INVALID_OUTPUT")
        if detail["ocr_text"].startswith("[OCR_ERROR]"):
            codes.add("OCR_ERROR")
        if detail["face_count"] == -1:
            codes.add("FACE_ERROR")
        if detail["clip_top"] == "unavailable" or detail["clip_top"].startswith("error:"):
            codes.add("CLIP_ERROR")
    return codes


class ScoredV1(V1Classifier):
    """Capture diagnostic codes and duration while retaining the native V1 logic."""

    def combine_row(self, row, fetched):
        start = time.perf_counter()
        value = super().combine_row(row, fetched)
        value["benchmark_inference_seconds"] = time.perf_counter() - start
        codes = v1_codes(value, fetched["errors"])
        if value["status"] == "failed":
            codes.add("NO_VALID_INFERENCE" if fetched["artworks"] else "NO_DECODABLE_MEDIA")
        value["benchmark_errors"] = sorted(codes)
        return value


def run_legacy(work, rows, cohort_hash, media, runtime, *, target=None, seed=None, seed_count=0):
    import json

    classifier = ScoredV1(runtime.workers[0], ocr=runtime.helpers[0], face=runtime.helpers[1], clip=runtime.helpers[2])
    dataset = Dataset(Path("frozen_cohort"), cohort_hash, rows, rows[:target])
    resume = (ResumeSeed(seed, sha256(seed), cohort_hash, classifier.config.run_signature, seed_count)
              if seed is not None else None)
    run_v1(dataset, work, classifier, mode="resume" if resume else "main", resume_seed=resume,
           media=SimpleNamespace(load_row=media), completion_order=iter)
    records = []
    seconds = 0.0
    with (work / "results.jsonl").open(encoding="utf-8") as handle:
        for line in handle:
            record = json.loads(line)
            value = record["result"]
            classified = value["status"] == "classified"
            label = {"personalized": "PER", "fixed": "FIX"}[value["classification"]] if classified else None
            seconds += value.get("benchmark_inference_seconds", 0.0)
            records.append({"row_index": record["row_index"], "classification": label,
                            "status": "completed" if classified else "failed",
                            "errors": value.get("benchmark_errors", ["PIPELINE_ERROR"]),
                            "source_used": value.get("source_used", "none")})
    return records, {"features_and_inference_seconds": seconds}


def run_current(work, rows, media_sha256, media, config, runtime):
    engine = ClassificationEngine(work, load_row=media, runtime_factory=lambda _: runtime,
                                  config=EngineConfig(runtime=config, media_revision=media_sha256))
    job = engine.start(rows)
    while (status := engine.status(job))["state"] in ACTIVE:
        time.sleep(0.1)
    if status["state"] != "COMPLETED":
        raise RuntimeError(f"C08 V2 job ended in {status['state']}: {status['last_error']}")
    return [{key: row[key] for key in ("row_index", "classification", "status", "errors", "source_used")}
            for row in engine.results(job)], status["timings"]


def run_arm(engine, cohort, cohort_hash, media, media_hash, models, work_dir):
    os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1")
    import torch

    env = environment(torch)
    commit, source_hash = source_identity()
    config = RuntimeConfig(str(models.resolve()), qwen_devices=(0,), allow_single_fallback=False)
    start = time.perf_counter()
    runtime = load_runtime(config, legacy=(engine == "v1"))
    if runtime.devices != (0,) or runtime.fallback or len(runtime.helpers) != 3 or any(
        helper is None for helper in runtime.helpers
    ):
        raise RuntimeError("C08 requires Qwen and all three pinned helpers on the reviewed device configuration")
    torch.cuda.synchronize(0)
    setup = time.perf_counter() - start
    sources = [row["source"] for row in cohort["entries"]]
    media_seconds = []
    lock = Lock()

    def timed_media(index, row):
        tick = time.perf_counter()
        fetched = media.load_row(index, row)
        with lock:
            media_seconds.append(time.perf_counter() - tick)
        return fetched

    with tempfile.TemporaryDirectory(prefix=f"c08-{engine}-", dir=work_dir) as folder:
        start = time.perf_counter()
        if engine == "v1":
            records, stages = run_legacy(Path(folder), sources, cohort_hash, timed_media, runtime)
        else:
            records, stages = run_current(Path(folder), sources, media_hash, timed_media, config, runtime)
        torch.cuda.synchronize(0)
        elapsed = time.perf_counter() - start
    media.assert_unchanged_during_run()
    result_rows = []
    for record in records:
        index = record.pop("row_index")
        entry = cohort["entries"][index]
        result_rows.append(dict(record, job_row_index=index, sample_id=entry["sample_id"],
                                original_row_index=entry["original_row_index"]))
    return {
        "engine": engine, "cohort_sha256": cohort_hash, "media_sha256": media_hash,
        "commit": commit, "source_sha256": source_hash, "environment": env, "model_revisions": MODEL_REVISIONS,
        "policy": V1Config().run_signature if engine == "v1" else {"version": POLICY_VERSION, "prompt": PROMPT_SHA256},
        "media_coverage": media.coverage, "timing": {
            "setup_seconds": setup, "processing_seconds": elapsed, "wall_seconds": setup + elapsed,
            "inference_seconds": stages.get("inference_seconds", stages.get("features_and_inference_seconds")),
            "rows_per_hour": len(sources) * 3600 / elapsed, "media_worker_seconds": sum(media_seconds),
            "stages": stages,
        },
        "rows": prediction_rows(result_rows, cohort),
    }
