"""Build the small frozen RC.27 benchmark snapshot from a local production job and the human labels.

Runs locally on CPU. It downloads media from the hosts you approve and writes customer data, so ``--out`` must be
outside the repository. Prints counts only.

    python -m verification.perf.rc27_sample --job <...\\c05_jobs\\c05_x> --labels <Blind_600.xlsx> \\
        --out <private folder> --host fineartamerica.com --host ...

Strata (deterministic): human PER that the job missed (RC.26 false negatives), other human PER, human FIX, rows
whose media is a PDF, and rows the job reported as FAILED. Only rows matched to a human label go into truth.csv;
no model output or AI-assisted judgement is ever written there.
"""

import argparse
import base64
import collections
import csv
import json
import random
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlsplit

from product_classifier.config import V1Config
from product_classifier.production_media import ApprovedMedia, MediaAccessError
from verification.perf.qa_audit import EXCLUDED, group_split, key, load_job, load_labels

REPOSITORY = Path(__file__).resolve().parents[2]
QUOTA = {"per_missed": 40, "per_other": 40, "fix": 60, "pdf": 10, "failed": 10}
SEED = 20261210


def urls(row):
    return [url.strip() for url in (*row["designs"].split("|"), row["thumbnail"]) if url.strip()]


def pick(rows, truth, results, quota=QUOTA, seed=SEED):
    """``[(job row index, stratum, sample id or None)]``. ``results``: job row index -> result row."""
    by_key = collections.defaultdict(list)
    for index, row in enumerate(rows):
        by_key[key(row["title"], row["designs"], row["thumbnail"])].append(index)
    pools = collections.defaultdict(list)
    for item in truth:
        for index in by_key.get(item["key"], [])[:1]:
            predicted = results.get(index, {}).get("classification")
            stratum = "fix" if item["label"] == "FIX" else "per_missed" if predicted == "FIX" else "per_other"
            pools[stratum].append((index, item["sample"]))
    labelled = {index for pool in pools.values() for index, _ in pool}
    for index, row in enumerate(rows):
        if index in labelled:
            continue
        if results.get(index, {}).get("status") == "failed":
            pools["failed"].append((index, None))
        elif any(urlsplit(url).path.lower().endswith(".pdf") for url in urls(row)):
            pools["pdf"].append((index, None))
    rng, chosen = random.Random(seed), []
    for stratum, limit in quota.items():
        pool = sorted(pools[stratum], key=lambda item: item[0])
        chosen += [(index, stratum, sample) for index, sample in rng.sample(pool, min(limit, len(pool)))]
    return sorted(chosen, key=lambda item: item[0])


def download(media, url, sleep=time.sleep):
    """``[base64, content type]`` or None. Only transient errors are retried, at most twice."""
    for attempt in range(3):
        try:
            data, content_type = media.fetch(url)
            return [base64.b64encode(data).decode("ascii"), content_type]
        except (MediaAccessError, ValueError):
            return None  # Outside the approved scope or malformed: never retried.
        except Exception:
            if attempt == 2:
                return None
            sleep(2 * (attempt + 1))


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    cli.add_argument("--job", type=Path, required=True)
    cli.add_argument("--labels", required=True)
    cli.add_argument("--out", type=Path, required=True)
    cli.add_argument("--host", action="append", default=[],
                     help="approved HTTPS media host (repeat). Default: the job's own approved media_hosts")
    args = cli.parse_args(argv)
    if args.out.resolve().is_relative_to(REPOSITORY):
        raise SystemExit("--out must be outside the repository: the snapshot holds customer data")
    rows = json.loads((args.job / "input.json").read_text(encoding="utf-8"))["rows"]
    results = {int(r["row_index"]): r for found in load_job(str(args.job)).values() for r in found}
    truth = [item for item in load_labels(args.labels) if item["sample"] not in EXCLUDED]
    chosen = pick(rows, truth, results)
    # The authorisation is the one the job ran under; --host can only narrow or replace it explicitly.
    hosts = args.host or json.loads((args.job / "job.json").read_text(encoding="utf-8")).get("media_hosts")
    if not hosts:
        raise SystemExit("The job records no approved media hosts: pass --host")
    media = ApprovedMedia(hosts, V1Config().max_download_bytes)
    wanted = list(dict.fromkeys(url for index, _, _ in chosen for url in urls(rows[index])))
    assets, failures = {}, 0
    with ThreadPoolExecutor(max_workers=6) as pool:
        for done, (url, asset) in enumerate(zip(wanted, pool.map(lambda url: download(media, url), wanted)), 1):
            if asset is None:
                failures += 1  # Left out on purpose: the benchmark then sees the same media error.
            else:
                assets[url] = asset
            if done % 25 == 0 or done == len(wanted):
                print(f"{done}/{len(wanted)} sources, {failures} failed", file=sys.stderr, flush=True)
    args.out.mkdir(parents=True, exist_ok=False)
    (args.out / "snapshot.json").write_text(
        json.dumps({"rows": [rows[index] for index, _, _ in chosen], "assets": assets}), encoding="utf-8")
    (args.out / "strata.json").write_text(
        json.dumps({position: stratum for position, (_, stratum, _) in enumerate(chosen)}), encoding="utf-8")
    split, _ = group_split(truth)
    labels = {item["sample"]: item["label"] for item in truth}
    with (args.out / "truth.csv").open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        writer.writerow(["row_index", "label", "split"])
        writer.writerows([position, labels[sample], split[sample]]
                         for position, (_, _, sample) in enumerate(chosen) if sample)
    print(json.dumps({"rows": len(chosen), "strata": collections.Counter(s for _, s, _ in chosen),
                      "assets": len(assets), "media_failures": failures}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
