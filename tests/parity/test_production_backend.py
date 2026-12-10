import csv
import io
import json
import sqlite3
import time
from dataclasses import replace
from pathlib import Path
from shutil import copyfile
from zipfile import ZipFile

import pytest
from openpyxl import Workbook
from PIL import Image

from product_classifier import production_media, production_worker
from product_classifier.config import SOURCE_FIELDS
from product_classifier.io import InputValidationError, ResultValidationError
from product_classifier.production import ProductionBackend, ProductionConfig
from product_classifier.production_artifacts import SQLITE, engine_config, publish
from product_classifier.remote import KaggleBackend, RemoteError
from product_classifier.remote_artifacts import RESULT_FILE
from product_classifier.runtime_v2 import Runtime
from product_classifier.ui_backend import AdminRemoteConfig
from tests.parity.test_engine_v2 import helpers, model, row as basic_row, verdict
from tests.parity.test_remote_backend import staged_script

HOST = "images.example.invalid"
ADMIN = ProductionConfig("fixture-owner", "fixture-run", True, "fixture-data", (HOST,), (0, 1))


def test_admin_configuration_cannot_select_experimental_policy(tmp_path):
    path = tmp_path / "admin.json"
    data = dict(kaggle_owner="fixture-owner", written_approval="fixture-run", provider_permitted=True,
                data_approval="fixture-data", media_hosts=[HOST], qwen_devices=[0])
    for candidate in ("A", "B", "C", "B2"):
        path.write_text(json.dumps(dict(data, candidate=candidate)), encoding="utf-8")
        with pytest.raises(ValueError, match="Unknown or missing production admin configuration fields"):
            ProductionConfig.load(path)

        admin = AdminRemoteConfig.load(path).to_production_config()
        assert admin is not None and admin.qwen_devices == (0,)
        job = ProductionBackend(tmp_path / candidate, admin).prepare_rows(products())
        assert "candidate" not in job
        assert engine_config(job, "").candidate is None


def products():
    def product(title, asset):
        return dict(basic_row(title), provider="Fixture", size="07", designs=f"https://{HOST}/{asset}")
    repeated = product("Tên mẫu", "good")
    return [product("personal synthetic", "good"), repeated, dict(repeated), product("technical", "missing")]


def write_input(folder, suffix, rows):
    path = folder / ("products." + suffix)
    if suffix == "xlsx":
        book = Workbook()
        book.active.append(SOURCE_FIELDS)
        for row in rows:
            book.active.append([row[key] for key in SOURCE_FIELDS])
        book.save(path)
    else:
        with path.open("w", encoding="utf-8-sig", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=SOURCE_FIELDS, delimiter=";")
            writer.writeheader()
            writer.writerows(rows)
    return path


class OfflineKaggle:
    def __init__(self, tmp, monkeypatch):
        self.tmp = tmp
        self.calls = []
        self.payloads = []
        self.classified = []
        self.out = None
        self.current = None
        self.scope = "QUEUED"
        self.model_configs = []
        monkeypatch.setattr(production_worker, "prepare_runtime", lambda *_: {"python": "fixture", "torch": "fixture"})
        with io.BytesIO() as blob:
            Image.new("RGB", (5, 5), (30, 60, 90)).save(blob, format="PNG")
            media = blob.getvalue()

        def response(_, url):
            if url.endswith("/missing"):
                raise FileNotFoundError("synthetic media missing")
            return media, "image/png"

        monkeypatch.setattr(production_media.ApprovedMedia, "fetch", response)

    def runtime(self, config):
        self.model_configs.append(config.qwen_devices)

        def generate(image, context, **kwargs):
            self.classified.append(context)
            if "personal synthetic" in context:
                return verdict("PER", evidence=("personal_text",))
            return verdict()

        return Runtime(tuple(model(generate) for _ in config.qwen_devices), helpers(), config.qwen_devices)

    def __call__(self, *args):
        self.calls.append(args)
        if args[:2] == ("kernels", "push"):
            assert args[-4:-2] == ("--accelerator", "NvidiaTeslaT4")
            metadata, payload = staged_script(args[args.index("-p") + 1])
            assert metadata["is_private"] is True and metadata["dataset_sources"] == []
            self.payloads.append(payload)
            self.current = metadata["id"]
            target = self.tmp / str(len(self.payloads))
            target.mkdir()
            self.out = target / RESULT_FILE
            from base64 import b64decode

            production_worker.run(target, self.out, payload["job"], payload["input"].encode(),
                                  b64decode(payload["checkpoint"]), runtime_factory=self.runtime)
            return "Kernel version 1 successfully pushed."
        assert args[2] == self.current + "/1"
        if args[:2] == ("kernels", "status"):
            return f'{args[2]} has status "KernelWorkerStatus.{self.scope}"'
        assert args[:2] == ("kernels", "output")
        copyfile(self.out, Path(args[args.index("-p") + 1]) / RESULT_FILE)
        return ""


@pytest.mark.parametrize("suffix", ["csv", "xlsx"])
def test_offline_production_smoke_round_trip(tmp_path, monkeypatch, suffix):
    cli = OfflineKaggle(tmp_path, monkeypatch)
    root = tmp_path / "job"
    source = products()
    path = write_input(tmp_path, suffix, source)
    admin_file = tmp_path / "admin.json"
    admin_file.write_text(json.dumps(ADMIN.__dict__), encoding="utf-8")
    config = ProductionConfig.load(admin_file)
    backend = ProductionBackend(root, config, cli=cli)
    prepared = backend.prepare_file(path)
    input_rows = json.loads((root / "input.json").read_bytes())["rows"]
    assert prepared["row_count"] == 4 and input_rows == source
    assert backend.submit(max_rows=2)["state"] == "QUEUED"
    assert {"c05_worker.py", "product_classifier/engine_v2.py"} <= cli.payloads[0]["files"].keys()
    assert not any("notebook_assets" in name or name.endswith(".ipynb") or name.startswith("verification/")
                   for name in cli.payloads[0]["files"])
    assert "fixture-run" not in json.dumps(cli.payloads[0]) and "fixture-data" not in json.dumps(cli.payloads[0])
    cli.scope = "RUNNING"
    assert backend.poll()["state"] == "RUNNING"
    cli.scope = "COMPLETE"
    assert backend.poll()["state"] == "OUTPUT_READY"
    partial = backend.fetch_results()
    assert partial["state"] == "PARTIAL" and partial["result"]["pending"] == 2
    prior = backend.results()
    assert [item["row_index"] for item in prior] == [0, 1]
    with pytest.raises(ResultValidationError, match="Incomplete"):
        backend.export(tmp_path / "unapproved-partial")
    assert backend.export(tmp_path / "partial", allow_partial=True).pending == 2

    reopened = ProductionBackend(root, config, cli=cli)
    resumed = reopened.resume()
    assert resumed["attempt"] == 2 and resumed["job_id"] == prepared["job_id"]
    assert resumed["remote_ref"] != partial["remote_ref"]
    assert cli.payloads[1]["job"]["resume_from"]["checkpoint_sha256"] == partial["result"]["checkpoint_sha256"]
    assert reopened.poll()["state"] == "OUTPUT_READY"
    completed = reopened.fetch_results()
    assert completed["state"] == "COMPLETED"
    assert completed["result"]["counts"] == {"PER": 1, "FIX": 2, "failed": 1}
    assert completed["result"]["engine_job_id"] == partial["result"]["engine_job_id"]
    assert len(cli.classified) == 3 and cli.model_configs == [(0, 1), (0, 1)]
    assert reopened.results()[:2] == prior
    assert [item["row_index"] for item in reopened.results()] == list(range(4))
    assert reopened.results()[3]["classification"] is None
    export = reopened.export(tmp_path / "final")
    assert export.processed == len(source) and export.pending == 0 and len(export.files) == 5
    with export.files["combined_csv"].open(encoding="utf-8-sig", newline="") as stream:
        records = list(csv.DictReader(stream, delimiter=";"))
    assert [{key: item[key] for key in SOURCE_FIELDS} for item in records] == source


def test_admin_gate_and_unapproved_input_send_nothing(tmp_path):
    calls = []
    root = tmp_path / "job"
    cli = lambda *args: calls.append(args)
    backend = ProductionBackend(root, replace(ADMIN, data_approval=""), cli=cli)
    with pytest.raises(ValueError, match="six validated"):
        backend.prepare_rows([{"title": "partial"}])
    with pytest.raises(ValueError, match="unapproved"):
        backend.prepare_rows([dict(products()[0], designs="https://another.example.invalid/a")])
    malformed = tmp_path / "invalid.csv"
    malformed.write_text("title;size\nfoo;bar\n", encoding="utf-8")
    with pytest.raises(InputValidationError):
        backend.prepare_file(malformed)
    assert backend.prepare_rows(products())["state"] == "PREPARED"
    with pytest.raises(PermissionError):
        backend.submit()
    with pytest.raises(RemoteError):
        KaggleBackend(root, cli=cli).submit(approval="fixture", provider_permitted=True)
    assert calls == []


def test_artifact_rejects_tampered_bytes_and_prior_commits(tmp_path, monkeypatch):
    cli = OfflineKaggle(tmp_path, monkeypatch)
    backend = ProductionBackend(tmp_path / "job", ADMIN, cli=cli)
    backend.prepare_rows(products())
    backend.submit(max_rows=1)
    cli.scope = "COMPLETE"
    backend.poll()
    original = cli.out.read_bytes()
    with ZipFile(cli.out, "a") as archive:
        archive.writestr("../foreign", b"unapproved")
    with pytest.raises(RemoteError, match="inconsistent"):
        backend.fetch_results()
    assert backend.status()["state"] == "OUTPUT_READY"
    cli.out.write_bytes(original)
    with ZipFile(cli.out) as archive:
        first_rows = json.loads(archive.read("rows.json"))
        first_summary = json.loads(archive.read("summary.json"))
    publish(cli.out, cli.payloads[0]["job"], checkpoint=b"not a SQLite database", records=first_rows,
            outcome="PARTIAL", engine_job_id=first_summary["engine_job_id"], runtime=first_summary["runtime"])
    with pytest.raises(RemoteError, match="inconsistent"):
        backend.fetch_results()
    cli.out.write_bytes(original)
    backend.fetch_results()
    backend.resume()
    backend.poll()
    with ZipFile(cli.out) as archive:
        original = archive.read(SQLITE)
        rows = json.loads(archive.read("rows.json"))
        summary = json.loads(archive.read("summary.json"))
    path = tmp_path / "altered.sqlite3"
    path.write_bytes(original)
    assert rows[0]["confidence"] != 0.123
    rows[0]["confidence"] = 0.123  # Any rewrite of a committed row.
    with sqlite3.connect(path) as db:
        db.execute("UPDATE results SET payload=? WHERE row_index=0", (json.dumps(rows[0]),))
    publish(cli.out, cli.payloads[1]["job"], checkpoint=path.read_bytes(), records=rows, outcome="COMPLETED",
            engine_job_id=summary["engine_job_id"], runtime=summary["runtime"])
    # A matching ZIP checksum is insufficient when a previously committed row was rewritten.
    with pytest.raises(RemoteError, match="inconsistent"):
        backend.fetch_results()
    assert backend.status()["state"] == "OUTPUT_READY"


def test_failed_attempt_can_resume_last_verified_seed(tmp_path, monkeypatch):
    cli = OfflineKaggle(tmp_path, monkeypatch)
    backend = ProductionBackend(tmp_path / "job", ADMIN, cli=cli)
    backend.prepare_rows(products())
    backend.submit(max_rows=1)
    cli.scope = "COMPLETE"
    backend.poll()
    partial = backend.fetch_results()
    backend.resume()
    cli.scope = "ERROR"
    assert backend.poll()["state"] == "FAILED"
    # The provider never made attempt 2's artifact available.
    third = backend.resume()
    assert third["attempt"] == 3
    assert cli.payloads[1]["checkpoint"] == cli.payloads[2]["checkpoint"]
    assert third["resume_from"]["attempt"] == partial["attempt"]
    cli.scope = "COMPLETE"
    backend.poll()
    assert backend.fetch_results()["result"]["counts"] == {"PER": 1, "FIX": 2, "failed": 1}


def test_clean_deadline_keeps_finished_inference_and_stops_refill(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from product_classifier import engine_v2
    from tests.parity.test_engine_v2 import art, fetch, wait_for_job

    now = [0.0]
    monkeypatch.setattr(engine_v2, "time", SimpleNamespace(monotonic=lambda: now[0],
                                                         time=time.time, perf_counter=time.perf_counter))

    def complete_after_deadline(*args, **kwargs):
        now[0] = 2.0
        return verdict()

    runtime = Runtime((model(complete_after_deadline),), helpers(), (0,))
    engine = engine_v2.ClassificationEngine(tmp_path, load_row=lambda i, _: fetch(art(bytes([i]))),
                                            runtime_factory=lambda _: runtime,
                                            config=engine_v2.EngineConfig(max_in_flight=2))
    job = engine.start(products(), max_seconds=1)
    status = wait_for_job(engine, job)
    assert status["state"] == "INTERRUPTED" and status["processed"] == 1 and status["pending"] == 3


def test_media_rechecks_redirect_hosts_and_rejects_nonpublic_dns(monkeypatch):
    class Redirect:
        status = 302

        def getheader(self, name, default=None):
            return "https://unapproved.example.invalid/asset"

    visited = []

    def connection(host, **kwargs):
        from types import SimpleNamespace

        visited.append(host)
        return SimpleNamespace(request=lambda *args, **kwargs: None, getresponse=Redirect, close=lambda: None)

    monkeypatch.setattr(production_media, "_PublicHTTPS", connection)
    with pytest.raises(ValueError, match="approved"):
        production_media.ApprovedMedia((HOST,), 100).fetch(f"https://{HOST}/asset")
    assert visited == [HOST]
    monkeypatch.setattr(production_media.socket, "getaddrinfo", lambda *args, **kwargs: [
        (None, None, None, "", ("127.0.0.1", 443)),
    ])
    with pytest.raises(ValueError, match="non-public"):
        production_media.public_address(HOST)


def test_verified_https_redirect_chains_preserve_ssrf_and_block_unverified_targets(monkeypatch):
    from types import SimpleNamespace

    class FakeResponse:
        def __init__(self, status, *, location=None, body=b"\xff\xd8\xff\xe0", content_type="image/jpeg"):
            self.status = status
            self._location = location
            self._body = body
            self._content_type = content_type

        def getheader(self, name, default=None):
            if name.lower() == "location":
                return self._location
            if name.lower() == "content-type":
                return self._content_type
            return default

        def read(self, n=-1):
            return self._body[:n] if n and n > 0 else self._body

    # 1. All 3 verified HTTPS redirect chains succeed when their origin host is in media_hosts
    cases = [
        ("www.dropbox.com", "https://www.dropbox.com/s/abc/img.jpg?dl=0", "https://uc1234abcd.dl.dropboxusercontent.com/cd/0/get/x"),
        ("drive.google.com", "https://drive.google.com/uc?id=123", "https://drive.usercontent.google.com/download?id=123"),
        ("api.gearlaunch.com", "https://api.gearlaunch.com/art/1", "https://render.gearint.com/art/1.jpg"),
    ]
    for origin, start_url, redirect_url in cases:
        seen = []

        def make_conn(host, **kwargs):
            def req(method, target, headers=None):
                seen.append((host, target))

            def getresp():
                if host == origin:
                    return FakeResponse(302, location=redirect_url)
                return FakeResponse(200, body=b"JPEG-OK", content_type="image/jpeg")

            return SimpleNamespace(request=req, getresponse=getresp, close=lambda: None)

        monkeypatch.setattr(production_media, "_PublicHTTPS", make_conn)
        data, ct = production_media.ApprovedMedia((origin,), 1024).fetch(start_url)
        assert data == b"JPEG-OK" and ct == "image/jpeg"
        assert len(seen) == 2 and seen[0][0] == origin
        if origin == "www.dropbox.com":
            assert "dl=1" in seen[0][1] and "dl=0" not in seen[0][1]

    # 2. Direct requests to redirect CDN hosts MUST fail if they are not themselves in media_hosts
    for origin, direct_url in (
        ("www.dropbox.com", "https://uc1234abcd.dl.dropboxusercontent.com/x"),
        ("drive.google.com", "https://drive.usercontent.google.com/download?id=1"),
        ("api.gearlaunch.com", "https://render.gearint.com/art/1.jpg"),
    ):
        with pytest.raises(production_media.MediaAccessError):
            production_media.ApprovedMedia((origin,), 1024).fetch(direct_url)

    # 3. Cross-mapped, nested-subdomain, downgrade, non-443, userinfo, and foreign redirects MUST fail
    bad_redirects = [
        ("www.dropbox.com", "https://render.gearint.com/x"),
        ("www.dropbox.com", "https://a.b.dl.dropboxusercontent.com/x"),
        ("www.dropbox.com", "https://evil.example.invalid/x"),
        ("drive.google.com", "http://drive.usercontent.google.com/x"),
        ("api.gearlaunch.com", "https://render.gearint.com:8443/x"),
        ("api.gearlaunch.com", "https://user@render.gearint.com/x"),
        (HOST, "https://uc1234abcd.dl.dropboxusercontent.com/x"),
    ]
    for origin, bad_loc in bad_redirects:
        monkeypatch.setattr(
            production_media,
            "_PublicHTTPS",
            lambda host, **kw: SimpleNamespace(
                request=lambda *a, **k: None,
                getresponse=lambda loc=bad_loc: FakeResponse(302, location=loc),
                close=lambda: None,
            ),
        )
        with pytest.raises(production_media.MediaAccessError):
            production_media.ApprovedMedia((origin,), 1024).fetch(f"https://{origin}/start")

    # Another allowed host may be visited but cannot borrow the original host's redirect rule.
    locations = iter([f"https://{HOST}/second", "https://drive.usercontent.google.com/download"])
    monkeypatch.setattr(production_media, "_PublicHTTPS", lambda host, **kw: SimpleNamespace(
        request=lambda *a, **k: None,
        getresponse=lambda: FakeResponse(302, location=next(locations)), close=lambda: None,
    ))
    with pytest.raises(production_media.MediaAccessError):
        production_media.ApprovedMedia(("drive.google.com", HOST), 1024).fetch("https://drive.google.com/start")

    # 4. SSRF non-public DNS resolution on a verified redirect host MUST still be rejected by public_address()
    for bad_ip in ("127.0.0.1", "169.254.169.254", "10.0.0.5", "::ffff:127.0.0.1"):
        monkeypatch.setattr(
            production_media.socket,
            "getaddrinfo",
            lambda *a, ip=bad_ip, **k: [(None, None, None, "", (ip, 443))],
        )
        with pytest.raises(production_media.MediaAccessError, match="non-public"):
            production_media.public_address("drive.usercontent.google.com")
