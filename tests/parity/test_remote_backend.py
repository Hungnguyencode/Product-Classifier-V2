import ast
import base64
import json
import shutil
import sys
import zlib
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
from zipfile import ZipFile

import pytest

from product_classifier.classifier import failed_result
from product_classifier.remote import KaggleBackend, RemoteError, prepare_synthetic, prepare_verification
from product_classifier.remote_artifacts import RESULT_FILE, sha256, write_result
from verification.c03 import worker
from verification.g1b.verify import snapshot_fetch

APPROVED = {"approval": "PO-synthetic-fixture", "provider_permitted": True}


def staged_script(folder):
    root = Path(folder)
    meta = json.loads((root / "kernel-metadata.json").read_bytes())
    tree = ast.parse((root / meta["code_file"]).read_text(encoding="utf-8"))
    packed = next(node.args[0].value for node in ast.walk(tree)
                  if isinstance(node, ast.Call) and getattr(node.func, "attr", None) == "b64decode")
    return meta, json.loads(zlib.decompress(base64.b64decode(packed)))


def stub_runtime(monkeypatch, calls):
    monkeypatch.setitem(sys.modules, "g1b_kit.verify", SimpleNamespace(snapshot_fetch=snapshot_fetch))

    def runtime(work, config, report, models, job):
        report.update(platform={"python": "fixture"}, packages={"pillow": "fixture"})
        models["models"] = {"fixture": {"initialized": True}}

        def classify(row, media):
            calls.append(row["title"])
            if not media["artworks"]:
                return failed_result("Missing synthetic media", media["errors"])
            return {"status": "classified", "classification": "fixed", "confidence": 0.9,
                    "review_required": bool(media["errors"]), "details": []}

        classifier = SimpleNamespace(config=config, image_cache={}, combine_row=classify)
        cuda = SimpleNamespace(synchronize=Mock(), max_memory_allocated=Mock(return_value=10))
        return classifier, None, cuda

    monkeypatch.setattr(worker, "load_runtime", runtime)


class FakeKaggle:
    def __init__(self, root):
        self.root = root
        self.calls = []
        self.metadata = []
        self.payloads = []
        self.status = "COMPLETE"
        self.output = None

    def __call__(self, *args):
        self.calls.append(args)
        assert args[0] == "kernels"
        if args[1] == "push":
            meta, payload = staged_script(args[args.index("-p") + 1])
            self.metadata.append(meta)
            self.payloads.append(payload)
            assert meta["is_private"] is True and meta["machine_shape"] == "NvidiaTeslaT4"
            assert args[args.index("--accelerator") + 1] == "NvidiaTeslaT4"
            job = payload["job"]
            if job["scope"] == "synthetic":
                attempt_dir = self.root / f"worker-{job['attempt']}"
                attempt_dir.mkdir()
                self.output = attempt_dir / RESULT_FILE
                worker.run_synthetic(attempt_dir, self.output, job, payload["input"].encode(),
                                     payload["checkpoint"].encode())
            return "Kernel version 1 successfully pushed."
        if args[1] == "status":
            return f'{args[2]} has status "KernelWorkerStatus.{self.status}"'
        assert args[1] == "output" and args[-2:] == ("--file-pattern", r"^c03-result\.zip$")
        shutil.copyfile(self.output, Path(args[args.index("-p") + 1]) / RESULT_FILE)
        return ""


def test_clean_stop_resume_and_result_reconciliation(tmp_path, monkeypatch):
    classified = []
    stub_runtime(monkeypatch, classified)
    root = tmp_path / "job"
    prepare_synthetic(root, "owner")
    cli = FakeKaggle(tmp_path)
    backend = KaggleBackend(root, cli=cli)
    assert backend.poll()["state"] == "PREPARED"
    with pytest.raises(RemoteError, match="permission"):
        backend.submit(approval="PO-ref", provider_permitted=False, max_rows=10)
    assert not cli.calls
    assert backend.submit(**APPROVED, max_rows=10)["state"] == "QUEUED"
    assert cli.metadata[0]["dataset_sources"] == []
    assert "EMBEDDED_CSV" not in cli.payloads[0]["files"]["reference.txt"]

    cli.status = "RUNNING"
    assert backend.poll()["state"] == "RUNNING"
    cli.status = "QUEUED"  # A stale observation cannot regress a running attempt.
    assert backend.poll()["state"] == "RUNNING"
    cli.status = "NEW_UNKNOWN_ENUM"
    assert backend.poll()["last_known_state"] == "RUNNING"
    cli.status = "COMPLETE"
    assert backend.poll()["state"] == "OUTPUT_READY"
    partial = backend.fetch_results()
    assert partial["state"] == "PARTIAL"
    assert (partial["result"]["processed"], partial["result"]["pending"]) == (10, 14)
    assert len(classified) == 10
    with ZipFile(partial["result"]["archive"]) as archive:
        checkpoint = archive.read("checkpoint.jsonl")
    call_count = len(cli.calls)
    assert backend.fetch_results() == partial and len(cli.calls) == call_count

    second = backend.resume(**APPROVED)
    assert second["attempt"] == 2 and second["remote_ref"] != partial["remote_ref"]
    assert cli.payloads[1]["checkpoint"].encode() == checkpoint
    assert cli.payloads[1]["input"] == cli.payloads[0]["input"]
    assert backend.poll()["state"] == "OUTPUT_READY"
    completed = backend.fetch_results()
    assert completed["state"] == "COMPLETED"
    assert sum(completed["result"]["counts"].values()) == len(set(classified)) == len(classified) == 24
    assert completed["result"]["rows_this_attempt"] == 14
    with ZipFile(completed["result"]["archive"]) as archive:
        assert archive.read("checkpoint.jsonl").startswith(checkpoint)
        results = json.loads(archive.read("rows.json"))
    assert [row["row_index"] for row in results] == list(range(24))
    assert any(row["status"] == "failed" and row["classification"] is None for row in results)
    assert cli.calls[-1][2] == second["remote_ref"] + "/1"


def test_ambiguous_push_does_not_duplicate_attempt(tmp_path):
    root = tmp_path / "job"
    prepare_synthetic(root, "owner")
    cli = Mock(side_effect=RemoteError("network unavailable"))
    backend = KaggleBackend(root, cli=cli)
    with pytest.raises(RemoteError):
        backend.submit(**APPROVED)
    snapshot = backend.status()
    assert snapshot["state"] == "SUBMITTING" and snapshot["attempt"] == 1
    with pytest.raises(RemoteError, match="already"):
        backend.submit(**APPROVED)
    assert cli.call_count == 1
    assert backend.poll()["state"] == "UNKNOWN"
    assert backend.status() == snapshot


def test_wrong_attempt_or_unexpected_members_do_not_publish(tmp_path, monkeypatch):
    stub_runtime(monkeypatch, [])
    root = tmp_path / "job"
    prepare_synthetic(root, "owner")
    cli = FakeKaggle(tmp_path)
    backend = KaggleBackend(root, cli=cli)
    current = backend.submit(**APPROVED, max_rows=2)
    backend.poll()
    artifact = cli.output
    write_result(artifact, dict(current, attempt=7), "FAILED")
    with pytest.raises(RemoteError, match="inconsistent"):
        backend.fetch_results()
    write_result(artifact, current, "FAILED")
    with ZipFile(artifact, "a") as archive:
        archive.writestr("../unwanted.txt", "fixture")
    with pytest.raises(RemoteError, match="inconsistent"):
        backend.fetch_results()
    assert backend.status()["state"] == "OUTPUT_READY"
    assert not (root / "result-a1.zip").exists()


def test_tampered_local_bundle_blocks_push(tmp_path):
    root = tmp_path / "job"
    prepare_synthetic(root, "owner")
    (root / "bundle.json").write_bytes(b"other")
    cli = Mock()
    with pytest.raises(RemoteError, match="source bundle changed"):
        KaggleBackend(root, cli=cli).submit(**APPROVED)
    cli.assert_not_called()


def test_authorized_verification_attaches_references_and_uses_g1b(tmp_path, monkeypatch):
    mount = tmp_path / "input" / "private-dataset"
    mount.mkdir(parents=True)
    content = b'{"scope":"authorized","approval_id":"fixture"}'
    (mount / "snapshot.json").write_bytes(content)
    root = tmp_path / "job"
    prepare_verification(root, "owner", "owner/private-dataset", "snapshot.json",
                         sha256(content), 24, "DATA-REF")
    cli = FakeKaggle(tmp_path)
    backend = KaggleBackend(root, cli=cli)
    backend.submit(**APPROVED)
    payload = cli.payloads[0]
    assert cli.metadata[0]["dataset_sources"] == ["owner/private-dataset"]
    assert payload["input"] == payload["checkpoint"] == ""
    assert "fixture" not in payload["job"]["manifest_path"]

    def g1b(work, archive, *, authorized_manifest, authorization_id):
        assert authorized_manifest == mount / "snapshot.json" and authorization_id == "DATA-REF"
        rows = [{"row_index": i, "differences": []} for i in range(24)]
        with ZipFile(archive, "w") as output:
            output.writestr("verification.json", json.dumps(
                {"run_status": "completed", "scope": "authorized", "row_count": 24, "rows": rows, "differing_rows": 0}
            ))

    monkeypatch.setitem(sys.modules, "g1b_kit.verify", SimpleNamespace(run=g1b))
    cli.output = tmp_path / RESULT_FILE
    worker.run_verification(tmp_path, cli.output, payload["job"], input_root=mount.parent)
    backend.poll()
    assert backend.fetch_results()["state"] == "COMPLETED"
    (mount / "snapshot.json").write_text("modified", encoding="utf-8")
    with pytest.raises(ValueError, match="manifest changed"):
        worker.run_verification(tmp_path, cli.output, payload["job"], input_root=mount.parent)
