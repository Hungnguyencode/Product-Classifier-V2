"""Reserve sequential GPU attempts locally and accept verified output artifacts."""

import argparse
import json
from pathlib import Path
from uuid import uuid4

from product_classifier.engine_v2 import _lease
from product_classifier.quality_v21 import CANDIDATES
from product_classifier.remote import _save
from product_classifier.remote_artifacts import sha256


def digest_file(path):
    return sha256(path.read_bytes())


def reserve(ledger, arm, max_rows=None):
    if max_rows is not None and (type(max_rows) is not int or max_rows != ledger["max_rows"]):
        raise ValueError("Both arms must use the row budget fixed in the ledger")
    state = ledger["arms"][arm]
    if state["pending"] is not None:
        raise ValueError("This arm already has an outstanding attempt; check Kaggle before any retry")
    previous = state["accepted"][-1] if state["accepted"] else {}
    processed = previous.get("processed", 0)
    if processed >= ledger["row_count"]:
        raise ValueError("This arm already completed the cohort")
    number = len(state["accepted"]) + 1
    reservation = uuid4().hex[:12]
    ticket = {"bundle_sha256": ledger["bundle_sha256"], "engine": arm.split("-")[0], "attempt": number,
              "max_rows": ledger["max_rows"], "processed_before": processed, "reservation": reservation,
              "parent_attempt_sha256": previous.get("attempt_sha256"),
              "parent_checkpoint_sha256": previous.get("checkpoint_sha256"),
              "output": f"c08-{arm}-a{number}-{reservation}"}
    if arm.startswith("v2-"):
        ticket["candidate"] = arm.split("-")[1]
        if ticket["candidate"] == "B2":
            ticket["candidate_policy"] = CANDIDATES["B2"].identity
    state["pending"] = ticket
    return ticket


def accept(ledger, arm, directory, expected_sha256):
    state = ledger["arms"][arm]
    ticket = state["pending"]
    if ticket is None:
        raise ValueError("This arm has no outstanding reservation")
    raw = (directory / "attempt.json").read_bytes()
    if sha256(raw) != expected_sha256:
        raise ValueError("Attempt artifact SHA-256 does not match worker output")
    attempt = json.loads(raw)
    target = min(ticket["processed_before"] + ticket["max_rows"], ledger["row_count"])
    boundaries = [item["processed"] for item in state["accepted"]] + [target]
    status = "COMPLETED" if target == ledger["row_count"] else "PARTIAL"
    checkpoint = directory / ("checkpoint.jsonl" if arm == "v1" else "checkpoint.sqlite3")
    if (attempt["ticket"] != ticket or attempt["identity"]["bundle_sha256"] != ledger["bundle_sha256"]
            or attempt["identity"]["engine"] != ticket["engine"]
            or attempt["identity"].get("candidate") != ticket.get("candidate") or attempt["processed"] != target
            or ("candidate_policy" in ticket and attempt["identity"].get("policy") != ticket["candidate_policy"])
            or attempt["new_rows"] != target - ticket["processed_before"] or attempt["status"] != status
            or attempt["pending"] != ledger["row_count"] - target or attempt["chunk_boundaries"] != boundaries
            or attempt["parent_attempt_sha256"] != ticket["parent_attempt_sha256"]
            or attempt["parent_checkpoint_sha256"] != ticket["parent_checkpoint_sha256"]
            or digest_file(checkpoint) != attempt["checkpoint_sha256"]):
        raise ValueError("Attempt does not extend the ledger's latest verified checkpoint")
    result = {"attempt": ticket["attempt"], "processed": target, "status": status,
              "attempt_sha256": expected_sha256, "checkpoint_sha256": attempt["checkpoint_sha256"],
              "output": ticket["output"]}
    state["accepted"].append(result)
    state["pending"] = None
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, required=True)
    actions = parser.add_subparsers(dest="action", required=True)
    for action in ("reserve", "accept", "release"):
        sub = actions.add_parser(action)
        sub.add_argument("arm", choices=("v1", "v2", *(f"v2-{key}" for key in CANDIDATES)))
        if action == "reserve":
            sub.add_argument("--max-rows", type=int)
        elif action == "accept":
            sub.add_argument("--output", type=Path, required=True)
            sub.add_argument("--sha256", required=True)
        else:
            sub.add_argument("--reservation", required=True)
            sub.add_argument("--confirmed-stopped", action="store_true", required=True)
    args = parser.parse_args()
    try:
        bundle_path = args.bundle.resolve()
        raw = bundle_path.read_bytes()
        bundle = json.loads(raw)
        if bundle.get("local_stage"):
            raise ValueError("A local staging bundle cannot reserve or accept GPU attempts")
        if "holdout_lock_sha256" in bundle:
            if args.arm not in ("v2", "v2-B"):
                raise ValueError("Holdout permits only frozen V2 and Candidate B")
            if args.action == "reserve":
                if args.max_rows not in (None, bundle["row_count"]):
                    raise ValueError("Holdout requires one full-cohort attempt per arm")
                args.max_rows = bundle["row_count"]
        if args.arm == "v2-B2" or "candidate" in bundle:
            if (args.arm != "v2-B2" or bundle.get("candidate") != "B2"
                    or bundle.get("candidate_policy") != CANDIDATES["B2"].identity or bundle["row_count"] != 600):
                raise ValueError("The B2 lane requires its bound full-cohort bundle")
        digest = sha256(raw)
        path = bundle_path.parent / "attempt-ledger.json"
        lock = _lease(path.with_suffix(".lock"))
        if lock is None:
            raise ValueError("Another process is updating this attempt ledger")
        with lock:
            if path.exists():
                ledger = json.loads(path.read_bytes())
            elif args.action == "reserve":
                ledger = {"bundle_sha256": digest, "row_count": bundle["row_count"],
                          "max_rows": 150 if args.max_rows is None else args.max_rows,
                          "arms": {arm: {"pending": None, "accepted": [], "released": []} for arm in ("v1", "v2")}}
            else:
                raise ValueError("Reserve the first attempt before updating the ledger")
            if (ledger["bundle_sha256"] != digest or ledger["row_count"] != bundle["row_count"]
                    or not 1 <= ledger["max_rows"] <= bundle["row_count"]):
                raise ValueError("The ledger requires its original bundle and a valid row budget")
            if args.arm == "v2-B2" and ledger["max_rows"] != 600:
                raise ValueError("The B2 lane requires one 600-row attempt")
            if args.arm.startswith("v2-"):
                ledger["arms"].setdefault(args.arm, {"pending": None, "accepted": [], "released": []})
            if args.action == "reserve":
                result = reserve(ledger, args.arm, args.max_rows)
            elif args.action == "accept":
                result = accept(ledger, args.arm, args.output, args.sha256)
            else:
                state = ledger["arms"][args.arm]
                result = state["pending"]
                if result is None or result["reservation"] != args.reservation:
                    raise ValueError("Release requires the outstanding reservation")
                state["released"].append(result)
                state["pending"] = None
            _save(path, ledger)
        print(json.dumps(result, ensure_ascii=False))
    except (OSError, ValueError, KeyError) as exc:
        parser.exit(1, f"C08 ledger: {exc}\n")


if __name__ == "__main__":
    main()
