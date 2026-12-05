import json
import os
import time
from collections import Counter
from pathlib import Path
from types import SimpleNamespace
from zipfile import ZipFile

import pytest

from product_classifier import modal_background, production_media
from product_classifier.modal_backend import ModalTransport
from product_classifier.modal_connection import scope_sha
from product_classifier.production import ProductionBackend, ProductionConfig
from product_classifier.remote import RemoteError
from tests.parity.test_modal_backend import FakeModal, FakeVolume
from tests.parity.test_production_backend import HOST, products
from verification.r03 import derived_recovery


@pytest.fixture
def background(tmp_path, monkeypatch):
    config = ProductionConfig("modal-owner", "fixture-run", True, "fixture-data", (HOST,), (0,), 120,
                              provider="modal", modal_app="pilot-v1", modal_environment="main")
    sdk = FakeModal(tmp_path, monkeypatch, config)
    sdk.volume.object_id = "vo-fixture"
    sdk.ledger.object_id = "di-fixture"
    sdk.volume.hydrate = sdk.ledger.hydrate = lambda: None
    sdk.FunctionCall.from_id = lambda call_id, **_: sdk.calls[call_id]
    cache = FakeVolume(sdk.cache)
    transport = ModalTransport(config.modal_app, config.modal_environment, sdk=sdk, client=object(),
                               binding={"workspace": "workspace-fixture", "scope_sha256": scope_sha(config),
                                        "function_id": sdk.object_id, "background_function_id": sdk.object_id,
                                        "volume_id": sdk.volume.object_id, "dict_id": sdk.ledger.object_id})
    transport.authorization_expires_at = time.time() + 3600
    monkeypatch.setattr(modal_background, "prepare_runtime", lambda *a, **kw: {"python": "fixture", "torch": "pin"})
    monkeypatch.setattr(modal_background, "load_runtime", sdk.engine.runtime)
    rows = products()
    rows += [dict(rows[-1], designs=f"https://{HOST}/transient"),
             dict(rows[-1], designs=f"https://{HOST}/denied")]
    fetch = production_media.ApprovedMedia.fetch
    downloads = Counter()

    def flaky(transport, url):
        name = url.rsplit("/", 1)[-1]
        downloads[name] += 1
        if name == "transient" and downloads[name] == 1:
            raise TimeoutError()
        if name == "denied":
            raise production_media.MediaResponseError("access_denied", "SIGNED_BODY_NOT_LOGGED")
        if name == "transient" and transport.hosts != {HOST}:
            raise AssertionError("Retry used a different media scope")
        return fetch(transport, url)

    monkeypatch.setattr(production_media.ApprovedMedia, "fetch", flaky)

    def execute(call, check=lambda: True):
        def verified_scope(digest):
            assert digest == scope_sha(config)
            return check()

        result = modal_background.execute_background(call.key, call.object_id, sdk.volume.root, sdk.volume,
                                                     sdk.cache, cache, sdk.ledger, config, verified_scope)
        call.completed = True
        return result

    return SimpleNamespace(backend=ProductionBackend(tmp_path / "local", config, transport=transport),
                           execute=execute, sdk=sdk, transport=transport, rows=rows, downloads=downloads)


def test_lost_ack_background_finishes_without_a_client_and_recovers_only_transient(background, tmp_path):
    b = background
    job = b.backend.prepare_rows(b.rows)
    b.sdk.lost = True
    with pytest.raises(RemoteError, match="could not be confirmed"):
        b.backend.submit()
    with pytest.raises(RemoteError):
        b.backend.submit()
    assert len(b.sdk.calls) == 1 and b.backend.status()["state"] == "SUBMITTING"
    call = next(iter(b.sdk.calls.values()))
    assert b.execute(call) == {"status": "OUTPUT_READY"}  # No client poll or Resume requested.
    parent = b.sdk.volume.root / job["job_id"]
    with ZipFile(parent / "background/initial.zip") as source:
        initial = json.loads(source.read("rows.json"))
    again = ProductionBackend(b.backend.root, b.backend.admin, transport=b.transport)
    assert again.poll()["state"] == "OUTPUT_READY"
    assert again.fetch_results()["result"]["recovered"] == 1
    final = again.results()
    assert [record["row_index"] for record in final] == list(range(6))
    assert final[:4] == initial[:4] and final[5] == initial[5]
    assert initial[4]["classification"] is None and final[4]["classification"] == "FIX"
    assert b.downloads == {"good": 3, "missing": 1, "transient": 2, "denied": 1}
    assert b.sdk.engine.model_configs == [(0,)]
    exports = json.loads((parent / "a1/exports.json").read_bytes())
    assert set(exports) == set(modal_background.EXPORT_NAMES)
    assert b.execute(call) == {"status": "OUTPUT_READY"} and len(b.sdk.engine.model_configs) == 1
    assert b.execute(SimpleNamespace(key=call.key, object_id="fc-other")) == {"status": "duplicate_blocked"}
    original_digest = (Path(again.root) / "result-a1.zip").read_bytes()
    result = derived_recovery.prepare(again.root, tmp_path / "historical")
    assert result["candidates"] == 2
    assert (Path(again.root) / "result-a1.zip").read_bytes() == original_digest


def test_verified_checkpoint_pause_and_resume_use_the_same_remote_input(background, monkeypatch):
    b = background
    job = b.backend.prepare_rows(b.rows)
    first = b.backend.submit(max_rows=2)
    b.execute(b.sdk.calls[first["modal_call_id"]])
    assert b.backend.poll()["state"] == "OUTPUT_READY"
    parent = b.backend.fetch_results()
    assert parent["state"] == "PARTIAL" and parent["result"]["processed"] == 2
    original = b.backend.results()
    frozen = b.sdk.volume.root / job["job_id"] / "background/input.json"
    before = frozen.read_bytes()
    second = b.backend.resume()
    b.backend.pause()
    b.execute(b.sdk.calls[second["modal_call_id"]])
    assert b.backend.poll()["state"] == "OUTPUT_READY"
    paused = b.backend.fetch_results()
    assert paused["result"]["stop_reason"] == "SAFE_PAUSE" and b.backend.results() == original
    assert len(b.sdk.calls) == 2 and b.sdk.engine.model_configs == [(0,)]
    third = b.backend.resume()
    b.execute(b.sdk.calls[third["modal_call_id"]])
    assert b.backend.poll()["state"] == "OUTPUT_READY"
    assert b.backend.fetch_results()["state"] == "COMPLETED"
    assert b.backend.results()[:2] == original and frozen.read_bytes() == before
    assert not (frozen.parent.parent / "a3/input.json").exists()
    assert len(b.sdk.engine.model_configs) == 2


def test_container_replacement_resumes_only_from_durable_rows(background, monkeypatch):
    b = background
    b.backend.prepare_rows(b.rows)
    job = b.backend.submit()
    call = b.sdk.calls[job["modal_call_id"]]
    commit = modal_background.Run.checkpoint
    interrupted = []

    def stop_after_commit(self, *args, **kwargs):
        commit(self, *args, **kwargs)
        if not interrupted and self.state["normal"]["processed"] == 1:
            interrupted.append(1)
            raise OSError("simulated container replacement after commit")

    monkeypatch.setattr(modal_background.Run, "checkpoint", stop_after_commit)
    monkeypatch.setattr(modal_background, "WINDOW_ROWS", 1)
    with pytest.raises(OSError, match="simulated container replacement"):
        b.execute(call)
    assert b.backend.poll()["background_progress"]["processed"] == 1
    b.execute(call)
    assert b.backend.poll()["state"] == "OUTPUT_READY"
    assert b.backend.fetch_results()["state"] == "COMPLETED"
    assert len(b.backend.results()) == 6 and len(b.sdk.calls) == 1


def test_authorization_ending_before_setup_preserves_empty_checkpoint(background):
    b = background
    b.backend.prepare_rows(b.rows)
    job = b.backend.submit()
    b.execute(b.sdk.calls[job["modal_call_id"]], check=lambda: False)
    b.backend.poll()
    partial = b.backend.fetch_results()
    assert partial["state"] == "PARTIAL" and partial["result"]["processed"] == 0
    assert partial["result"]["stop_reason"] == "AUTHORIZATION_ENDED"
    assert not b.sdk.engine.model_configs and not b.downloads


def test_pause_during_poll_and_resume_before_first_model_setup(background, monkeypatch):
    b = background
    b.backend.prepare_rows(b.rows)
    job = b.backend.submit()
    with b.backend._writer():  # A status poll holds the writer lease during provider RPCs.
        b.backend.pause()
    b.execute(b.sdk.calls[job["modal_call_id"]])
    b.backend.poll()
    paused = b.backend.fetch_results()
    assert paused["result"]["processed"] == 0
    assert paused["result"]["stop_reason"] == "SAFE_PAUSE"
    assert paused["result"]["runtime"] == {"initialized": False}

    def prepare_runtime(_, attempt, **kwargs):
        # The pinned worker validates resume_runtime before model setup.
        assert attempt.get("resume_runtime") is None
        return {"python": "fixture", "torch": "pin"}

    monkeypatch.setattr(modal_background, "prepare_runtime", prepare_runtime)
    second = b.backend.resume()
    b.execute(b.sdk.calls[second["modal_call_id"]])
    b.backend.poll()
    assert b.backend.fetch_results()["state"] == "COMPLETED"
    assert len(b.backend.results()) == 6 and len(b.sdk.engine.model_configs) == 1


def test_pause_after_initial_classification_can_resume_recovery(background, monkeypatch):
    b = background
    b.backend.prepare_rows(b.rows)
    job = b.backend.submit()
    checkpoint = modal_background.Run.checkpoint

    def pause_at_boundary(self, *args, **kwargs):
        checkpoint(self, *args, **kwargs)
        if self.state["normal"]["outcome"] == "COMPLETED" and self.job["attempt"] == 1:
            self.ledger.put(f"bg-pause:{self.key}", self.job["input_sha256"])
            self.last_control = 0

    monkeypatch.setattr(modal_background.Run, "checkpoint", pause_at_boundary)
    b.execute(b.sdk.calls[job["modal_call_id"]])
    b.backend.poll()
    paused = b.backend.fetch_results()
    assert paused["state"] == "PARTIAL" and paused["result"]["recovery_pending"]
    assert paused["result"]["processed"] == 6 and b.downloads["transient"] == 1
    initial = b.backend.results()
    again = b.backend.resume()
    b.execute(b.sdk.calls[again["modal_call_id"]])
    b.backend.poll()
    final = b.backend.fetch_results()
    assert final["state"] == "COMPLETED" and final["result"]["recovered"] == 1
    assert b.backend.results()[:4] == initial[:4]
    assert len(b.sdk.engine.model_configs) == 2  # One load per GPU call, including an explicit Resume.


def test_same_fixture_preserves_v2_results_with_one_call_instead_of_two(background, tmp_path):
    b = background
    rows = b.rows[:4]
    old_binding = {k: v for k, v in b.transport.binding.items() if k != "background_function_id"}
    legacy_transport = ModalTransport(b.backend.admin.modal_app, b.backend.admin.modal_environment,
                                      sdk=b.sdk, client=object(), binding=old_binding)
    legacy = ProductionBackend(tmp_path / "legacy-local", b.backend.admin, transport=legacy_transport)
    legacy.prepare_rows(rows)
    started = time.perf_counter()
    current = legacy.submit(max_rows=2)
    for _ in range(2):
        b.sdk.complete(current["modal_call_id"])
        legacy.poll()
        current = legacy.fetch_results()
        if current["state"] == "PARTIAL":
            current = legacy.resume()
    old_elapsed = time.perf_counter() - started
    assert current["state"] == "COMPLETED"
    assert len(b.sdk.engine.model_configs) == 2
    b.backend.prepare_rows(rows)
    started = time.perf_counter()
    new = b.backend.submit()
    b.execute(b.sdk.calls[new["modal_call_id"]])
    b.backend.poll()
    end = b.backend.fetch_results()
    new_elapsed = time.perf_counter() - started
    assert b.backend.results() == legacy.results()
    assert end["state"] == "COMPLETED" and len(b.sdk.calls) == 3 and len(b.sdk.engine.model_configs) == 3
    print(f"Offline control, 4 synthetic rows, 4 exact matches: "
          f"legacy 2 calls {old_elapsed:.3f}s; background 1 call {new_elapsed:.3f}s")


def test_known_worker_exception_is_terminal_but_transport_errors_remain_unknown(background):
    b = background
    b.backend.prepare_rows(b.rows)
    job = b.backend.submit()
    call = b.sdk.calls[job["modal_call_id"]]
    b.sdk.poll_error = True
    assert b.backend.poll()["state"] == "UNKNOWN"

    def exhausted(**_):
        raise RuntimeError("Background worker interrupted (ValueError)")

    call.get = exhausted
    assert b.backend.poll()["state"] == "FAILED"


def test_deterministic_validation_failure_publishes_failed_receipt_instead_of_retrying(background):
    b = background
    b.backend.prepare_rows(b.rows)
    job = b.backend.submit()
    call = b.sdk.calls[job["modal_call_id"]]
    attempt = b.sdk.volume.root / call.key / "attempt.json"
    stored = json.loads(attempt.read_bytes())
    stored["bundle_sha256"] = "0" * 64  # Worker fingerprint mismatch: ValueError at validation.
    attempt.write_bytes(json.dumps(stored).encode())
    assert b.execute(call) == {"status": "FAILED", "error_type": "ValueError"}  # Returns, so no provider retry.
    assert b.sdk.ledger.get(f"run:{call.key}")["state"] == "FAILED"
    assert b.backend.poll()["state"] == "FAILED"
