"""H01 deterministic stratified SRSWOR of canonical product representatives."""

import random
import re
from collections import Counter, defaultdict
from urllib.parse import urlsplit

from product_classifier.config import SOURCE_FIELDS
from product_classifier.media import split_urls
from product_classifier.quality_v21 import CANDIDATES
from product_classifier.runtime_v2 import MODEL_REVISIONS
from verification.c08.predictions import POLICIES

DESIGN = "h01-canonical-stratified-srswor-v1"
ALLOCATION = {"PER": 60, "FIX": 120, "FAILED": 20}
SELECTED_REPORT_SHA = "11c3a9ef8b063ca1478566dbecd722761d04b5a8096ae02fd336f81066f5afca"
ARMS = {"v2": POLICIES["v2"], "v2-B": CANDIDATES["B"].identity}
HASH = re.compile(r"[0-9a-f]{64}")


def normalized_url(value):
    # Preserve case in paths and all query parameters, which can identify different assets.
    value = value.strip()
    if not value:
        return ""
    try:
        parsed = urlsplit(value)
        if parsed.scheme.lower() in {"http", "https"} and parsed.hostname and parsed.username is None:
            port = parsed.port
            host = parsed.hostname.lower()
            authority = host if port in (None, 80 if parsed.scheme == "http" else 443) else f"{host}:{port}"
            return f"{authority}{parsed.path or '/'}" + (f"?{parsed.query}" if parsed.query else "")
    except ValueError:
        pass
    return value.split("#", 1)[0]


def tokens(entry, extra):
    source = entry["source"]
    product = extra.get("product_ids", [])
    if any(not isinstance(value, str) or not value.strip() for value in product):
        raise ValueError("Product IDs must be nonempty provider-scoped strings")
    urls = split_urls(source["designs"]) + [source["thumbnail"]]
    found = {("row", entry["original_row_index"])}
    found.update(("url", url) for value in urls if (url := normalized_url(value)))
    found.update(("product", source["provider"].casefold() + "|" + value.strip()) for value in product)
    for field in ("byte_hashes", "pixel_hashes"):
        for value in extra.get(field, []):
            if not isinstance(value, str) or not HASH.fullmatch(value):
                raise ValueError("Fingerprint must be a lowercase SHA-256")
            found.add((field, value))
    return found


def frame(rows, development, index):
    universe = {row["original_row_index"]: row for row in rows}
    if len(universe) != len(rows) or any(type(i) is not int or i < 0 for i in universe):
        raise ValueError("Source row identities must be unique zero-based indices")
    dev = {row["original_row_index"]: row for row in development}
    if not dev or len(dev) != len(development) or not dev.keys() <= universe.keys():
        raise ValueError("Invalid development cohort")
    if any(universe[i]["source"] != row["source"] for i, row in dev.items()):
        raise ValueError("Development product fields differ from the source population")
    if not index.keys() <= {str(i) for i in universe}:
        raise ValueError("Fingerprint index refers to unknown source rows")
    forbidden = set().union(*(tokens(row, index.get(str(i), {})) for i, row in dev.items()))
    keys = {i: tokens(row, index.get(str(i), {})) for i, row in universe.items()}
    excluded = {i for i in keys.keys() - dev.keys() if keys[i] & forbidden}
    url_overlaps = sum(any(key[0] == "url" for key in keys[i] & forbidden) for i in excluded)
    parent = dict(zip(keys, keys))
    owners = {}

    def leader(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i in sorted(keys):
        for key in keys[i]:
            previous = owners.setdefault(key, i)
            first, second = sorted((leader(i), leader(previous)))
            parent[second] = first
    development_clusters = {leader(i) for i in dev}
    eligible = [i for i in keys if leader(i) not in development_clusters]
    clusters = Counter(leader(i) for i in eligible)
    canonical = [universe[i] for i in sorted(clusters)]
    return canonical, {"source_rows": len(rows), "development_rows": len(dev),
                       "direct_url_overlap_rows": url_overlaps, "all_direct_overlap_rows": len(excluded),
                       "url_clean_rows": len(rows) - len(dev) - url_overlaps,
                       "transitive_overlap_rows": len(rows) - len(dev) - len(excluded) - len(eligible),
                       "duplicate_clusters": sum(size > 1 for size in clusters.values()),
                       "nonrepresentative_rows": len(eligible) - len(canonical)}


def allocate(groups, target):
    counts = {key: min(len(items), 2) for key, items in groups.items()}
    if not sum(counts.values()) <= target <= sum(map(len, groups.values())):
        raise ValueError("Allocation cannot cover all providers with at least two draws per non-census stratum")
    for _ in range(target - sum(counts.values())):
        key = min((key for key in counts if counts[key] < len(groups[key])),
                  key=lambda key: (counts[key] / len(groups[key]), key))
        counts[key] += 1
    return counts


def validate_design(entries, protocol):
    groups = defaultdict(list)
    if not entries or len({row["sample_id"] for row in entries}) != len(entries) or len(
        {row["original_row_index"] for row in entries}
    ) != len(entries):
        raise ValueError("Sample identities must be unique and nonempty")
    for i, row in enumerate(entries):
        if row["job_row_index"] != i or row["stratum"] != f"{row['historical']}/{row['source']['provider'].strip().casefold()}":
            raise ValueError("Invalid sample mapping or provider stratum")
        groups[row["stratum"]].append(i)
    strata = protocol["strata"]
    if groups.keys() != strata.keys():
        raise ValueError("Sample strata do not match the locked design")
    for name, indices in groups.items():
        N, n = (strata[name][key] for key in ("N", "n"))
        if (type(N) is not int or type(n) is not int or not 0 < n <= N or n != len(indices)
                or (n == 1 and N != n) or strata[name]["inclusion_probability"] != n / N
                or any(entries[i]["weight"] != N / n for i in indices)):
            raise ValueError("Locked stratum counts, inverse probabilities or weights are invalid")
    if sum(stratum["N"] for stratum in strata.values()) != protocol["population"]:
        raise ValueError("Population does not reconcile with strata")
    return groups


def sample(rows, development, index, *, seed, allocation=ALLOCATION, source_sha256=None):
    if allocation.keys() != ALLOCATION.keys() or any(type(n) is not int or n < 0 for n in allocation.values()):
        raise ValueError("Invalid historical class allocation")
    canonical, audit = frame(rows, development, index)
    strata, selected, reserves = {}, [], {}
    rng = random.Random(seed)
    for label, target in allocation.items():
        groups = defaultdict(list)
        for row in canonical:
            if row["historical"] == label:
                groups[row["source"]["provider"].strip().casefold()].append(row)
        if target == 0 and not groups:
            continue
        if label == "FAILED" and "spokecustom" in groups:
            spoke = groups["spokecustom"]
            rest = {key: items for key, items in groups.items() if key != "spokecustom"}
            other_min = sum(min(len(items), 2) for items in rest.values())
            spoke_min = max(min(len(spoke), 2), target - sum(map(len, rest.values())))
            spoke_max = min(len(spoke), target - other_min)
            if spoke_min > spoke_max:
                raise ValueError("FAILED allocation cannot cover both source groups")
            spoke_n = min(spoke_max, max(spoke_min, target // 2))
            counts = dict(allocate(rest, target - spoke_n), spokecustom=spoke_n)
        else:
            counts = allocate(groups, target)
        for provider in sorted(groups):
            members = groups[provider]
            rng.shuffle(members)
            name = f"{label}/{provider}"
            n, N = counts[provider], len(members)
            strata[name] = {"N": N, "n": n, "inclusion_probability": n / N}
            selected.extend(dict(row, stratum=name, weight=N / n) for row in members[:n])
            reserves[name] = [row["original_row_index"] for row in members[n:]]
    if sum(item["N"] for item in strata.values()) != len(canonical):
        raise ValueError("At least one eligible population row has no sampling stratum")
    rng.shuffle(selected)
    entries = [dict(row, sample_id=f"H{j+1:03d}", job_row_index=j) for j, row in enumerate(selected)]
    protocol = {"version": 1, "design": DESIGN, "seed": seed, "allocation": dict(allocation), "strata": strata,
                "population": len(canonical), "audit": audit, "source_sha256": source_sha256,
                "reserve_rule": "rebuild_entire_frame_before_redraw_no_post_draw_substitution",
                "bootstrap": {"seed": 20261127, "replicates": 2000},
                "identity": {"policies": ARMS, "models": MODEL_REVISIONS},
                "operational_targets": {"precision": .90, "failure_rate": .01, "seconds": [5, 7]},
                "research_targets": {"accuracy": .90, "precision": .90, "recall": .80, "f1": .84}}
    return {"kind": "independent_holdout", "entries": entries}, protocol, reserves
