import base64
import json
import runpy
import subprocess
import sys
from dataclasses import replace
from pathlib import Path
from shutil import copyfile
from unittest.mock import Mock
from zipfile import ZipFile

import pytest

from product_classifier import production_worker
from product_classifier.io import prepare_export_rows
from product_classifier.production import ProductionBackend, ProductionConfig, _worker_files
from product_classifier.production_artifacts import SQLITE
from product_classifier.remote import RemoteError
from product_classifier.remote_artifacts import RESULT_FILE, json_bytes, sha256
from product_classifier.runtime_v2 import Runtime
from tests.parity.test_engine_v2 import helpers, model, verdict
from tests.parity.test_remote_backend import staged_script
from verification.c07 import fixture, smoke

ADMIN = ProductionConfig("fixture-owner", "fixture-run", True, "fixture-data")


class OfflineKaggle:
    def __init__(self, folder, monkeypatch):
        self.folder = folder
        self.monkeypatch = monkeypatch
        self.calls = []
        self.payloads = []
        self.inferences = []
        self.runtime = {"packages": {"fixture": "1"}, "python": "fixture", "cuda": "fixture", "torch": "fixture"}
        monkeypatch.setattr(production_worker, "prepare_runtime", lambda *_: self.runtime)
        monkeypatch.setattr(production_worker, "ClassificationEngine", self.engine)

    def engine(self, *args, **kwargs):
        from product_classifier.engine_v2 import ClassificationEngine

        def generate(_, context, **_kwargs):
            self.inferences.append(context)
            return verdict("PER", evidence=("personal_text",)) if "personal-text print" in context else verdict()

        def runtime(config):
            assert config.qwen_devices == (0,)
            return Runtime((model(generate),), helpers(), (0,))

        assert "runtime_factory" not in kwargs  # C07 wire entry invokes the real default path.
        return ClassificationEngine(*args, **kwargs, runtime_factory=runtime)

    def __call__(self, *args):
        self.calls.append(args)
        if args[:2] == ("kernels", "push"):
            metadata, payload = staged_script(args[args.index("-p") + 1])
            assert metadata["is_private"] is True and metadata["dataset_sources"] == []
            assert metadata["enable_gpu"] is True and metadata["machine_shape"] == "NvidiaTeslaT4"
            assert payload["job"]["verification_kind"] == fixture.KIND
            assert ADMIN.written_approval not in str(payload) and ADMIN.data_approval not in str(payload)
            self.payloads.append(payload)
            self.ref = metadata["id"] + "/1"
            work = self.folder / str(len(self.payloads))
            work.mkdir()
            self.output = work / RESULT_FILE
            for name, source in payload["files"].items():
                path = work / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(source.encode("utf-8"))
            assert payload["files"]["c07_c05_worker.py"] == _worker_files()["c05_worker.py"]
            with self.monkeypatch.context() as remote:
                remote.setitem(sys.modules, "c07_c05_worker", production_worker)
                remote.setitem(sys.modules, "c07_fixture", fixture)
                worker = runpy.run_path(str(work / "c05_worker.py"))
            worker["run"](work, self.output, payload["job"], payload["input"].encode(),
                          base64.b64decode(payload["checkpoint"], validate=True))
            return "Kernel version 1 successfully pushed."
        assert args[2] == self.ref
        if args[:2] == ("kernels", "status"):
            return f'{self.ref} has status "KernelWorkerStatus.COMPLETE"'
        assert args[:2] == ("kernels", "output")
        copyfile(self.output, Path(args[args.index("-p") + 1]) / RESULT_FILE)
        return ""


def test_c07_two_attempts_through_c05_worker_and_five_exports(tmp_path, monkeypatch):
    cli = OfflineKaggle(tmp_path, monkeypatch)
    root = tmp_path / "job"
    backend = smoke.C07Backend(root, ADMIN, cli=cli)
    prepared = backend.prepare()
    assert prepared["row_count"] == 6 and prepared["attempt"] == 0
    assert not cli.calls
    assert backend.submit()["state"] == "QUEUED"
    assert backend.poll()["state"] == "OUTPUT_READY"
    partial = backend.fetch_results()
    assert partial["state"] == "PARTIAL" and (partial["result"]["processed"], partial["result"]["pending"]) == (2, 4)
    assert len(cli.inferences) == 2
    prior = backend.results()
    with pytest.raises(RemoteError, match="completed second attempt"):
        backend.verify()

    reopened = smoke.C07Backend(root, ADMIN, cli=cli)
    first_archive = root / "result-a1.zip"
    intact = first_archive.read_bytes()
    with ZipFile(first_archive) as archive:
        modified = {name: archive.read(name) for name in archive.namelist()}
    modified[SQLITE] += b"tampered"
    with ZipFile(first_archive, "w") as archive:
        for name, data in modified.items():
            archive.writestr(name, data)
    with pytest.raises(RemoteError, match="Artifact is missing or inconsistent"):
        reopened.resume()
    assert len(cli.payloads) == 1
    first_archive.write_bytes(intact)

    resumed = reopened.resume()
    assert resumed["remote_ref"] != partial["remote_ref"]
    assert len(cli.inferences) == 6  # Five valid rows and one extra artwork.
    assert all("graphic print 001" not in context and "personal-text print 002" not in context
               for context in cli.inferences[2:])
    assert cli.payloads[0]["input"] == cli.payloads[1]["input"]
    assert cli.payloads[0]["files"] == cli.payloads[1]["files"]
    assert sha256(base64.b64decode(cli.payloads[1]["checkpoint"])) == partial["result"]["checkpoint_sha256"]
    assert reopened.poll()["state"] == "OUTPUT_READY"
    assert reopened.fetch_results()["state"] == "COMPLETED"
    records = reopened.results()
    assert [row["row_index"] for row in records] == list(range(6)) and records[:2] == prior
    assert records[4]["source_used"] == "thumbnail" and records[5]["classification"] is None

    result = reopened.verify()
    first, last = result["attempts"]
    assert first["engine_job_id"] == last["engine_job_id"]
    assert last["parent_checkpoint_sha256"] == first["checkpoint_sha256"]
    assert last["processed"] == 6 and last["pending"] == 0 and sum(last["counts"].values()) == 6
    assert result["committed_prefix_preserved"] is True
    assert result["remaining_checks"] == ["production_https_media", "ui_to_remote"]
    assert {name: entry["rows"] for name, entry in result["exports"].items()} == {
        "Personalized.csv": 1, "Fixed.csv": 4, "Failed.csv": 1, "Combined.csv": 6, "Combined.xlsx": 6,
    }
    assert json.loads((root / "verification.json").read_bytes()) == result
    with pytest.raises(RemoteError, match="permits two attempts"):
        reopened.resume()

    exports = reopened.export(root / "exports")
    exports.files["combined_csv"].write_bytes(b"wrong")
    with pytest.raises(ValueError, match="Combined.csv"):
        smoke.check_exports(exports.files, prepare_export_rows(smoke.manifest()["rows"], records))


@pytest.mark.parametrize("change", [{"provider_permitted": False}, {"data_approval": ""}, {"written_approval": ""}])
def test_c07_requires_real_external_approval_fields_before_provider_calls(tmp_path, change):
    cli = Mock()
    backend = smoke.C07Backend(tmp_path / "job", replace(ADMIN, **change), cli=cli)
    backend.prepare()
    with pytest.raises(PermissionError, match="confirmed provider permission"):
        backend.submit()
    cli.assert_not_called()


def test_c07_rejects_altered_input_and_bundle_even_if_local_job_hash_is_updated(tmp_path):
    cli = Mock()
    backend = smoke.C07Backend(tmp_path / "job", ADMIN, cli=cli)
    job = backend.prepare()
    path = backend.root / "input.json"
    original = path.read_bytes()
    changed = json.loads(original)
    changed["rows"][0]["title"] = "extra data"
    path.write_bytes(json_bytes(changed))
    backend._save(dict(job, input_sha256=sha256(path.read_bytes())))
    with pytest.raises(RemoteError, match="differs from the reviewed C07 fixture"):
        backend.submit()
    path.write_bytes(original)
    bundle = backend.root / "bundle.json"
    files = json.loads(bundle.read_bytes())
    files["c07_media.json"] += " "
    bundle.write_bytes(json_bytes(files))
    backend._save(dict(job, bundle_sha256=sha256(bundle.read_bytes())))
    with pytest.raises(RemoteError, match="differs from its reviewed worker and media bundle"):
        backend.submit()
    cli.assert_not_called()


def test_c07_worker_checks_fixture_bytes_before_loading_models(tmp_path, monkeypatch):
    data = smoke.manifest()
    files = smoke.source_bundle(data)
    for name in ("c07_manifest.json", "c07_media.json"):
        (tmp_path / name).write_bytes(files[name].encode())
    worker = Mock()
    monkeypatch.setitem(sys.modules, "c07_c05_worker", worker)
    monkeypatch.setitem(sys.modules, "c07_fixture", fixture)
    run = runpy.run_path(str(smoke.ROOT / "worker.py"))["run"]
    job = smoke.C07Backend(tmp_path / "job", ADMIN).prepare()
    job.update(attempt=1, max_rows=2)
    media = json.loads(files["c07_media.json"])
    media[next(iter(media))] = base64.b64encode(b"arbitrary local image").decode()
    (tmp_path / "c07_media.json").write_bytes(json_bytes(media))
    with pytest.raises(ValueError, match="reviewed SHA-256 manifest"):
        run(tmp_path, tmp_path / RESULT_FILE, job, fixture.snapshot(data), b"")
    with pytest.raises(ValueError, match="frozen six products"):
        run(tmp_path, tmp_path / RESULT_FILE, job, b"{}", b"")
    worker.run.assert_not_called()


def test_c07_bundle_imports_standalone(tmp_path):
    for name, source in smoke.source_bundle(smoke.manifest()).items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(source.encode("utf-8"))
    subprocess.run([sys.executable, "-E", "-c", "import c05_worker; assert callable(c05_worker.run)"],
                   cwd=tmp_path, check=True, capture_output=True)


def test_c07_does_not_open_a_path_through_production(tmp_path):
    backend = smoke.C07Backend(tmp_path / "job", ADMIN)
    backend.prepare()
    ordinary = ProductionBackend(backend.root, replace(ADMIN, media_hosts=("approved.example.test",)))
    with pytest.raises(RemoteError, match="does not belong to the production"):
        ordinary.status()
    with pytest.raises(ValueError, match="unapproved media URL"):
        ordinary.prepare_rows(smoke.manifest()["rows"])
    with pytest.raises(ValueError, match="frozen six-product fixture"):
        backend.prepare_rows(smoke.manifest()["rows"])
    with pytest.raises(ValueError, match="empty media allowlist"):
        smoke.C07Backend(tmp_path / "other", ordinary.admin).prepare()
