"""Reserve one diagnostic Modal preflight or retrieve its existing result."""

import argparse
import io
import json
import os
import pickle
import re
from importlib.metadata import version
from pathlib import Path
from unittest.mock import patch

from product_classifier.modal_response import validate_json_values
from product_classifier.production_worker import PACKAGES
from product_classifier.runtime_v2 import MODEL_REVISIONS

KEY = "preflight-hf04"
LEGACY_KEY = "preflight-hf03"
MAX_LEGACY_RESULT = 64 * 1024


def decode_hf03(data):
    """Read only the historical primitive payload and its known TorchVersion field."""
    if len(data) > MAX_LEGACY_RESULT:
        raise ValueError("HF03 result exceeds the recovery size limit.")
    stream = io.BytesIO(data)

    class LegacyTorchVersion(str):
        pass

    class RecoveryUnpickler(pickle.Unpickler):
        def find_class(self, module, name):
            if (module, name) == ("torch.torch_version", "TorchVersion"):
                return LegacyTorchVersion
            raise pickle.UnpicklingError("Unexpected global in HF03 result.")

    result = RecoveryUnpickler(stream).load()
    runtime = result.get("runtime") if type(result) is dict else None
    if stream.read(1) or type(runtime) is not dict or type(runtime.get("torch")) is not LegacyTorchVersion:
        raise pickle.UnpicklingError("Expected an HF03 TorchVersion compatibility payload.")
    runtime["torch"] = str.__str__(runtime["torch"])
    return validate_json_values(result)


def recover_hf03(root, sdk):
    """Retrieve the fixed legacy ticket without importing torch or spawning a call."""
    from modal._utils import function_utils
    from modal_proto import api_pb2

    if version("modal") != "1.6.4":
        raise ValueError("HF03 recovery requires Modal SDK 1.6.4.")
    observed = root / f"{LEGACY_KEY}-observed.json"
    if observed.exists():
        raise FileExistsError("Preserve and inspect the existing observation.")
    call = sdk.FunctionCall.from_id(read_call_id(root / f"{LEGACY_KEY}-call.txt"))

    def deserialize_success(data, data_format, client):
        if data_format != api_pb2.DATA_FORMAT_PICKLE:
            raise ValueError("Unexpected HF03 transport format.")
        return decode_hf03(data)

    def reject_remote_exception(data, client):
        raise pickle.UnpicklingError("HF03 recovery accepts successful transport results only.")

    # Scoped to this read-only recovery command. Never unpickle a remote exception.
    with (patch.object(function_utils, "deserialize_data_format", deserialize_success),
          patch.object(function_utils, "deserialize", reject_remote_exception)):
        result = call.get(timeout=0)
    save_and_validate(result, observed)


def safe_exception_chain(exc):
    parts, seen = [], set()
    while exc is not None and id(exc) not in seen:
        seen.add(id(exc))
        name = type(exc).__name__
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,63}", name):
            name = "Exception"
        module = getattr(exc, "name", None) if isinstance(exc, ModuleNotFoundError) else None
        if module in ("torch", "torch.torch_version", "numpy"):
            name += f" [missing module: {module}]"
        parts.append(name)
        exc = exc.__cause__ or exc.__context__
    return " -> ".join(parts)


def save_and_validate(result, observed):
    # Freeze the evidence even when the remote function returned an application failure.
    validate_json_values(result)
    with observed.open("x", encoding="utf-8") as stream:
        json.dump(result, stream, indent=2, ensure_ascii=False)
        stream.write("\n")
    validate_observation(result)


def validate_observation(result):
    validate_json_values(result)
    if not isinstance(result, dict) or result.get("status") != "PASS":
        raise ValueError("Preflight did not return application PASS. See the saved observation.")
    expected = {"python": "3.13.16", "torch": "2.11.0+cu130", "cuda": "13.0", "packages": PACKAGES}
    expected_stages = (
        "cache_reload", "claim", "runtime_check", "cuda_smoke", "runtime_dependencies",
        "qwen_download", "clip_download", "qwen_cache_verify", "clip_cache_verify", "yunet_prepare",
        "rapidocr_prepare", "model_initialize", "result", "cache_commit",
    )
    stages = result.get("stages", [])
    if ("T4" not in result.get("device", "") or result.get("models") != MODEL_REVISIONS
            or result.get("runtime") != expected or tuple(step.get("stage") for step in stages) != expected_stages
            or any(step.get("status") != "OK" or type(step.get("elapsed_seconds")) not in (int, float)
                   or step["elapsed_seconds"] < 0 for step in stages)):
        raise ValueError("Preflight result did not match pinned runtime, models or Volume receipt.")


def read_call_id(ticket):
    call_id = ticket.read_text(encoding="utf-8-sig").strip()
    if not re.fullmatch(r"fc-[A-Za-z0-9]+", call_id):
        raise ValueError("The ticket has no confirmed call ID. Reconcile it in the Dashboard.")
    return call_id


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
        call_id = read_call_id(ticket)
        call = sdk.FunctionCall.from_id(call_id)
    result = call.get(timeout=1000)
    save_and_validate(result, observed)


def main():
    import modal

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("start-once", "retrieve", "recover-hf03", "verify-hf03"))
    parser.add_argument("--root", type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.action == "recover-hf03":
            recover_hf03(args.root, modal)
        elif args.action == "verify-hf03":
            validate_observation(json.loads((args.root / f"{LEGACY_KEY}-observed.json").read_bytes()))
        else:
            collect(args.root, modal, start=args.action == "start-once")
    except Exception as exc:
        parser.exit(1, f"Diagnostic preflight not accepted ({safe_exception_chain(exc)}). "
                       "Inspect the saved ticket and observation.\n")
    print("Saved application PASS verified. Review Usage & Billing before G5-A.")


if __name__ == "__main__":
    main()
