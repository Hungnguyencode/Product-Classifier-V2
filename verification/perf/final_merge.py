"""Merge chunked arms (``<prefix>_c1``, ``_c2``, ...) of final_bench results into one arm per prefix (offline).

Rows, shadow samples and invalid-output diagnostics are concatenated (row indices are already payload positions);
wall/GPU seconds and token counters are summed, so the merged arm reads like one run without the chunk boundaries.

    python -m verification.perf.final_merge OUT.json RESULT_OR_PARTIAL.json [...] --prefix t4_v13 --prefix l4_final
"""

import argparse
import json
import re
from pathlib import Path

SUMMED = ("wall_seconds", "qwen_gpu_busy_seconds", "qwen_gpu_idle_seconds")


def merge(arms, prefix):
    parts = sorted((name for name in arms if re.fullmatch(re.escape(prefix) + r"_c\d+", name)),
                   key=lambda name: int(name.rsplit("_c", 1)[1]))
    if not parts or any("results" not in arms[name] for name in parts):
        raise ValueError(f"{prefix}: missing or failed chunks {parts}")
    merged = {"spec": {"chunks": parts, **{k: v for k, v in arms[parts[0]]["spec"].items()
                                           if k not in ("name", "offset", "rows")}},
              "state": "COMPLETED" if all(arms[n]["state"] == "COMPLETED" for n in parts) else "INCOMPLETE",
              "results": [], "shadow": [], "invalid": [], "tokens": {}}
    for name in parts:
        arm = arms[name]
        merged["results"] += arm["results"]
        merged["shadow"] += arm.get("shadow", [])
        merged["invalid"] += arm.get("invalid", [])
        for key in SUMMED:
            merged[key] = round(merged.get(key, 0) + (arm.get(key) or 0), 3)
        for key, value in (arm.get("tokens") or {}).items():
            merged["tokens"][key] = (max if key == "max_generated" else sum)((merged["tokens"].get(key, 0), value))
        merged["vram_peak_allocated"] = max(merged.get("vram_peak_allocated", 0), arm.get("vram_peak_allocated") or 0)
    merged["processed"] = len(merged["results"])
    merged["rows_per_hour"] = round(merged["processed"] / merged["wall_seconds"] * 3600, 1)
    return merged


def main(argv=None):
    cli = argparse.ArgumentParser()
    cli.add_argument("out", type=Path)
    cli.add_argument("inputs", type=Path, nargs="+")
    cli.add_argument("--prefix", action="append", required=True)
    args = cli.parse_args(argv)
    arms, meta = {}, {}
    for path in args.inputs:
        raw = json.loads(path.read_text(encoding="utf-8"))
        result = raw.get("result") or raw
        arms.update(result["arms"])
        meta = {"gpu": raw.get("gpu") or ("L4" if "L4" in str(result.get("gpu")) else "T4"), "cpu": raw.get("cpu", 2.0),
                "image": raw.get("image")}
    merged = {prefix: merge(arms, prefix) for prefix in args.prefix}
    args.out.write_text(json.dumps(dict(meta, result={"arms": merged, "gpu": meta["gpu"]})), encoding="utf-8")
    for prefix, arm in merged.items():
        print(prefix, arm["state"], arm["processed"], arm["wall_seconds"], arm["rows_per_hour"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
