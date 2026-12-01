import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from product_classifier import modal_worker, production_worker
from product_classifier.io import prepare_export_rows
from product_classifier.modal_backend import ModalTransport
from product_classifier.production import ProductionBackend, ProductionConfig
from product_classifier.remote import RemoteError
from product_classifier.remote_artifacts import sha256
from product_classifier.ui_backend import AdminRemoteConfig, C05ProductionEngineAdapter
from tests.parity.test_production_backend import HOST, OfflineKaggle, products, write_input
from verification.c07.smoke import check_exports
from verification.r03.modal_acceptance import reconcile
from verification.r03.modal_preflight import KEY, collect, save_and_validate


class Deadline(Exception):
    pass


class FakeVolume:
    def __init__(self, root):
        self.root = root
        self.commits = 0
        self.reloads = 0
        self.fetch_error = False

    def batch_upload(self, *, force):
        assert not force
        volume = self

        class Batch:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                volume.commit()

            def put_file(self, data, path):
                target = volume.root / path.lstrip("/")
                target.parent.mkdir(parents=True, exist_ok=True)
                with target.open("xb") as stream:
                    stream.write(data.read())

        return Batch()

    def reload(self):
        self.reloads += 1

    def commit(self):
        self.commits += 1

    def read_file(self, path):
        if self.fetch_error and path.endswith("result.zip"):
            raise OSError("fixture-secret-token")
        yield (self.root / path.lstrip("/")).read_bytes()


class FakeLedger(dict):
    def put(self, key, value, *, skip_if_exists=False):
        if skip_if_exists and key in self:
            return False
        self[key] = value
        return True


class FakeModal:
    object_id = "fu-reviewed"
    exception = SimpleNamespace(FunctionTimeoutError=Deadline, TimeoutError=TimeoutError)

    def __init__(self, tmp_path, monkeypatch, config):
        self.config = config
        self.volume = FakeVolume(tmp_path / "volume")
        self.cache = tmp_path / "cache"
        self.ledger = FakeLedger()
        self.calls = {}
        self.lost = False
        self.poll_error = False
        self.Function = SimpleNamespace(from_name=lambda *a, **kw: self)
        self.Volume = SimpleNamespace(from_name=lambda *a, **kw: self.volume)
        self.Dict = SimpleNamespace(from_name=lambda *a, **kw: self.ledger)
        self.FunctionCall = SimpleNamespace(from_id=lambda call_id: self.calls[call_id])
        self.engine = OfflineKaggle(tmp_path, monkeypatch)
        monkeypatch.setattr(production_worker, "prepare_runtime", lambda *a, **kw: {"pinned": True})
        run = production_worker.run
        monkeypatch.setattr(production_worker, "run",
                            lambda *a, **kw: run(*a, **kw, runtime_factory=self.engine.runtime))

    def hydrate(self):
        pass

    def spawn(self, key):
        call = SimpleNamespace(object_id=f"fc-{len(self.calls) + 1}", completed=False, key=key)

        def get(*, timeout):
            assert timeout == 0
            if self.poll_error:
                raise OSError("fixture-secret-token")
            if not call.completed:
                raise TimeoutError()
            return {}

        call.get = get
        self.calls[call.object_id] = call
        if self.lost:
            raise OSError("fixture-secret-token")
        return call

    def complete(self, call_id):
        call = self.calls[call_id]
        result = modal_worker.execute(call.key, call_id, self.volume.root, self.volume, self.cache,
                                      self.ledger, self.config)
        call.completed = True
        return result


@pytest.fixture
def modal_job(tmp_path, monkeypatch):
    config = ProductionConfig("modal-owner", "confirmed-run", True, "confirmed-data", (HOST,), (0,), 120,
                              provider="modal", modal_app="pilot-v1", modal_environment="main")
    sdk = FakeModal(tmp_path, monkeypatch, config)
    monkeypatch.setattr(ModalTransport, "sdk", property(lambda self: sdk))
    monkeypatch.setattr(ModalTransport, "require_client", lambda self: None)
    adapter = C05ProductionEngineAdapter(tmp_path / "jobs", config,
                                         cli=lambda *a: pytest.fail("Called Kaggle with Modal selected"))
    return adapter, config, sdk


def test_modal_lost_response_restart_resume_artifact_retry_and_exports(modal_job, tmp_path):
    adapter, config, sdk = modal_job
    source = products()
    sdk.lost = True
    with pytest.raises(RemoteError, match="could not be confirmed") as err:
        adapter.start(source, max_rows=2)
    assert "fixture-secret-token" not in str(err.value) and err.value.__suppress_context__
    job = adapter.discover_jobs()[0]["job_id"]
    restart = C05ProductionEngineAdapter(adapter.jobs_root, config)
    assert restart.status(job)["state"] == "UNKNOWN"
    with pytest.raises(RuntimeError, match="Duplicate submission blocked"):
        restart.start(source, max_rows=2)
    root = restart.get_job_dir(job)
    persisted = json.loads((root / "job.json").read_bytes())
    assert persisted["provider"] == "modal" and persisted["modal_call_id"] is None
    with pytest.raises(RemoteError):
        ModalTransport(config.modal_app, config.modal_environment).submit_attempt(persisted, b"", b"")
    assert len(sdk.calls) == 1
    assert sdk.complete("fc-1") == {"status": "OUTPUT_READY"}
    assert sdk.complete("fc-1") == {"status": "duplicate_blocked"}
    sdk.ledger.pop(f"run:{sdk.calls['fc-1'].key}")  # Recover via the durable Volume receipt.
    sdk.volume.fetch_error = True
    snap = restart.status(job)
    assert snap["state"] == "UNKNOWN" and snap["last_known_state"] == "OUTPUT_READY"
    assert "fixture-secret-token" not in str(snap)
    assert not (root / "result-a1.zip").exists()
    sdk.volume.fetch_error = False
    snap = restart.status(job)
    assert (snap["state"], snap["processed"], snap["pending"], snap["remote_ref"]) == ("INTERRUPTED", 2, 2, "fc-1")
    prior = restart.results(job)
    sdk.lost = False
    assert restart.resume(job) == job
    assert restart.status(job)["remote_state"] == "QUEUED"
    sdk.poll_error = True
    assert restart.status(job)["state"] == "UNKNOWN"
    sdk.poll_error = False
    assert sdk.complete("fc-2") == {"status": "OUTPUT_READY"}
    result = sdk.volume.root / sdk.calls["fc-2"].key / "result.zip"
    good = result.read_bytes()
    result.write_bytes(good + b"invalid")
    assert restart.status(job)["state"] == "UNKNOWN" and not (root / "result-a2.zip").exists()
    result.write_bytes(good)
    snap = restart.status(job)
    assert (snap["state"], snap["processed"], snap["pending"]) == ("COMPLETED", 4, 0)
    rows = restart.results(job)
    assert rows[:2] == prior and [row["row_index"] for row in rows] == list(range(4))
    assert rows[-1]["classification"] is None and len(sdk.calls) == 2 and sdk.engine.model_configs == [(0,), (0,)]
    exports = ProductionBackend(root, config).export(tmp_path / "exports")
    assert len(check_exports(exports.files, prepare_export_rows(source, rows))) == 5
    assert sdk.volume.commits >= 8 and sdk.volume.reloads >= 3


def test_provider_selection_and_legacy_binding(modal_job, tmp_path, monkeypatch):
    _, config, _ = modal_job
    path = tmp_path / "admin.json"
    path.write_text(json.dumps(dict(config.__dict__, data_approval="", auto_resume=True)))
    monkeypatch.setenv("PC_ADMIN_DATA_APPROVAL", "kaggle-approval")
    admin = AdminRemoteConfig.load(path)
    assert admin.provider == "modal" and not admin.auto_resume and not admin.is_authorized()
    assert admin.to_production_config() is None
    assert "confirmed-run" not in str(admin.public_summary())
    path.write_text(json.dumps(config.__dict__))
    assert AdminRemoteConfig.load(path).to_production_config() == config
    kaggle = ProductionConfig("fixture-owner", "run", True, "data", (HOST,))
    backend = ProductionBackend(tmp_path / "old", kaggle)
    job = backend.prepare_rows(products())
    job.pop("provider")
    backend._save(job)
    assert backend._authorize()["job_id"] == job["job_id"]
    with pytest.raises(PermissionError):
        ProductionBackend(backend.root, config).poll()


def test_modal_bad_parent_checkpoint_does_not_run(modal_job):
    adapter, _, sdk = modal_job
    job = adapter.start(products(), max_rows=2)
    sdk.complete("fc-1")
    assert adapter.status(job)["state"] == "INTERRUPTED"
    adapter.resume(job)
    folder = sdk.volume.root / sdk.calls["fc-2"].key
    (folder / "resume.sqlite3").write_bytes(b"bad")
    assert sdk.complete("fc-2") == {"status": "OUTPUT_READY"}
    assert adapter.status(job)["remote_state"] == "FAILED"
    assert sdk.engine.model_configs == [(0,)]
    backend = ProductionBackend(adapter.get_job_dir(job), adapter.production_config)
    assert backend.status()["result"]["error_type"] == "ValueError"


@pytest.mark.parametrize("selected", [False, True])
def test_modal_g5a_receipts_and_downloads(modal_job, tmp_path, selected):
    from product_classifier.input_selection import select_products

    _, config, sdk = modal_job
    work = tmp_path / "ui"
    adapter = C05ProductionEngineAdapter(work / "c05_jobs", config)
    per, fix = (f"https://{HOST}/{suffix}" for suffix in ("per", "fix"))
    rows = products()
    rows[0].update(designs=per)
    rows[1].update(designs=fix)
    rows[2].update(designs=f"{per}|{fix}")
    rows[3].update(designs="", thumbnail=fix)
    csv, xlsx = (write_input(tmp_path, kind, rows) for kind in ("csv", "xlsx"))
    admin, receipt = tmp_path / "admin.json", tmp_path / "first.json"
    admin.write_text(json.dumps(config.__dict__), encoding="utf-8")
    request = {"start_row": 2, "end_row": 4} if selected else None
    if selected:
        loaded = select_products(xlsx, request)
        rows = loaded.rows
    job = adapter.start(rows, max_rows=2, selection=loaded.selection if selected else None)
    sdk.complete("fc-1")
    assert adapter.status(job)["state"] == "INTERRUPTED"
    reconcile(work, job, admin, receipt, csv, xlsx, None, selection_request=request)
    reopened = C05ProductionEngineAdapter(adapter.jobs_root, config)
    reopened.resume(job)
    sdk.complete("fc-2")
    assert reopened.status(job)["state"] == "COMPLETED"
    downloads = tmp_path / "downloads"
    ProductionBackend(reopened.get_job_dir(job), config).export(downloads)
    reconcile(work, job, admin, receipt, csv, xlsx, downloads, selection_request=request)
    from product_classifier.ui_backend import build_managed_modal_engine

    disconnected = build_managed_modal_engine(work, tmp_path / "managed-config")
    assert disconnected.results(job) == reopened.results(job)
    assert disconnected.connection_status()["state"] == "DISCONNECTED"


def test_modal_selection_snapshot_survives_restart(modal_job, tmp_path):
    from product_classifier.input_selection import select_products

    adapter, config, sdk = modal_job
    source = write_input(tmp_path, "xlsx", products())
    selected = select_products(source, {"start_row": 2, "end_row": 4})
    job = adapter.start(selected.rows, selection=selected.selection, max_rows=2)
    sdk.complete("fc-1")
    assert adapter.status(job)["state"] == "INTERRUPTED"
    reopened = C05ProductionEngineAdapter(adapter.jobs_root, config)
    assert reopened.load_input_snapshot(job)["selection"] == selected.selection
    committed = reopened.results(job)
    reopened.resume(job)
    sdk.complete("fc-2")
    assert reopened.status(job)["state"] == "COMPLETED"
    records = reopened.results(job)
    assert records[:2] == committed and [record["row_index"] for record in records] == [0, 1, 2]


@pytest.mark.parametrize("layout", ["repo", "shared-xet", "outside"])
def test_hf_cache_verifies_weight_bytes(tmp_path, monkeypatch, layout):
    revision = "a" * 40
    repo = tmp_path / "models--example"
    snapshot = repo / "snapshots" / revision
    snapshot.mkdir(parents=True)
    blobs = repo / "blobs"
    blobs.mkdir()
    repo_blob = blobs / sha256(b"weights")
    # Xet's hash is not the SHA-256 ETag of the file bytes.
    shared = tmp_path / "blobs"
    shared.mkdir()
    (shared / ".huggingface-shared-blobs").write_text("1", encoding="ascii")
    xet_hash = "ab" * 32
    blob = {"repo": repo_blob, "shared-xet": shared / "ab" / xet_hash,
            "outside": tmp_path / "outside" / "ab" / xet_hash}[layout]
    blob.parent.mkdir(parents=True, exist_ok=True)
    blob.write_bytes(b"weights")
    weight = snapshot / "model.safetensors"
    weight.touch()
    # Simulate Linux link operations where the Windows runner cannot create symlinks.
    resolve, readlink, is_symlink = Path.resolve, Path.readlink, Path.is_symlink
    links = {weight: Path("../../blobs") / repo_blob.name}
    if layout != "repo":
        links[repo_blob] = Path("../..") / blob.relative_to(tmp_path)
    monkeypatch.setattr(Path, "readlink", lambda path: links[path] if path in links else readlink(path))
    monkeypatch.setattr(Path, "is_symlink", lambda path: path in links or is_symlink(path))
    monkeypatch.setattr(Path, "resolve", lambda path, *args, **kwargs:
                        resolve(blob) if path == weight else resolve(path, *args, **kwargs))
    if layout == "outside":
        with pytest.raises(ValueError, match="Unexpected shared"):
            production_worker._verify_hf_snapshot(snapshot, revision)
        return
    production_worker._verify_hf_snapshot(snapshot, revision)
    blob.write_bytes(b"corrupt")
    with pytest.raises(ValueError, match="checksum"):
        production_worker._verify_hf_snapshot(snapshot, revision)


@pytest.mark.parametrize("message,expected", [
    ("Model cache checksum mismatch", "Model cache checksum mismatch"),
    ("secret-token https://private.invalid/path", modal_worker.STAGES["qwen_cache_verify"]),
])
def test_diagnostic_failure_is_sanitized_and_cache_commit_is_recorded(monkeypatch, tmp_path, message, expected):
    def fail(cache, *, stage):
        with stage("qwen_download"):
            pass
        with stage("qwen_cache_verify"):
            raise ValueError(message)

    monkeypatch.setattr(modal_worker, "preflight", fail)
    volume, ledger = FakeVolume(tmp_path), FakeLedger({"preflight": "fc-old"})
    result = modal_worker.run_preflight(KEY, "fc-new", tmp_path, volume, ledger)
    assert result["status"] == "FAILED" and result["error_type"] == "ValueError"
    assert result["stage"] == "qwen_cache_verify" and result["message"] == expected
    assert "secret-token" not in json.dumps(result) and "private.invalid" not in json.dumps(result)
    assert result["stages"][-1]["stage"] == "cache_commit" and volume.commits == 1
    assert all(step["elapsed_seconds"] >= 0 for step in result["stages"])
    assert modal_worker.run_preflight(KEY, "fc-repeat", tmp_path, volume, ledger)["status"] == "duplicate_blocked"
    assert ledger == {"preflight": "fc-old", KEY: "fc-new"} and volume.commits == 1


def test_preflight_commit_failure_cannot_report_pass(monkeypatch, tmp_path):
    def fail_commit():
        raise OSError("private content")

    monkeypatch.setattr(modal_worker, "preflight", lambda *a, **k: {"status": "PASS"})
    volume = FakeVolume(tmp_path)
    volume.commit = fail_commit
    result = modal_worker.run_preflight(KEY, "fc-new", tmp_path, volume, FakeLedger())
    assert result["status"] == "FAILED" and result["stage"] == "cache_commit"
    assert "private content" not in json.dumps(result)


def test_failed_observation_is_written_before_rejection_and_preserved(tmp_path):
    observed = tmp_path / "observed.json"
    failed = {"status": "FAILED", "error_type": "ValueError"}
    with pytest.raises(ValueError, match="application PASS"):
        save_and_validate(failed, observed)
    assert json.loads(observed.read_bytes()) == failed
    with pytest.raises(FileExistsError):
        save_and_validate({"status": "PASS"}, observed)
    assert json.loads(observed.read_bytes()) == failed


def test_preflight_lost_spawn_cannot_create_second_call(monkeypatch, tmp_path):
    monkeypatch.setenv("PC_MODAL_APP", "pilot-v1")
    monkeypatch.setenv("MODAL_ENVIRONMENT", "main")
    calls = []

    def lost(key):
        calls.append(key)
        raise OSError("lost response")

    sdk = SimpleNamespace(Function=SimpleNamespace(
        from_name=lambda *a, **k: SimpleNamespace(spawn=lost)))
    with pytest.raises(OSError):
        collect(tmp_path, sdk, start=True)
    with pytest.raises(FileExistsError):
        collect(tmp_path, sdk, start=True)
    with pytest.raises(ValueError, match="no confirmed call ID"):
        collect(tmp_path, sdk)
    assert calls == [KEY]
