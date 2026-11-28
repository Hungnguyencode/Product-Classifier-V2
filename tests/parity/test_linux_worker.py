import json
from pathlib import Path
from unittest.mock import Mock
from zipfile import ZipFile

import pytest

from product_classifier import linux_worker, production_worker
from product_classifier.production_artifacts import read_artifact
from product_classifier.remote_artifacts import RESULT_FILE, json_bytes, sha256
from tests.parity.test_production_backend import HOST, OfflineKaggle, write_input
from verification.r03 import linux_smoke


@pytest.fixture
def smoke(tmp_path):
    admin = tmp_path / "admin.json"
    admin.write_bytes(json_bytes({
        "kaggle_owner": "fixture-owner", "written_approval": "fixture-run", "provider_permitted": True,
        "data_approval": "fixture-data", "media_hosts": [HOST], "qwen_devices": [0],
    }))
    per, fix = (f"https://{HOST}/{name}" for name in ("per", "fix"))
    rows = [dict(provider="R03", title=title, product_type="smoke", size="standard",
                 thumbnail=thumb, designs=designs)
            for title, designs, thumb in (("personal synthetic", per, ""), ("fixed", fix, ""),
                                          ("multi", f"{per}|{fix}", ""), ("fallback", "", fix))]
    root = tmp_path / "smoke"
    linux_smoke.prepare(root, admin, write_input(tmp_path, "csv", rows), write_input(tmp_path, "xlsx", rows))
    return root, admin, rows


def cli(root, admin, attempt, work, output, checkpoint=None):
    args = ["--job", str(root / f"attempt-{attempt}.json"), "--input", str(root / "input.json"),
            "--admin", str(admin), "--work-dir", str(work), "--output", str(output)]
    if checkpoint:
        args += ["--checkpoint", str(checkpoint)]
    return linux_worker.main(args)


@pytest.mark.parametrize("bad", ["input_hash", "bundle_hash", "remote_ref", "target", "scope", "media", "authorization"])
def test_launcher_rejects_invalid_inputs_before_worker(smoke, tmp_path, monkeypatch, bad):
    root, admin, rows = smoke
    path = root / "attempt-1.json"
    job = json.loads(path.read_bytes())
    if bad == "media":
        rows[0]["designs"] = "http://unapproved.invalid/image"
        data = json_bytes({"rows": rows})
        (root / "input.json").write_bytes(data)
        job["input_sha256"] = sha256(data)
    elif bad == "authorization":
        config = json.loads(admin.read_bytes())
        admin.write_bytes(json_bytes(dict(config, provider_permitted=False)))
    else:
        key, value = {
            "input_hash": ("input_sha256", "0" * 64), "bundle_hash": ("bundle_sha256", "0" * 64),
            "remote_ref": ("remote_ref", "example/active-kernel"),
            "target": ("execution_target", "kaggle"), "scope": ("scope", "synthetic"),
        }[bad]
        job[key] = value
    path.write_bytes(json_bytes(job))
    monkeypatch.setattr(production_worker, "run", lambda *a, **kw: pytest.fail("Invalid job reached worker"))
    work, out = tmp_path / "work", tmp_path / "out.zip"
    with pytest.raises(SystemExit, match="2"):
        cli(root, admin, 1, work, out)
    assert not work.exists() and not out.exists()


def test_linux_partial_resume_and_verified_exports(smoke, tmp_path, monkeypatch):
    root, admin, rows = smoke
    fake = OfflineKaggle(tmp_path, monkeypatch)
    run = production_worker.run
    monkeypatch.setattr(production_worker, "run", lambda *args: run(*args, runtime_factory=fake.runtime))
    outside = tmp_path / "custom-output.zip"
    assert cli(root, admin, 1, tmp_path / "attempt-one", outside) == 0
    assert not (root / "result-a1.zip").exists()
    with pytest.raises(SystemExit, match="2"):
        cli(root, admin, 1, tmp_path / "duplicate-work", outside)
    outside.rename(root / "result-a1.zip")
    linux_smoke.resume(root, admin)
    job = json.loads((root / "attempt-2.json").read_bytes())
    seed = root / "resume-a2.sqlite3"
    tampered = root / "tampered.sqlite3"
    tampered.write_bytes(seed.read_bytes() + b"changed")
    error = tmp_path / "error.zip"
    assert cli(root, admin, 2, tmp_path / "bad-work", error, tampered) == 1
    summary, checkpoint, records = read_artifact(error, job, rows)
    assert (summary["outcome"], summary["error_type"], checkpoint, records) == ("FAILED", "ValueError", None, [])
    assert fake.model_configs == [(0,)]
    assert cli(root, admin, 2, tmp_path / "attempt-two", root / "result-a2.zip", seed) == 0
    linux_smoke.verify(root, admin)
    assert fake.model_configs == [(0,), (0,)]
    assert {p.name for p in (root / "exports").iterdir()} == {
        "Combined.csv", "Combined.xlsx", "Personalized.csv", "Fixed.csv", "Failed.csv",
    }
    archive = root / "result-a2.zip"
    with ZipFile(archive) as source:
        contents = {name: source.read(name) for name in source.namelist()}
    with ZipFile(archive, "w") as modified:
        for name, payload in contents.items():
            modified.writestr(name, b"[]" if name == "rows.json" else payload)
    with pytest.raises(ValueError, match="do not reconcile"):
        linux_smoke.verify(root, admin)


def test_ocr_cache_checks_download_and_reuse_by_sha256(tmp_path):
    response = Mock(content=b"valid helper")
    get = Mock(return_value=response)
    expected = sha256(response.content)
    read = production_worker._ocr_bytes
    assert read(get, "Det", "fixture.onnx", expected, tmp_path) == response.content
    response.raise_for_status.assert_called_once()
    get.assert_called_once_with(production_worker.OCR_BASE + "det/fixture.onnx", timeout=(10, 60))
    assert read(get, "Det", "fixture.onnx", expected, tmp_path) == response.content
    (tmp_path / "fixture.onnx").write_bytes(b"tampered")
    with pytest.raises(ValueError, match="checksum"):
        read(get, "Det", "fixture.onnx", expected, tmp_path)
    assert get.call_count == 1
    with pytest.raises(ValueError, match="checksum"):
        read(get, "Det", "bad.onnx", "0" * 64, tmp_path)
    assert not (tmp_path / "bad.onnx").exists()


def test_kaggle_entrypoint_retains_paths_and_failure_contract(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "job.json").write_bytes(json_bytes({"attempt": 1}))
    (tmp_path / "input.json").write_bytes(b"input")
    (tmp_path / "resume.sqlite3").write_bytes(b"seed")
    calls = []

    def run(work, output, job, data, seed):
        calls.append((work, output, job, data, seed))
        raise ValueError("redacted")

    monkeypatch.setattr(production_worker, "run", run)
    monkeypatch.setattr(production_worker, "publish", lambda *args, **kwargs: calls.append((args, kwargs)))
    production_worker.main()
    output = Path("/kaggle/working") / RESULT_FILE
    assert calls == [
        (tmp_path, output, {"attempt": 1}, b"input", b"seed"),
        ((output, {"attempt": 1}), {"error_type": "ValueError"}),
    ]
