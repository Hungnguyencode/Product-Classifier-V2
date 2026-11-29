"""Reserve one diagnostic Modal preflight or retrieve its existing result."""

import argparse
import json
import os
import re
from pathlib import Path

from product_classifier.production_worker import PACKAGES
from product_classifier.runtime_v2 import MODEL_REVISIONS

KEY = "preflight-hf03"


def save_and_validate(result, observed):
    # Freeze the evidence even when the remote function returned an application failure.
    with observed.open("x", encoding="utf-8") as stream:
        json.dump(result, stream, indent=2, ensure_ascii=False)
        stream.write("\n")
    if not isinstance(result, dict) or result.get("status") != "PASS":
        raise ValueError("Preflight did not return application PASS. See the saved observation.")
    expected = {"python": "3.13.16", "torch": "2.11.0+cu130", "cuda": "13.0", "packages": PACKAGES}
    if ("T4" not in result.get("device", "") or result.get("models") != MODEL_REVISIONS
            or result.get("runtime") != expected
            or not any(step.get("stage") == "cache_commit" and step.get("status") == "OK"
                       for step in result.get("stages", []))):
        raise ValueError("Preflight result did not match pinned runtime, models or Volume receipt.")


def collect(root, sdk, *, start=False):
    ticket = root / f"{KEY}-call.txt"
    observed = root / f"{KEY}-observed.json"
    if observed.exists():
        raise FileExistsError("Preserve and inspect the existing observation.")
    if start:
        with ticket.open("x", encoding="ascii") as stream:
            call = sdk.Function.from_name(os.environ["PC_MODAL_APP"], "run_gpu",
                                          environment_name=os.environ["MODAL_ENVIRONMENT"]).spawn(KEY)
            stream.write(call.object_id + "\n")
    else:
        call_id = ticket.read_text(encoding="ascii").strip()
        if not re.fullmatch(r"fc-[A-Za-z0-9]+", call_id):
            raise ValueError("The ticket has no confirmed call ID. Reconcile it in the Dashboard.")
        call = sdk.FunctionCall.from_id(call_id)
    result = call.get(timeout=1000)
    save_and_validate(result, observed)


def main():
    import modal

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("start-once", "retrieve"))
    parser.add_argument("--root", type=Path, required=True)
    args = parser.parse_args()
    try:
        collect(args.root, modal, start=args.action == "start-once")
    except Exception as exc:
        parser.exit(1, f"Diagnostic preflight not accepted ({type(exc).__name__}). Inspect the saved ticket and observation.\n")
    print("Application PASS saved. Review Usage & Billing before G5-A.")


if __name__ == "__main__":
    main()
