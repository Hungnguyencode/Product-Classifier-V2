import json
import pickle
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

from product_classifier.modal_response import validate_json_values
from product_classifier.modal_worker import STAGES, preflight_runtime_values
from product_classifier.production_worker import PACKAGES
from product_classifier.runtime_v2 import MODEL_REVISIONS
from verification.r03.modal_preflight import decode_hf03, recover_hf03, safe_exception_chain, save_and_validate


def observation():
    return {
        "status": "PASS", "device": "Tesla T4", "models": MODEL_REVISIONS,
        "runtime": {"python": "3.13.16", "torch": "2.11.0+cu130", "cuda": "13.0", "packages": PACKAGES},
        "stages": [{"stage": stage, "status": "OK", "elapsed_seconds": 0.0}
                   for stage in STAGES if stage != "preflight"],
    }


@pytest.fixture
def legacy_pickle(monkeypatch):
    package = ModuleType("torch")
    torch_version = ModuleType("torch.torch_version")
    package.torch_version = torch_version
    torch_version.TorchVersion = type("TorchVersion", (str,), {"__module__": "torch.torch_version"})
    monkeypatch.setitem(sys.modules, "torch", package)
    monkeypatch.setitem(sys.modules, "torch.torch_version", torch_version)
    legacy = observation()
    legacy["runtime"]["torch"] = torch_version.TorchVersion("2.11.0+cu130")
    data = pickle.dumps(legacy)
    monkeypatch.setitem(sys.modules, "torch", None)
    monkeypatch.setitem(sys.modules, "torch.torch_version", None)
    return data


def test_legacy_recovery_decodes_only_known_alias(legacy_pickle):
    with pytest.raises(ModuleNotFoundError):
        pickle.loads(legacy_pickle)
    assert decode_hf03(legacy_pickle) == observation()
    assert type(decode_hf03(legacy_pickle)["runtime"]["torch"]) is str
    with pytest.raises(pickle.UnpicklingError, match="Unexpected global"):
        decode_hf03(pickle.dumps(Path("private.txt")))


def test_completed_call_recovery_uses_pinned_sdk_decoder(legacy_pickle, tmp_path):
    pytest.importorskip("modal")
    from modal._utils.function_utils import _process_result
    from modal_proto import api_pb2

    response = api_pb2.GenericResult(status=api_pb2.GenericResult.GENERIC_STATUS_SUCCESS, data=legacy_pickle)

    def get(*, timeout):
        assert timeout == 0
        # Inline ready payloads resolve without I/O. The parity suite disables sockets.
        pending = _process_result(response, api_pb2.DATA_FORMAT_PICKLE, None)
        try:
            with pytest.raises(StopIteration) as completed:
                pending.send(None)
            return completed.value.value
        finally:
            pending.close()

    ids = []

    def from_id(call_id):
        ids.append(call_id)
        return SimpleNamespace(get=get)

    (tmp_path / "preflight-hf03-call.txt").write_text("fc-test\n", encoding="ascii")
    recover_hf03(tmp_path, SimpleNamespace(FunctionCall=SimpleNamespace(from_id=from_id)))
    assert ids == ["fc-test"]
    assert json.loads((tmp_path / "preflight-hf03-observed.json").read_bytes()) == observation()


@pytest.mark.parametrize("bad", [Path("private.txt"), type("StringSubclass", (str,), {})("unexpected"),
                                float("nan"), (1, 2), {"ok": {1: "bad key"}}])
def test_non_primitive_nested_response_is_rejected(bad):
    validate_json_values(observation())
    with pytest.raises(ValueError, match="JSON primitive"):
        validate_json_values({"stages": [{"diagnostic": bad}]})


def test_incomplete_diagnostics_are_saved_and_not_accepted(tmp_path):
    evidence = observation()
    evidence["stages"][9]["status"] = "FAILED"
    destination = tmp_path / "observed.json"
    with pytest.raises(ValueError, match="did not match"):
        save_and_validate(evidence, destination)
    assert json.loads(destination.read_bytes()) == evidence


def test_exception_chain_is_redacted():
    failure = ValueError("private https://secret.invalid/?token=123")
    failure.__cause__ = ModuleNotFoundError("another token", name="torch")
    assert safe_exception_chain(failure) == "ValueError -> ModuleNotFoundError [missing module: torch]"


def test_runtime_publishes_plain_version_only_after_value_matches():
    version_type = type("TorchVersion", (str,), {})
    runtime = preflight_runtime_values({"torch": version_type("2.11.0+cu130"), "cuda": "13.0"})
    assert type(runtime["torch"]) is str
    validate_json_values(runtime)
    with pytest.raises(ValueError, match="differs"):
        preflight_runtime_values({"torch": version_type("2.12.0+cu130")})
