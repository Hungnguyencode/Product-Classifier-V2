"""Final benchmark session: frozen media snapshot (CPU) + GPU precision/kernel/hardware arms + CPU media arms.

Never deployed. Reuses the production image and the existing weights Volume (HF offline: no model download).
Customer media stays inside this Modal workspace (snapshot Volume, deleted after the session); only counts,
timings, labels and structural diagnostics come back. Raw model text never leaves the container.

    python -m verification.perf.final_bench snapshot SETS.json OUT.json --budget-usd 0.05 --timeout-minutes 30
    python -m verification.perf.final_bench gpu PLAN.json OUT.json --gpu T4 --image base --budget-usd .. --timeout-minutes ..
    python -m verification.perf.final_bench media PLAN.json OUT.json --budget-usd .. --timeout-minutes ..
"""

import argparse
import hashlib
import importlib
import io
import json
import os
import pickle
import re
import subprocess
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import modal

from product_classifier import modal_app_entry as entry

TIMEOUT_MIN = int(os.environ.get("PC_BENCH_TIMEOUT_MIN", "20"))
CACHE = Path("/c05-models")
SNAP = Path("/snap")
_HERE = Path(__file__).resolve().parent
RATES = {"T4": 0.54, "L4": 0.74, "cpu_core": 0.0473, "gib": 0.008}  # modal billing rates, 2026-12-04
FLA_REQUIREMENTS = (
    "flash-linear-attention==0.6.1 --hash=sha256:9857672d954e3ac6e496b23c310a23bb9485eafecdcd66300962085a2dcc6633\n"
    "fla-core==0.6.1 --hash=sha256:e8834fdee5f7886e9bc71923916d0e6c3bb2a3ff8ce4538dcc16d1f4190f2dd7\n"
    "einops==0.8.1 --hash=sha256:919387eb55330f5757c6bea9165c5ff5cfe63a642682ea788a6d472576d81737\n"
)

base = (entry.image.env({"HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1", "USE_HUB_KERNELS": "NO"})
        .add_local_file(_HERE / "final_bench.py", "/root/verification/perf/final_bench.py")
        .add_local_file(_HERE / "final_media.py", "/root/verification/perf/final_media.py")
        .add_local_file(_HERE / "media_bench.py", "/root/verification/perf/media_bench.py"))
fla_image = (entry.image.env({"HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1", "USE_HUB_KERNELS": "NO"})
             .run_commands(
                 "printf '" + FLA_REQUIREMENTS.replace("\n", "\\n") + "' > /tmp/fla.txt",
                 "python -m pip install --no-deps --require-hashes -r /tmp/fla.txt",
                 "python -c \"import importlib.metadata as m; print(m.version('fla-core'), m.version('triton'))\"")
             .add_local_file(_HERE / "final_bench.py", "/root/verification/perf/final_bench.py"))
app = modal.App(f"{entry.NAME}-bench-final")
snap_volume = modal.Volume.from_name(f"{entry.NAME}-bench-snap", create_if_missing=True,
                                     environment_name=entry.ENVIRONMENT)


# --------------------------------------------------------------------------------------------- snapshot (CPU)
def _png(image):
    buffer = io.BytesIO()
    image.save(buffer, "PNG", compress_level=1)
    return buffer.getvalue()


@app.function(image=base, cpu=4.0, memory=8192, timeout=45 * 60, retries=0, max_containers=1,
              volumes={SNAP.as_posix(): snap_volume})
def snapshot(payload: bytes) -> str:
    from product_classifier.production_recovery import RecoveryMedia

    data = json.loads(payload)
    hosts, summary = set(data["hosts"]), {}
    for name, rows in data["sets"].items():
        folder = SNAP / name
        folder.mkdir(parents=True, exist_ok=True)
        media, began, stats = RecoveryMedia(hosts), time.perf_counter(), {"rows": len(rows), "decoded": 0,
                                                                            "failed": 0, "bytes": 0, "cached": 0}
        lock = threading.Lock()

        def one(index):
            target = folder / f"{index}.pkl"
            if target.exists():
                with lock:
                    stats["cached"] += 1
                return
            for attempt in range(3):  # Recovery-lite: two extra attempts for transient-only failures.
                loaded = media.load_row(index, rows[index])
                if loaded["artworks"] or index not in media.eligible:
                    break
                time.sleep(3)
            record = {"errors": loaded["errors"], "artworks": [
                {"png": _png(art["image"]), "source": art["source"], "page": art.get("page"),
                 "pdf_pages": art.get("pdf_pages"), "url": hashlib.sha256(art["url"].encode()).hexdigest()[:16]}
                for art in loaded["artworks"]]}
            blob = pickle.dumps(record, protocol=5)
            target.write_bytes(blob)
            with lock:
                stats["decoded" if record["artworks"] else "failed"] += 1
                stats["bytes"] += len(blob)

        with ThreadPoolExecutor(8) as pool:
            list(pool.map(one, range(len(rows))))
        snap_volume.commit()
        summary[name] = dict(stats, seconds=round(time.perf_counter() - began, 1))
    return json.dumps(summary)


def _snapshot_loader(refs):
    from PIL import Image

    def load_row(index, _row):
        name, position = refs[index]
        record = pickle.loads((SNAP / name / f"{position}.pkl").read_bytes())
        artworks = []
        for art in record["artworks"]:
            image = Image.open(io.BytesIO(art["png"]))
            image.load()
            artworks.append({"image": image.convert("RGB"), "url": art["url"], "source": art["source"],
                             "page": art["page"], "pdf_pages": art["pdf_pages"]})
        return {"row_index": index, "artworks": artworks, "errors": record["errors"],
                "design_url_count": max(1, len(record["artworks"]))}
    return load_row


# --------------------------------------------------------------------------------------------- GPU arms
def _sampler(stop, samples, start):
    while not stop.is_set():
        try:
            out = subprocess.run(["nvidia-smi", "--query-gpu=utilization.gpu,memory.used", "--format=csv,noheader,nounits"],
                                 capture_output=True, text=True, timeout=5, check=True).stdout.split(",")
            samples.append((int(out[0]), int(out[1])))
        except Exception:
            return
        stop.wait(1)


def _cgroup():
    found = {}
    for key, paths in {"memory_max": ("/sys/fs/cgroup/memory.max", "/sys/fs/cgroup/memory/memory.limit_in_bytes"),
                       "memory_peak": ("/sys/fs/cgroup/memory.peak", "/sys/fs/cgroup/memory/memory.max_usage_in_bytes"),
                       "cpu_max": ("/sys/fs/cgroup/cpu.max",)}.items():
        for path in paths:
            try:
                found[key] = Path(path).read_text().strip()
                break
            except OSError:
                continue
    return found


_DIAG = threading.local()


def _categorize(raw):
    """Structural reason an output failed parse_assessment. Returns no model text."""
    if not isinstance(raw, str):
        return "not_text"
    text = re.sub(r"<think>.*?</think>", "", raw, flags=re.S).strip()
    if "<think>" in raw:
        return "think_block" if "</think>" not in raw else "after_think"
    fence = re.fullmatch(r"\x60{3}(?:json)?\s*(.*?)\s*\x60{3}", text, flags=re.I | re.S)
    if fence:
        text = fence[1]
    if not text:
        return "empty"
    try:
        data = json.loads(text)
    except ValueError:
        start = text.find("{")
        if start < 0:
            return "no_json_object"
        try:
            json.JSONDecoder().raw_decode(text[start:])
            return "json_with_extra_text"
        except ValueError:
            return "truncated_or_malformed_json" if text.count("{") > text.count("}") else "malformed_json"
    if not isinstance(data, dict):
        return "json_not_object"
    missing = [k for k in ("classification", "confidence", "needs_review", "evidence") if k not in data]
    if missing:
        return "missing:" + ",".join(missing)
    label = data["classification"]
    if label not in ("PER", "FIX"):
        if isinstance(label, str) and label.strip().upper() in ("PER", "FIX"):
            return "bad_label:case_or_space"
        known = {"UNKNOWN", "UNCERTAIN", "NONE", "BOTH", "PER|FIX", "PER/FIX", "PERSONALIZED", "FIXED", "N/A", "NULL"}
        return "bad_label:" + (label.strip().upper() if isinstance(label, str) and label.strip().upper() in known
                               else "other")
    if type(data["confidence"]) not in (int, float):
        return "bad_confidence_type"
    if not 0 <= data["confidence"] <= 1:
        return "confidence_out_of_range"
    if type(data["needs_review"]) is not bool:
        return "bad_needs_review_type"
    evidence = data["evidence"]
    if not isinstance(evidence, list):
        return "evidence_not_list"
    from product_classifier.policy_v2 import EVIDENCE_CODES

    bad = [code for code in evidence if code not in EVIDENCE_CODES]
    if bad:  # The unknown codes themselves are never returned (a free-form code could carry a name).
        near = all(isinstance(code, str) and code.strip().lower() in EVIDENCE_CODES for code in bad)
        return "bad_evidence:" + ("case_or_space" if near else f"unknown_x{len(bad)}")
    return "other"


def _install_diagnostics(sink):
    from product_classifier import classifier_v2

    original_parse = classifier_v2.parse_assessment
    original_infer = classifier_v2.ClassifierV2._infer

    from product_classifier.quality_v21 import parse_candidate

    def parse(raw):
        parsed = original_parse(raw)
        if parsed is None:
            # What the existing opt-in V2.1 parser would have accepted (label + fixed codes only; no text kept).
            candidate, codes = parse_candidate(raw)
            sink.append({"row_index": getattr(_DIAG, "row", None), "reason": _categorize(raw),
                         "chars": len(raw) if isinstance(raw, str) else 0,
                         "label_hint": (lambda m: m[1] if m else None)(
                             re.search(r'"classification"\s*:\s*"(PER|FIX)"', raw or "")),
                         "v21_label": candidate.classification if candidate else None,
                         "v21_review": candidate.needs_review if candidate else None, "v21_codes": list(codes)})
        return parsed

    def infer(self, qwen, image, model_context, fields):
        _DIAG.row = fields.get("row_index")
        return original_infer(self, qwen, image, model_context, fields)

    classifier_v2.parse_assessment = parse
    classifier_v2.ClassifierV2._infer = infer


def _gpu_body(payload, plan):
    import gc

    import torch
    from PIL import Image

    from product_classifier.engine_v2 import ClassificationEngine, EngineConfig
    from product_classifier.fast_v2 import FastClassificationEngine, FastConfig
    from product_classifier.fast_v2.batching import TOKEN_STATS, reset_token_stats
    from product_classifier.fast_v2.precision import linear_attention_backend, load_qwen
    from product_classifier.fast_v2.router import RouterConfig
    from product_classifier.fast_v2.setup import fast_load
    from product_classifier.runtime_v2 import Runtime, RuntimeConfig

    began = time.perf_counter()
    data = json.loads(payload)
    rows, refs = data["rows"], data["refs"]
    sha = hashlib.sha256(payload).hexdigest()
    work = Path(tempfile.mkdtemp(prefix="pc-final-"))
    timings = {}
    config = RuntimeConfig(str(work / "models"), (0,), allow_single_fallback=False)
    _, runtime = fast_load(work, {"qwen_devices": [0], "input_sha256": sha, "resume_runtime": None}, config,
                           helper_cache=CACHE / "helpers", timings=timings)  # Every weight hash is verified here.
    timings["setup_total"] = time.perf_counter() - began
    report = {"gpu": torch.cuda.get_device_name(0), "capability": torch.cuda.get_device_capability(0),
              "setup": {k: round(v, 2) for k, v in timings.items()}, "backend": linear_attention_backend(),
              "arms": {}}
    diag = []
    _install_diagnostics(diag)
    load_row = _snapshot_loader(refs)
    helpers, current = runtime.helpers, {"precision": "nf4", "worker": runtime.workers[0]}
    del runtime  # Only `current` may hold Qwen, so a precision switch really frees the previous weights.
    partial = SNAP / "reports" / f"{plan.get('id', 'plan')}.json"
    partial.parent.mkdir(parents=True, exist_ok=True)
    white = {"artworks": [{"image": Image.new("RGB", (64, 64), "white"), "source": "design", "url": "w", "page": 1,
                           "pdf_pages": 1}], "errors": []}

    def run(name, fast, subset, loader, kind="fast"):
        folder = work / name
        folder.mkdir()
        factory = lambda _c: Runtime((current["worker"],), helpers, (0,))
        if kind == "v2":  # Original V2: the frozen per-sample engine with the unmodified adapter.
            engine = ClassificationEngine(folder, load_row=loader, config=EngineConfig(media_revision=sha),
                                          runtime_factory=factory)
        else:
            engine = FastClassificationEngine(folder, load_row=loader, config=EngineConfig(media_revision=sha),
                                              runtime_factory=factory, fast=fast)
        stop, samples = threading.Event(), []
        monitor = threading.Thread(target=_sampler, args=(stop, samples, 0), daemon=True)
        monitor.start()
        tick = time.perf_counter()
        job = engine.start(subset)
        while (state := engine.status(job))["state"] in ("STARTING", "RUNNING"):
            time.sleep(0.05)
        wall = time.perf_counter() - tick
        stop.set()
        monitor.join()
        perf = json.loads((folder / job / "perf.json").read_text()) if (folder / job / "perf.json").exists() else {}
        shadow_file = folder / job / "router_shadow.jsonl"
        shadow = [json.loads(line) for line in shadow_file.read_text().splitlines()] if shadow_file.exists() else []
        return state, wall, perf, engine.results(job), shadow, samples

    for arm in plan["arms"]:
        name, precision = arm["name"], arm.get("precision", "nf4")
        try:
            if precision != current["precision"]:
                current["worker"] = None
                gc.collect()
                torch.cuda.empty_cache()
                report.setdefault("vram_before_load", {})[precision] = torch.cuda.memory_allocated(0)
                tick = time.perf_counter()
                current.update(precision=precision, worker=load_qwen(torch, 0, precision))
                report.setdefault("model_load_seconds", {})[precision] = round(time.perf_counter() - tick, 2)
                tick = time.perf_counter()
                run(f"warm-{name}", FastConfig(batch_size=1, precision=precision), [rows[0]],
                    lambda i, r: white)  # Warm-up, kept out of the arm timing (includes Triton JIT compilation).
                report.setdefault("warmup_seconds", {})[name] = round(time.perf_counter() - tick, 2)
            elif not report["arms"]:
                tick = time.perf_counter()
                run("warm", FastConfig(batch_size=1), [rows[0]], lambda i, r: white)
                report.setdefault("warmup_seconds", {})[name] = round(time.perf_counter() - tick, 2)
            reset_token_stats()
            diag.clear()
            torch.cuda.reset_peak_memory_stats(0)
            fast = FastConfig(batch_size=arm.get("batch", 12), router=RouterConfig(mode="shadow"),
                              first_pass_tokens=arm.get("first_pass", 0), classify_threads=arm.get("threads", 0),
                              precision=precision)
            offset, limit = arm.get("offset", 0), arm.get("rows")
            subset = rows[offset:] if limit is None else rows[offset:offset + limit]
            shifted = (lambda i, r: load_row(i + offset, r)) if offset else load_row
            state, wall, perf, results, shadow, samples = run(name, fast, subset, shifted, arm.get("kind", "fast"))
            for item in results + shadow:  # Report payload positions, whatever the chunk.
                item["row_index"] += offset
            report["arms"][name] = {
                "spec": arm, "state": state["state"], "processed": state["processed"], "wall_seconds": round(wall, 2),
                "rows_per_hour": round(len(subset) / wall * 3600, 1),
                "qwen_gpu_busy_seconds": perf.get("qwen_gpu_busy_seconds"),
                "qwen_gpu_idle_seconds": perf.get("qwen_gpu_idle_seconds"), "batching": perf.get("batching"),
                "tokens": dict(TOKEN_STATS), "vram_peak_allocated": torch.cuda.max_memory_allocated(0),
                "gpu_util_mean": round(sum(s[0] for s in samples) / len(samples), 1) if samples else None,
                "gpu_mem_peak_mib": max((s[1] for s in samples), default=None),
                "results": [{k: r[k] for k in ("row_index", "status", "classification", "confidence", "needs_review",
                                               "errors", "source_used")} for r in results],
                "invalid": [dict(d, row_index=None if d["row_index"] is None else d["row_index"] + offset) for d in diag],
                "shadow": shadow, "cgroup": _cgroup()}
        except Exception as exc:  # One failing candidate must not lose the others' measurements.
            report["arms"][name] = {"spec": arm, "error": f"{type(exc).__name__}: {str(exc)[:300]}"}
        partial.write_text(json.dumps(report, default=str))  # Partial results survive a timeout or cancel.
        snap_volume.commit()
    report["container_seconds"] = round(time.perf_counter() - began, 1)
    report["cgroup_final"] = _cgroup()
    return json.dumps(report, default=str)


_GPU_KW = dict(gpu="T4", cpu=2.0, memory=8192, timeout=TIMEOUT_MIN * 60, startup_timeout=600, retries=0,
               max_containers=1, min_containers=0, scaledown_window=2, single_use_containers=True,
               volumes={CACHE.as_posix(): entry.cache, SNAP.as_posix(): snap_volume})


@app.function(image=base, **_GPU_KW)
def gpu_base(payload: bytes, plan: dict) -> str:
    return _gpu_body(payload, plan)


@app.function(image=fla_image, **_GPU_KW)
def gpu_fla(payload: bytes, plan: dict) -> str:
    return _gpu_body(payload, plan)


# --------------------------------------------------------------------------------------------- media arms (CPU)
@app.function(image=base, cpu=2.0, memory=4096, timeout=TIMEOUT_MIN * 60, retries=0, max_containers=1,
              single_use_containers=True, volumes={SNAP.as_posix(): snap_volume})
def media_cpu(payload: bytes, plan: dict) -> str:
    """Media-only arms (fake Qwen, fake helpers): isolates scheduling from GPU. Same RecoveryMedia policies."""
    from verification.perf.final_media import run_media_plan

    partial = SNAP / "reports" / f"{plan.get('id', 'media')}.json"
    partial.parent.mkdir(parents=True, exist_ok=True)

    def save(report):  # After every arm: a lost client or a timeout keeps the finished arms.
        partial.write_text(json.dumps(report, default=str))
        snap_volume.commit()

    return json.dumps(run_media_plan(json.loads(payload), plan, on_arm=save), default=str)


# --------------------------------------------------------------------------------------------- driver
def _spawn(kind, payload, plan, gpu, image, cpu=2.0):
    mod = importlib.import_module("verification.perf.final_bench")
    if kind == "snapshot":
        return mod.snapshot.spawn(payload)
    if kind == "media":
        return mod.media_cpu.spawn(payload, plan)
    function = mod.gpu_fla if image == "fla" else mod.gpu_base
    return function.with_options(gpu=gpu, cpu=cpu).spawn(payload, plan)


def main(argv=None):
    cli = argparse.ArgumentParser()
    cli.add_argument("kind", choices=("snapshot", "gpu", "media"))
    cli.add_argument("payload", type=Path)
    cli.add_argument("out", type=Path)
    cli.add_argument("--plan", type=Path)
    cli.add_argument("--gpu", default="T4", choices=("T4", "L4"))
    cli.add_argument("--image", default="base", choices=("base", "fla"))
    cli.add_argument("--cpu", type=float, default=2.0)
    cli.add_argument("--budget-usd", type=float, required=True)
    cli.add_argument("--timeout-minutes", type=int, required=True)
    args = cli.parse_args(argv)
    if args.kind == "gpu":
        hourly = RATES[args.gpu] + args.cpu * RATES["cpu_core"] + 8 * RATES["gib"]
    else:
        hourly = 4 * RATES["cpu_core"] + 8 * RATES["gib"]
    worst = args.timeout_minutes / 60 * hourly
    if worst > args.budget_usd:
        raise SystemExit(f"Worst case ${worst:.3f} exceeds the ${args.budget_usd:.3f} budget")
    os.environ["PC_BENCH_TIMEOUT_MIN"] = str(args.timeout_minutes)
    payload = args.payload.read_bytes()
    plan = json.loads(args.plan.read_text()) if args.plan else None
    mod = importlib.import_module("verification.perf.final_bench")
    began, result, error = time.monotonic(), None, None
    with mod.app.run(detach=True):  # A lost local connection must not kill (or orphan the results of) the run.
        call = _spawn(args.kind, payload, plan, args.gpu, args.image, args.cpu)
        deadline = began + args.timeout_minutes * 60 + 60
        try:
            while result is None and time.monotonic() < deadline:
                try:
                    result = json.loads(call.get(timeout=15))
                except TimeoutError:
                    continue
        except BaseException as exc:
            error = f"{type(exc).__name__}: {str(exc)[:300]}"
        finally:
            if result is None:
                call.cancel(terminate_containers=True)
    spent = (time.monotonic() - began) / 3600 * hourly
    report = {"result": result, "error": error, "estimated_upper_bound_usd": round(spent, 4),
              "gpu": args.gpu if args.kind == "gpu" else None, "image": args.image, "cpu": args.cpu}
    args.out.write_text(json.dumps(report, default=str), encoding="utf-8")
    print(json.dumps({"ok": result is not None, "error": error, "estimated_upper_bound_usd": round(spent, 4)}))
    return 0 if result is not None else 1


if __name__ == "__main__":
    raise SystemExit(main())
