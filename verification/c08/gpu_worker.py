"""Run one Single-GPU C08 attempt from a pinned, label-free Kaggle bundle."""

import argparse
import json
import os
import sqlite3
import sys
import tempfile
import time
from contextlib import closing
from pathlib import Path

from product_classifier.config import SOURCE_FIELDS, V1Config
from product_classifier.engine_v2 import ACTIVE, ClassificationEngine
from product_classifier.production_artifacts import engine_config, inspect_checkpoint
from product_classifier.production_worker import prepare_runtime
from product_classifier.quality_v21 import CANDIDATES, CandidateMediaLoader
from product_classifier.remote_artifacts import checkpoint_rows, json_bytes, sha256
from product_classifier.runtime_v2 import MODEL_REVISIONS, load_runtime

from verification.c08.local_run import environment, run_legacy
from verification.c08.media_snapshot import SnapshotMedia, relative_path
from verification.c08.predictions import POLICIES, prediction_rows


def read_json(path):
    return json.loads(path.read_bytes())


def load_bundle(root, expected):
    raw = (root / "bundle.json").read_bytes()
    if sha256(raw) != expected:
        raise ValueError("GPU bundle SHA-256 differs from the locally packed bundle")
    bundle = json.loads(raw)
    if (bundle.get("version") != 1 or bundle.get("provider") != "kaggle" or not bundle.get("approval_sha256")
            or bundle["model_revisions"] != MODEL_REVISIONS
            or not {"input.json", "media.json", "run.py"} <= bundle["files"].keys()):
        raise ValueError("Invalid approved bundle or model revisions")
    for name, digest in bundle["files"].items():
        path = root / relative_path(name)
        if not path.resolve().is_relative_to(root.resolve()) or sha256(path.read_bytes()) != digest:
            raise ValueError(f"Changed bundle member: {name}")
    cohort = read_json(root / "input.json")
    entries = cohort["entries"]
    if (cohort.keys() != {"entries"} or len(entries) != bundle["row_count"]
            or len({item["original_row_index"] for item in entries}) != len(entries)
            or len({item["sample_id"] for item in entries}) != len(entries)
            or any(item.keys() != {"source", "job_row_index", "original_row_index", "sample_id"}
                   or type(item["job_row_index"]) is not int or item["job_row_index"] != index
                   or item["source"].keys() != set(SOURCE_FIELDS)
                   or any(not isinstance(value, str) for value in item["source"].values())
                   for index, item in enumerate(entries))):
        raise ValueError("Input row mapping or label-free schema does not reconcile")
    media = SnapshotMedia(cohort, bundle["cohort_sha256"], read_json(root / "media.json"), root)
    return bundle, cohort, media


def read_parent(directory, digest, identity, cohort, checkpoint_name):
    raw = (directory / "attempt.json").read_bytes()
    if sha256(raw) != digest:
        raise ValueError("Resume attempt SHA-256 mismatch")
    parent = json.loads(raw)
    checkpoint = (directory / checkpoint_name).read_bytes()
    if (parent["identity"] != identity or parent["status"] != "PARTIAL"
            or sha256(checkpoint) != parent["checkpoint_sha256"]):
        raise ValueError("Resume requires a matching partial checkpoint")
    rows = prediction_rows(parent["rows"], cohort, complete=False)
    if (not 0 < len(rows) < len(cohort["entries"]) or parent["processed"] != len(rows)
            or parent["pending"] != len(cohort["entries"]) - len(rows)):
        raise ValueError("Previous attempt did not conserve committed records")
    return parent, checkpoint


def v1_step(work, rows, identity, media, runtime, max_rows, parent, seed):
    count = parent["processed"] if parent else 0
    target = min(count + max_rows, len(rows))
    if seed is not None:
        checked = checkpoint_rows(seed, rows, identity["input_sha256"], V1Config().run_signature)
        if [row["row_index"] for row in checked] != list(range(count)):
            raise ValueError("V1 checkpoint does not match its committed prefix")
    records, stages = run_legacy(work, rows, identity["input_sha256"], media, runtime,
                                 target=target, seed=seed, seed_count=count)
    data = (work / "results.jsonl").read_bytes()
    checked = checkpoint_rows(data, rows, identity["input_sha256"], V1Config().run_signature)
    if len(records) != target or [row["row_index"] for row in checked] != list(range(target)):
        raise ValueError("V1 attempt did not conserve all prefix rows")
    return records, stages, data, None


def _fmt_duration(seconds):
    total = max(0, int(round(seconds)))
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if hours:
        return f"{hours}h{minutes:02d}m{secs:02d}s"
    if minutes:
        return f"{minutes}m{secs:02d}s"
    return f"{secs}s"


def _format_progress(state, processed, target, total, counts, elapsed_s, committed_before, *, bar_width=20):
    pct = (100.0 * processed / total) if total else 100.0
    filled = min(bar_width, max(0, int(round(bar_width * processed / total)))) if total else bar_width
    bar = "#" * filled + "-" * (bar_width - filled)
    new_done = max(0, processed - committed_before)
    remaining = max(0, target - processed)
    if new_done > 0 and elapsed_s > 0:
        rate = new_done * 3600.0 / elapsed_s
        rate_str = f"{rate:.1f} rows/h"
        eta_str = _fmt_duration(remaining * 3600.0 / rate) if remaining > 0 else "0s"
    else:
        rate_str = "--"
        eta_str = "0s" if remaining == 0 and state in ("COMPLETED", "INTERRUPTED") else "--"
    scope = f"{processed}/{total}" if target == total else f"{processed}/{total} (target {target})"
    return (
        f"[C09 {state}] [{bar}] {pct:5.1f}% {scope} | "
        f"PER={counts.get('PER', 0)} FIX={counts.get('FIX', 0)} FAILED={counts.get('failed', 0)} | "
        f"speed={rate_str} | elapsed={_fmt_duration(elapsed_s)} | ETA={eta_str}"
    )


def _emit_progress(line):
    print(line, file=sys.stderr, flush=True)


def v2_step(work, rows, identity, media, runtime, max_rows, parent, seed):
    # The shared C05 validator derives media_revision from this spec key.
    spec = {"qwen_devices": [0], "input_sha256": identity["media_sha256"]}
    candidate = identity.get("candidate")
    config = engine_config(spec, work / "models", candidate=candidate)
    root = work / "engine"
    engine = ClassificationEngine(root, load_row=media, config=config, runtime_factory=lambda _: runtime)
    committed_before = parent["processed"] if parent else 0
    target = min(committed_before + max_rows, len(rows))
    records = []
    if parent:
        previous = work / "previous.sqlite3"
        previous.write_bytes(seed)
        job, records = inspect_checkpoint(previous, spec, rows, "PARTIAL", candidate=candidate)
        if job != parent["engine_job_id"] or len(records) != parent["processed"]:
            raise ValueError("V2 checkpoint does not match the prior attempt")
        folder = root / job
        folder.mkdir(parents=True)
        previous.replace(folder / "job.sqlite3")
        engine.resume(job, max_rows=max_rows)
    else:
        job = engine.start(rows, max_rows=max_rows)
    step_start = time.perf_counter()
    heartbeat = max(0.5, float(os.environ.get("C08_PROGRESS_HEARTBEAT_SECONDS", "15")))
    last_processed, last_state, last_emit = -1, None, 0.0
    while True:
        status = engine.status(job)
        state = status["state"]
        processed = status["processed"]
        now = time.perf_counter()
        if processed != last_processed or state != last_state or (now - last_emit) >= heartbeat:
            _emit_progress(_format_progress(
                state, processed, target, len(rows), status["counts"],
                now - step_start, committed_before,
            ))
            last_processed, last_state, last_emit = processed, state, now
        if state not in ACTIVE:
            break
        time.sleep(0.2)
    if status["state"] not in ("INTERRUPTED", "COMPLETED"):
        raise RuntimeError(f"C08 V2 engine failed: {status['last_error']}")
    path = root / job / "job.sqlite3"
    snapshot = work / "committed.sqlite3"
    with closing(sqlite3.connect(path)) as live, closing(sqlite3.connect(snapshot)) as saved:
        live.backup(saved)
    outcome = "COMPLETED" if status["state"] == "COMPLETED" else "PARTIAL"
    checked_id, checked = inspect_checkpoint(snapshot, spec, rows, outcome, candidate=candidate)
    if checked_id != job or [row["row_index"] for row in checked] != list(range(target)):
        raise ValueError("V2 attempt did not conserve its committed records")
    by_index = {row["row_index"]: row for row in checked}
    if any(by_index.get(row["row_index"]) != row for row in records):
        raise ValueError("Resume changed a committed V2 checkpoint entry")
    return checked, status["timings"], snapshot.read_bytes(), job


def mapped(records, cohort, media_cohorts):
    results = []
    for record in records:
        index = record["row_index"]
        entry = cohort["entries"][index]
        results.append(dict(job_row_index=index, sample_id=entry["sample_id"],
                            original_row_index=entry["original_row_index"], media_cohort=media_cohorts[index],
                            **{key: record[key] for key in ("status", "classification", "errors", "source_used")}))
    return prediction_rows(results, cohort, complete=False)


def attempt(root, digest, engine, output, max_rows, *, resume=None, resume_sha256=None, ticket=None):
    wall = time.perf_counter()
    if type(max_rows) is not int or max_rows < 1 or bool(resume) != bool(resume_sha256) or output.exists():
        raise ValueError("Choose a fresh output, a positive row budget and (for resume) the prior attempt SHA-256")
    if engine not in ("v1", "v2"):
        raise ValueError("Choose v1 or v2")
    bundle, cohort, media = load_bundle(root, digest)
    sources = [row["source"] for row in cohort["entries"]]
    identity = {key: bundle[key] for key in ("commit", "cohort_sha256", "media_sha256", "model_revisions")}
    identity.update(engine=engine, bundle_sha256=digest, input_sha256=bundle["files"]["input.json"],
                    source_sha256=digest, policy=POLICIES[engine], chunk_rows=max_rows)
    if "selection_sha256" in bundle:
        identity["selection_sha256"] = bundle["selection_sha256"]
    candidate = ticket.get("candidate") if ticket else None
    if "holdout_lock_sha256" in bundle:
        if engine != "v2" or candidate not in (None, "B") or max_rows != bundle["row_count"] or resume:
            raise ValueError("Holdout requires one full-cohort V2 or B attempt")
        identity["holdout_lock_sha256"] = bundle["holdout_lock_sha256"]
    if candidate == "B2" or "candidate" in bundle:
        policy = CANDIDATES["B2"].identity
        if (candidate != "B2" or bundle.get("candidate") != "B2" or bundle.get("candidate_policy") != policy
                or ticket.get("candidate_policy") != policy or bundle["row_count"] != 600
                or "selection_sha256" in bundle or max_rows != 600):
            raise ValueError("B2 ticket and bound full-cohort bundle must match")
    if candidate is not None:
        if engine != "v2" or candidate not in CANDIDATES:
            raise ValueError("A V2.1 candidate requires a V2 ticket")
        identity.update(candidate=candidate, policy=CANDIDATES[candidate].identity)
        media.media = CandidateMediaLoader(V1Config())
        media.media.fetch_bytes = media.fetch
    name = "checkpoint.jsonl" if engine == "v1" else "checkpoint.sqlite3"
    parent, seed = read_parent(resume, resume_sha256, identity, cohort, name) if resume else (None, None)
    committed = parent["processed"] if parent else 0
    parent_sha = parent["checkpoint_sha256"] if parent else None
    chunk_boundaries = list(parent["chunk_boundaries"]) if parent else []
    if chunk_boundaries != list(range(max_rows, committed + 1, max_rows)):
        raise ValueError("Resume requires the recorded fixed chunk boundaries")
    if ticket is not None:
        expected = {"bundle_sha256": digest, "engine": engine, "attempt": len(chunk_boundaries) + 1,
                    "max_rows": max_rows, "processed_before": committed,
                    "parent_attempt_sha256": resume_sha256, "parent_checkpoint_sha256": parent_sha}
        if any(ticket.get(key) != value for key, value in expected.items()) or output.name != ticket.get("output"):
            raise ValueError("Attempt ticket differs from its bundle, output or latest parent checkpoint")
    with tempfile.TemporaryDirectory(prefix="c08-gpu-", dir=output.parent) as temporary:
        work = Path(temporary)
        setup = time.perf_counter()
        label = f"{engine}-{candidate}" if candidate else engine
        _emit_progress(f"[C09 SETUP] arm={label} committed={committed}/{len(sources)} target={min(committed + max_rows, len(sources))} | preparing runtime...")
        pinned = prepare_runtime(work, {"qwen_devices": [0], "input_sha256": identity["media_sha256"],
                                       "resume_runtime": parent["runtime"] if parent else None})
        os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1")
        import torch

        env = environment(torch, portable=True)
        if parent and env != parent["environment"]:
            raise RuntimeError("Resume requires the same pinned runtime and GPU type")
        runtime = load_runtime(engine_config({"qwen_devices": [0], "input_sha256": identity["media_sha256"]},
                                             work / "models").runtime, legacy=(engine == "v1"))
        if runtime.devices != (0,) or runtime.fallback or len(runtime.helpers) != 3 or any(
            helper is None for helper in runtime.helpers
        ):
            raise RuntimeError("Expected all helpers and one Qwen on CUDA 0")
        torch.cuda.synchronize(0)
        setup = time.perf_counter() - setup
        start = time.perf_counter()
        step = v1_step if engine == "v1" else v2_step
        records, stages, checkpoint, job = step(work, sources, identity, media.load_row, runtime,
                                                max_rows, parent, seed)
        torch.cuda.synchronize(0)
        processing = time.perf_counter() - start
        media.assert_unchanged_during_run()
        media_cohorts = {row["job_row_index"]: row["media_cohort"] for row in parent["rows"]} if parent else {}
        media_cohorts.update(media.row_cohorts)
        rows = mapped(records, cohort, media_cohorts)
        chunk_boundaries.append(len(rows))
        if parent:
            by_index = {row["job_row_index"]: row for row in rows}
            if any(by_index.get(row["job_row_index"]) != row for row in parent["rows"]):
                raise ValueError("Resume changed already committed predictions")
            if engine == "v1" and not checkpoint.startswith(seed):
                # Native V1 restore can serialize spacing differently. Compare committed JSON records.
                old = [json.loads(line) for line in seed.splitlines()]
                new = [json.loads(line) for line in checkpoint.splitlines()[:len(old)]]
                if old != new:
                    raise ValueError("Resume changed previously committed V1 checkpoint entries")
        previous = parent["timing"] if parent else {}
        added = len(rows) - committed
        wall_seconds = time.perf_counter() - wall
        setup_by_attempt = [*previous.get("setup_by_attempt", []), setup]
        timing = {"setup_seconds": setup + previous.get("setup_seconds", 0),
                  "processing_seconds": processing + previous.get("processing_seconds", 0),
                  "inference_seconds": stages.get("inference_seconds", stages.get("features_and_inference_seconds")),
                  "wall_seconds": wall_seconds + previous.get("wall_seconds", 0), "stages": stages,
                  "setup_by_attempt": setup_by_attempt,
                  "cache_on_resume": "v1_image_cache_restored" if engine == "v1" else "v2_memory_caches_cold"}
        timing["rows_per_hour"] = len(rows) * 3600 / timing["processing_seconds"]
        summary = {"identity": identity, "environment": env, "runtime": pinned,
                   "status": "COMPLETED" if len(rows) == len(sources) else "PARTIAL",
                   "processed": len(rows), "new_rows": added, "pending": len(sources) - len(rows),
                   "engine_job_id": job, "rows": rows, "timing": timing, "checkpoint_sha256": sha256(checkpoint),
                   "chunk_boundaries": chunk_boundaries, "ticket": ticket,
                   "parent_attempt_sha256": resume_sha256, "parent_checkpoint_sha256": parent_sha}
        published = work / "published"
        published.mkdir()
        (published / name).write_bytes(checkpoint)
        raw = json_bytes(summary)
        (published / "attempt.json").write_bytes(raw)
        prediction_sha256 = None
        if summary["status"] == "COMPLETED":
            prediction_rows(rows, cohort)
            prediction_bytes = json_bytes(dict(
                identity, environment=env, timing=timing, media_coverage=media.coverage, rows=rows,
                chunk_boundaries=chunk_boundaries,
            ))
            prediction_sha256 = sha256(prediction_bytes)
            (published / "predictions.json").write_bytes(prediction_bytes)
        published.rename(output)
    return {"status": summary["status"], "processed": len(rows), "new_rows": added,
            "pending": summary["pending"], "attempt_sha256": sha256(raw),
            "predictions_sha256": prediction_sha256}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--bundle-sha256", required=True)
    parser.add_argument("--ticket", required=True, help="JSON printed by the local attempt ledger")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--resume-dir", type=Path)
    args = parser.parse_args()
    ticket = json.loads(args.ticket)
    if not isinstance(ticket, dict) or not ticket.get("reservation"):
        parser.error("Use the outstanding ticket from the local attempt ledger")
    print(json.dumps(attempt(args.bundle, args.bundle_sha256, ticket["engine"], args.out, ticket["max_rows"],
                             resume=args.resume_dir, resume_sha256=ticket["parent_attempt_sha256"], ticket=ticket)))


if __name__ == "__main__":
    main()
