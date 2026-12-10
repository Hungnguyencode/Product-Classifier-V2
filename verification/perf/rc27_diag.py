"""Client of the RC.27 invalid-output diagnosis. Starts paid Modal containers: needs approval.

Reads the frozen snapshot as a stream (never whole), sends the selected media through a temporary Queue, keeps raw
model outputs only under WORK_DIR (outside the repository) and prints aggregates. Both calls are bounded by server
timeouts; their worst case is reserved in ``spend.json`` before each one and must fit the diagnosis and total caps.

    python -m verification.perf.rc27_diag SAMPLE_DIR BENCH_RUN_DIR WORK_DIR [--yes]
"""

import argparse
import base64
import hashlib
import json
import os
import random
import re
import time
from collections import Counter
from pathlib import Path

from verification.perf.rc27_bench import GIB, GPU_L4, CPU_CORE, _write, read_truth

DIAG_BUDGET_USD, TOTAL_BUDGET_USD = 0.15, 0.50
OVERHEAD_USD = 0.008  # Image already built; Queue and egress are negligible. Billing showed $0.0001 egress.
CPU_RATE = 4 * CPU_CORE + 12 * GIB  # USD/hour at the hard limits in modal_diag_app.
GPU_RATE = GPU_L4 + 3 * CPU_CORE + 24 * GIB
CHUNK, PARTITION_BYTES, BLOCK = 512 * 1024, 40 * 1024 * 1024, 1 << 23
SEED = 20261210
_STRING = rb'"(?:[^"\\]|\\.)*"'
_ENTRY = re.compile(rb'(' + _STRING + rb'): \["([A-Za-z0-9+/=]*)", (' + _STRING + rb')\](, |\}\})')


def stream_snapshot(path):
    """Yield the rows list first, then ``(url, base64 bytes, mime)`` per asset, holding one entry at a time."""
    with open(path, "rb") as stream:
        buffer = b""

        def more():
            nonlocal buffer
            block = stream.read(BLOCK)
            if not block:
                raise ValueError("Snapshot is truncated")
            buffer += block

        while b'], "assets": {' not in buffer:
            more()
        marker = buffer.index(b'], "assets": {')
        if buffer[:9] != b'{"rows": ':
            raise ValueError("Unexpected snapshot")
        yield json.loads(buffer[9:marker + 1])
        position = marker + len(b'], "assets": {')
        if buffer[position:position + 2] == b"}}":
            return
        while True:
            found = _ENTRY.match(buffer, position)
            if not found:
                buffer, position = buffer[position:], 0
                if len(buffer) > 40 * BLOCK:
                    raise ValueError("Malformed asset entry")
                more()
                continue
            yield json.loads(found[1]), found[2], json.loads(found[3])
            position = found.end()
            if found[4] == b"}}":
                return


def select(old_rows, new_rows, truth, controls=4):
    """Every row the new policy answered invalidly, then a few it answered correctly. Returns [(position, group)]."""
    failed = [i for i, row in enumerate(new_rows) if "QWEN_INVALID_OUTPUT" in row["errors"]]
    right = lambda rows, i: rows[i]["classification"] == truth.get(i)
    answered = [i for i, row in enumerate(new_rows) if row["status"] == "completed" and right(new_rows, i)
                and "QWEN_INVALID_OUTPUT" not in row["errors"]]
    pools = ([i for i in answered if truth[i] == "PER" and not right(old_rows, i)],  # Policy C's improvement.
             [i for i in answered if truth[i] == "FIX" and right(old_rows, i)])
    rng = random.Random(SEED)
    chosen = [i for pool in pools for i in sorted(rng.sample(pool, min(controls, len(pool))))]
    return [(i, "failed") for i in failed] + [(i, "control") for i in chosen]


def parse_reason(raw):
    """Why ``parse_assessment`` rejects a text (mirrors its steps); ``None`` when it accepts it."""
    from product_classifier.policy_v2 import EVIDENCE_CODES, parse_assessment

    if parse_assessment(raw) is not None:
        return None
    text = re.sub(r"<think>.*?</think>", "", raw, flags=re.S).strip()
    fence = re.fullmatch(r"\x60{3}(?:json)?\s*(.*?)\s*\x60{3}", text, flags=re.I | re.S)
    text = fence[1] if fence else text
    try:
        data = json.loads(text)
    except ValueError:
        if "{" not in text:
            return "no JSON object"
        if not text.startswith("{"):
            return "text before JSON"
        try:
            _, end = json.JSONDecoder().raw_decode(text)
        except ValueError:
            return "unterminated or malformed JSON"
        return "text after JSON" if text[end:].strip() else "malformed JSON"
    if not isinstance(data, dict):
        return "not an object"
    missing = [key for key in ("classification", "confidence", "needs_review", "evidence") if key not in data]
    if missing:
        return "missing " + ",".join(missing)
    if data["classification"] not in ("PER", "FIX"):
        return "bad classification"
    if type(data["confidence"]) not in (int, float) or not 0 <= data["confidence"] <= 1:
        return "bad confidence"
    if type(data["needs_review"]) is not bool:
        return "needs_review not boolean"
    if not isinstance(data["evidence"], list):
        return "evidence not a list"
    return "unknown evidence code" if any(code not in EVIDENCE_CODES for code in data["evidence"]) else "other"


def shape(raw):
    """Coarse description of the text without quoting it."""
    codes = re.findall(r'"(personal_photo|personal_text|personal_collage|personal_subject|commercial_art|'
                       r'generic_design|ambiguous)"', raw)
    words = re.findall(r"\w+", raw)
    grams = Counter(tuple(words[i:i + 3]) for i in range(len(words) - 2))
    return {"think": "<think>" in raw or "</think>" in raw, "starts_with_brace": raw.lstrip().startswith(("{", "```")),
            "evidence_codes_listed": len(codes), "distinct_codes": len(set(codes)),
            "most_repeated_trigram": max(grams.values(), default=0), "chars": len(raw)}


def worst_usd(rate_per_hour, startup_s, timeout_s):
    return (startup_s + timeout_s) / 3600 * rate_per_hour


def reserve(work, name, usd, prior_usd):
    """Charge ``usd`` before a call. Refuses when the diagnosis cap or the overall cap would be passed."""
    path = work / "spend.json"
    ledger = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
    spent = sum(entry["usd"] for entry in ledger)
    if spent + usd > DIAG_BUDGET_USD or prior_usd + spent + usd > TOTAL_BUDGET_USD:
        raise SystemExit(f"STOP: diagnosis ${spent:.3f} + ${usd:.3f} (earlier runs ${prior_usd:.3f}) exceeds a cap")
    ledger.append({"name": name, "usd": usd, "state": "reserved", "started_unix": time.time()})
    _write(path, ledger)


def settle(work, name, usd, state):
    path = work / "spend.json"
    ledger = json.loads(path.read_text(encoding="utf-8"))
    entry = [e for e in ledger if e["name"] == name][-1]
    entry.update(usd=min(entry["usd"], usd), state=state)
    _write(path, ledger)


def call_bounded(function, args, seconds, drain=lambda: None):
    """Spawn, wait at most ``seconds`` and terminate the container if the result is not there."""
    handle = function.spawn(*args)
    print("SPAWNED", handle.object_id, flush=True)
    result, deadline = None, time.monotonic() + seconds
    try:
        while result is None and time.monotonic() < deadline:
            try:
                result = handle.get(timeout=5)
            except TimeoutError:
                pass
            drain()
    finally:
        drain()
        if result is None:
            handle.cancel(terminate_containers=True)
            print("CANCELLED", flush=True)
    return result


def report(inputs, batches, truth):
    """Aggregates per arm. No raw text, context or row content."""
    lines = {}
    for arm in dict.fromkeys(b["arm"] for b in batches):
        own = [b for b in batches if b["arm"] == arm]
        samples = [s for b in own for s in b["samples"]]
        groups = Counter((inputs[s["input"]]["group"], s["valid"]) for s in samples)
        bad = [s for s in samples if not s["valid"]]
        labels = Counter()
        for s in samples:
            position = inputs[s["input"]]["position"]
            if s["valid"] and position in truth:
                labels[(truth[position], _label(s["raw"]))] += 1
        lines[arm] = {
            "samples": len(samples), "valid": len(samples) - len(bad),
            "failed_group_valid": f"{groups[('failed', True)]}/{groups[('failed', True)] + groups[('failed', False)]}",
            "control_group_valid": f"{groups[('control', True)]}/{groups[('control', True)] + groups[('control', False)]}",
            "stop_reasons": dict(Counter(s["stop"] for s in samples)),
            "output_tokens_median": sorted(s["output_tokens"] for s in samples)[len(samples) // 2],
            "output_tokens_total": sum(s["output_tokens"] for s in samples),
            "prompt_tokens_total": sum(s["prompt_tokens"] for s in samples),
            "batch_seconds": [round(b["seconds"], 1) for b in own],
            "parse_reasons": dict(Counter(parse_reason(s["raw"]) for s in bad)),
            "invalid_with_think_tags": sum(shape(s["raw"])["think"] for s in bad),
            "invalid_starting_with_brace": sum(shape(s["raw"])["starts_with_brace"] for s in bad),
            "invalid_max_repeated_trigram": max((shape(s["raw"])["most_repeated_trigram"] for s in bad), default=0),
            "invalid_evidence_codes_listed": sorted(shape(s["raw"])["evidence_codes_listed"] for s in bad),
            "valid_answers_truth->predicted": {f"{a}->{b}": n for (a, b), n in sorted(labels.items())},
        }
    return lines


def _label(raw):
    from product_classifier.policy_v2 import parse_assessment

    return parse_assessment(raw).classification


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    cli.add_argument("sample", type=Path)
    cli.add_argument("bench_run", type=Path)
    cli.add_argument("work", type=Path)
    cli.add_argument("--yes", action="store_true", help="confirm that spending on Modal is approved")
    args = cli.parse_args(argv)
    repo = Path(__file__).resolve().parents[2]
    if args.work.resolve().is_relative_to(repo):
        raise SystemExit("Raw outputs contain customer data: WORK_DIR must be outside the repository")
    for name in ("PC_MODAL_APP", "PC_MODAL_ENVIRONMENT"):
        if not os.environ.get(name):
            raise SystemExit(f"Set {name} to the app/environment that already holds the weights Volume")

    from product_classifier.deploy_profiles import apply_profile, resolve_profile

    apply_profile(os.environ, resolve_profile(os.environ, requested="l4-v19"))  # Same image as the benchmark.
    import importlib

    import modal

    app = importlib.import_module("verification.perf.modal_diag_app")
    if (app.CPU_LIMITS["cpu"][1], app.CPU_LIMITS["memory"][1], app.GPU_LIMITS["cpu"][1],
            app.GPU_LIMITS["memory"][1]) != (4.0, 12 * 1024, 3.0, 24 * 1024):
        raise SystemExit("Resource limits differ from the ones the cost ceiling assumes")
    cpu_worst = worst_usd(CPU_RATE, app.CPU_STARTUP_S, app.CPU_TIMEOUT_S)
    gpu_worst = worst_usd(GPU_RATE, app.GPU_STARTUP_S, app.GPU_TIMEOUT_S) + OVERHEAD_USD
    old = json.loads((args.bench_run / "arm-rc26.json").read_text(encoding="utf-8"))["report"]["rows"]
    new = json.loads((args.bench_run / "arm-rc27.json").read_text(encoding="utf-8"))["report"]["rows"]
    prior = sum(e["usd"] for e in json.loads((args.bench_run / "spend.json").read_text(encoding="utf-8")))
    truth, _ = read_truth(args.sample)
    chosen = select(old, new, truth)
    print(f"{sum(g == 'failed' for _, g in chosen)} failed + {sum(g == 'control' for _, g in chosen)} control rows; "
          f"worst case ${cpu_worst:.3f} + ${gpu_worst:.3f} = ${cpu_worst + gpu_worst:.3f} "
          f"(cap ${DIAG_BUDGET_USD}); earlier runs ${prior:.3f} of ${TOTAL_BUDGET_USD}", flush=True)
    if cpu_worst + gpu_worst > DIAG_BUDGET_USD or prior + cpu_worst + gpu_worst > TOTAL_BUDGET_USD:
        raise SystemExit("STOP: the worst case does not fit")
    if not args.yes:
        raise SystemExit("Dry run. Add --yes only after approval.")
    args.work.mkdir(parents=True, exist_ok=True)
    group = dict(chosen)
    inputs_path = args.work / "inputs.json"
    batches_path = args.work / "batches.jsonl"
    if batches_path.exists():
        raise SystemExit("A diagnosis already ran in this folder: not running it twice")

    stream = stream_snapshot(args.sample / "snapshot.json")
    rows = next(stream)
    selected = [[position, rows[position]] for position, _ in chosen]
    wanted = {url.strip() for _, row in selected for url in (*row["designs"].split("|"), row["thumbnail"]) if url.strip()}

    with modal.enable_output(), modal.Queue.ephemeral() as media_queue, modal.Queue.ephemeral() as results, app.app.run():
        if not inputs_path.exists():
            manifest, partition, used, total = [], 0, 0, 0
            for url, encoded, mime in stream:  # Uploaded before any container exists: no compute is billed.
                if url not in wanted:
                    continue
                data = base64.b64decode(encoded)
                if used + len(data) > PARTITION_BYTES and used:
                    partition, used = partition + 1, 0
                chunks = [data[i:i + CHUNK] for i in range(0, len(data), CHUNK)]
                for chunk in chunks:
                    media_queue.put(chunk, partition=f"p{partition}")
                manifest.append({"url": url, "mime": mime, "partition": f"p{partition}", "chunks": len(chunks)})
                used, total = used + len(data), total + len(data)
            print(f"queued {len(manifest)} media, {total / 1e6:.0f} MB", flush=True)
            reserve(args.work, "capture", cpu_worst, prior)
            began = time.monotonic()
            captured = call_bounded(app.capture, (media_queue, manifest, selected),
                                    app.CPU_STARTUP_S + app.CPU_TIMEOUT_S)
            settle(args.work, "capture", (time.monotonic() - began) / 3600 * CPU_RATE,
                   "done" if captured else "failed")
            if not captured:
                raise SystemExit("Capture did not finish: no GPU is started")
            _write(inputs_path, [{"position": c["position"], "group": group[c["position"]], "context": c["context"],
                                  "png": base64.b64encode(c["png"]).decode("ascii")} for c in captured["inputs"]])
            print(f"captured {len(captured['inputs'])} inputs in {captured['seconds']:.0f}s", flush=True)

        inputs = [dict(item, png=base64.b64decode(item["png"]))
                  for item in json.loads(inputs_path.read_text(encoding="utf-8"))]
        inputs.sort(key=lambda item: item["group"] != "failed")  # Failed rows first: they must not be cut.
        _write(args.work / "input-index.json", [{"position": i["position"], "group": i["group"]} for i in inputs])
        batches = []

        def drain():
            for text in results.get_many(20, block=False) or []:
                batch = json.loads(text)
                batches.append(batch)
                with batches_path.open("a", encoding="utf-8") as out:
                    out.write(text + "\n")
                print("BATCH", batch["arm"], len(batch["samples"]), "valid",
                      sum(s["valid"] for s in batch["samples"]), f"{batch['seconds']:.1f}s", flush=True)

        reserve(args.work, "generate", gpu_worst, prior)
        began = time.monotonic()
        summary = call_bounded(app.generate, (inputs, results), app.GPU_STARTUP_S + app.GPU_TIMEOUT_S, drain)
        settle(args.work, "generate", (time.monotonic() - began) / 3600 * GPU_RATE + OVERHEAD_USD,
               "done" if summary else "failed")
    if summary:
        _write(args.work / "summary.json", summary)
    result = report(inputs, batches, truth)
    _write(args.work / "report.json", result)
    print(json.dumps({"run": summary, "arms": result}, indent=1))
    return 0 if summary else 1


if __name__ == "__main__":
    raise SystemExit(main())
