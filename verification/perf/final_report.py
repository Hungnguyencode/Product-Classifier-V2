"""Offline scoring of final_bench GPU results against human labels (read-only). Prints a compact table.

    python -m verification.perf.final_report LABELS.json PAYLOAD.json RESULT.json [RESULT.json ...] --baseline t4_nf4_b12
Agreement with the baseline is reported separately from accuracy; model output is never used as ground truth.
"""

import argparse
import collections
import json
from pathlib import Path

RATES = {"T4": 0.54, "L4": 0.74}  # modal billing rates (USD/hour), 2026-12-04


EFFECTIVE = {}  # Optional measured all-in USD/hour per GPU (billing / container time), set with --rate.


def hourly(gpu, cpu):
    if gpu in EFFECTIVE:
        return EFFECTIVE[gpu]
    return RATES.get(gpu, 0.54) + (cpu or 2.0) * 0.0473 + 8 * 0.008  # GPU + cores + 8 GiB (list prices).


def metrics(pairs):
    """pairs: list of (human, predicted|None). Coverage separate from accuracy."""
    cm = collections.Counter((h, p) for h, p in pairs if p in ("PER", "FIX"))
    covered = sum(cm.values())
    out = {"n": len(pairs), "covered": covered, "coverage": covered / len(pairs) if pairs else 0.0}
    f1s = []
    for label in ("PER", "FIX"):
        other = "FIX" if label == "PER" else "PER"
        tp, fp, fn = cm[(label, label)], cm[(other, label)], cm[(label, other)]
        precision = tp / (tp + fp) if tp + fp else 0.0
        recall = tp / (tp + fn) if tp + fn else 0.0
        f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
        out[label] = {"precision": round(precision, 4), "recall": round(recall, 4), "f1": round(f1, 4)}
        f1s.append(f1)
    out["macro_f1"] = round(sum(f1s) / 2, 4)
    out["accuracy"] = round((cm[("PER", "PER")] + cm[("FIX", "FIX")]) / covered, 4) if covered else 0.0
    return out


def load(paths):
    arms = {}
    for path in paths:
        report = json.loads(Path(path).read_text(encoding="utf-8"))
        result = report.get("result") or {}
        for name, arm in (result.get("arms") or {}).items():
            arm = dict(arm, gpu=report.get("gpu"), image=report.get("image"), device=result.get("gpu"), cpu=report.get("cpu"),
                       backend=result.get("backend"), setup=result.get("setup"),
                       model_load=result.get("model_load_seconds"))
            arms[name] = arm
        if report.get("error"):
            arms[f"!{Path(path).stem}"] = {"error": report["error"]}
    return arms


def summarize(labels, payload, arms, baseline):
    refs = payload["refs"]
    human = {}
    for position, (name, index) in enumerate(refs):
        if name == "l600" and labels[index]["scored"]:
            human[position] = (labels[index]["label"], labels[index]["split"])
    base = {r["row_index"]: r for r in arms.get(baseline, {}).get("results", [])}
    table = {}
    for name, arm in arms.items():
        if "results" not in arm:
            table[name] = {"error": arm.get("error")}
            continue
        rows = {r["row_index"]: r for r in arm["results"]}
        pred = {i: (r["classification"] if r["status"] == "completed" else None) for i, r in rows.items()}
        tokens = arm.get("tokens") or {}
        wall = arm["wall_seconds"]
        rate = hourly(arm.get("gpu"), arm.get("cpu"))
        n = len(rows)
        diff = [i for i in rows if base and (base.get(i, {}).get("classification"), base.get(i, {}).get("status"))
                != (rows[i]["classification"], rows[i]["status"])]
        inv_rows = [i for i, r in rows.items() if "QWEN_INVALID_OUTPUT" in r["errors"]]
        reasons = collections.Counter(item["reason"] for item in arm.get("invalid", []))
        table[name] = {
            "gpu": arm.get("gpu"), "fla": (arm.get("backend") or {}).get("torch_chunk_gated_delta_rule", "?"),
            "wall_s": wall, "rows_per_h": arm["rows_per_hour"], "usd_per_1000": round(wall / n * 1000 / 3600 * rate, 4),
            "gpu_busy_s": arm.get("qwen_gpu_busy_seconds"), "gpu_idle_s": arm.get("qwen_gpu_idle_seconds"),
            "gpu_util": arm.get("gpu_util_mean"), "vram_gib": round((arm.get("vram_peak_allocated") or 0) / 2**30, 2),
            "tokens_gen": tokens.get("generated_tokens"), "decode_steps": tokens.get("decode_steps"),
            "pad_waste": round(1 - tokens["prompt_tokens"] / tokens["padded_prompt_tokens"], 3)
            if tokens.get("padded_prompt_tokens") else None,
            "failed": sum(1 for r in rows.values() if r["status"] != "completed"), "invalid_rows": len(inv_rows),
            "invalid_reasons": dict(reasons), "diff_vs_baseline": len(diff),
            "quality_all": metrics([(h, pred.get(i)) for i, (h, _) in human.items()]),
            "quality_test": metrics([(h, pred.get(i)) for i, (h, s) in human.items() if s == "test"]),
        }
    return table


def main(argv=None):
    cli = argparse.ArgumentParser()
    cli.add_argument("labels", type=Path)
    cli.add_argument("payload", type=Path)
    cli.add_argument("results", type=Path, nargs="+")
    cli.add_argument("--baseline", default="t4_nf4_b12")
    cli.add_argument("--out", type=Path)
    cli.add_argument("--rate", action="append", default=[], help="GPU=USD_per_hour measured all-in rate")
    args = cli.parse_args(argv)
    EFFECTIVE.update({k: float(v) for k, v in (item.split("=", 1) for item in args.rate)})
    labels = json.loads(args.labels.read_text(encoding="utf-8"))
    payload = json.loads(args.payload.read_text(encoding="utf-8"))
    table = summarize(labels, payload, load(args.results), args.baseline)
    if args.out:
        args.out.write_text(json.dumps(table, indent=1), encoding="utf-8")
    for name, row in table.items():
        if "error" in row:
            print(name, "ERROR", row["error"])
            continue
        q = row["quality_all"]
        print(f"{name:20s} {row['gpu']} fla={row['fla'][:12]:12s} wall={row['wall_s']:7.1f}s rows/h={row['rows_per_h']:7.0f} "
              f"$/1k={row['usd_per_1000']:.3f} idle={row['gpu_idle_s']} util={row['gpu_util']} vram={row['vram_gib']} "
              f"gen={row['tokens_gen']} steps={row['decode_steps']} pad={row['pad_waste']} failed={row['failed']} "
              f"invalid={row['invalid_rows']} {row['invalid_reasons']} diff={row['diff_vs_baseline']} "
              f"acc={q['accuracy']} cov={q['coverage']:.3f} mF1={q['macro_f1']} PER(P/R)={q['PER']['precision']}/{q['PER']['recall']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
