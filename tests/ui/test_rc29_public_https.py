"""RC.29 media policy (PO 2026-12-11): every public HTTPS host, no host confirmation, blocked rows FAILED with reason.

* Worker: a scope whose media_hosts is exactly PUBLIC_HTTPS fetches from any host over https/443. Every request,
  each redirect included (at most 4 requests), is checked again: scheme, port, userinfo, fragment, and every
  resolved address must be global; the connection goes to the checked address (no DNS rebinding).
* A list scope (v22 and externally approved scopes) behaves exactly as v22: same transport class, same results.
* A FAILED row whose media the guard refused names the reason; labels and every other row are unchanged.
* Desktop: a new host never stops a submission, never opens Thiết lập AI; the scope hash names the policy.
All fixtures are synthetic; no network.
"""
from __future__ import annotations

import importlib.util
import io
import json
import socket
import sqlite3
import subprocess
import sys
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

from product_classifier import modal_connection as mc
from product_classifier import modal_onboarding as mo
from product_classifier import production_media, production_recovery
from product_classifier.modal_background import publish_blocked
from product_classifier.production import worker_bundle_sha256
from product_classifier.production_artifacts import _valid_result
from product_classifier.production_media import ApprovedMedia, MediaAccessError
from product_classifier.production_recovery import (MEDIA_ADDRESS_BLOCKED, MEDIA_HOST_NOT_APPROVED, MEDIA_URL_BLOCKED,
                                                    PUBLIC_HTTPS, PublicMedia, RecoveryMedia, annotate_blocked,
                                                    block_code, is_public_https, media_transport, public_target,
                                                    rewrite_url)
from product_classifier.ui_backend import build_managed_modal_engine

ROOT = Path(__file__).resolve().parents[2]
V22 = "66c1abc"  # RC.28 head: the source of production v22 (worker 712edee4...).
V22_BUNDLE = "0b9e1d333c66292d26e602b97d6c43b4a977427e19d8fc85397c13b8c989101a"


def png(size=(8, 8)):
    buffer = io.BytesIO()
    Image.new("RGB", size, (200, 30, 30)).save(buffer, format="PNG")
    return buffer.getvalue()


# ---- Transport guard ---------------------------------------------------------------------------------------------

@pytest.mark.parametrize("url", ["https://cdn.example.com/a.png", "https://new-host.example.org:443/b.jpg?x=1",
                                 "https://8.8.8.8/c.png"])
def test_public_policy_accepts_any_https_host_on_port_443(url):
    assert public_target(url).hostname


@pytest.mark.parametrize("url", ["http://cdn.example.com/a.png", "https://cdn.example.com:8443/a.png",
                                 "https://user:pw@cdn.example.com/a.png", "https://cdn.example.com/a.png#x",
                                 "ftp://cdn.example.com/a.png", "file:///etc/passwd", "https:///a.png",
                                 "https://cdn.example.com\\a.png", f"https://{PUBLIC_HTTPS}/a.png", "data:image/png,x"])
def test_public_policy_refuses_everything_but_https_443(url):
    with pytest.raises(MediaAccessError):
        public_target(url)


def test_the_policy_name_is_never_mixed_with_a_host_list():
    assert is_public_https((PUBLIC_HTTPS,)) and not is_public_https(("cdn.example.com",))
    with pytest.raises(ValueError):
        is_public_https((PUBLIC_HTTPS, "cdn.example.com"))
    assert type(media_transport((PUBLIC_HTTPS,), 10)) is PublicMedia
    assert type(media_transport(("cdn.example.com",), 10)) is ApprovedMedia  # Exactly the v22 transport.


@pytest.mark.parametrize("address", ["127.0.0.1", "10.1.2.3", "172.16.0.5", "192.168.1.1", "169.254.169.254",
                                     "100.64.0.1", "0.0.0.0", "::1", "fe80::1", "fc00::1", "::ffff:127.0.0.1",
                                     "224.0.0.1"])
def test_every_non_public_address_is_refused_before_any_connection(monkeypatch, address):
    family = socket.AF_INET6 if ":" in address else socket.AF_INET
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: [(family, socket.SOCK_STREAM, 6, "", (address, 443))])
    monkeypatch.setattr(socket, "create_connection", lambda *a, **k: pytest.fail("connected to a refused address"))
    with pytest.raises(MediaAccessError) as caught:
        PublicMedia(1024).fetch("https://looks-public.example.com/a.png")
    assert block_code(caught.value, "https://looks-public.example.com/a.png", (PUBLIC_HTTPS,)) == MEDIA_ADDRESS_BLOCKED


def test_one_private_answer_among_public_ones_refuses_the_host(monkeypatch):
    answers = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443)),
               (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.7", 443))]
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: answers)
    monkeypatch.setattr(socket, "create_connection", lambda *a, **k: pytest.fail("connected"))
    with pytest.raises(MediaAccessError, match="non-public"):
        PublicMedia(1024).fetch("https://rebind.example.com/a.png")


def test_the_connection_goes_to_the_checked_address_with_the_name_for_tls(monkeypatch):
    """No DNS rebinding: one resolution is checked and that very address is connected (v22 _PublicHTTPS)."""
    calls = []
    monkeypatch.setattr(socket, "getaddrinfo", lambda host, *a, **k: (
        calls.append(("resolve", host)) or [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]))

    def create_connection(address, timeout):
        calls.append(("connect", address))
        raise OSError("stop here")

    monkeypatch.setattr(socket, "create_connection", create_connection)
    with pytest.raises(OSError, match="stop here"):
        PublicMedia(1024).fetch("https://cdn.example.com/a.png")
    assert calls == [("resolve", "cdn.example.com"), ("connect", ("93.184.216.34", 443))]


class Scripted:
    """Stands in for one guarded HTTPS connection; runs the same address check per host as _PublicHTTPS."""

    script, opened = {}, []

    def __init__(self, host, timeout):
        production_media.public_address(host)  # Same check, per hop, as the real connect().
        Scripted.opened.append(host)
        self.host = host

    def request(self, method, target, headers):
        self.target = target

    def getresponse(self):
        status, headers, body = Scripted.script[(self.host, self.target)]
        return SimpleNamespace(status=status, getheader=lambda name, default=None: headers.get(name, default),
                               read=lambda limit: body)

    def close(self):
        pass


@pytest.fixture
def scripted(monkeypatch):
    resolved = {"a.example.com": "93.184.216.34", "b.example.net": "151.101.1.1", "c.example.org": "151.101.65.1",
                "d.example.io": "151.101.129.1", "inside.example.com": "10.0.0.8", "meta.example.com": "169.254.169.254"}
    monkeypatch.setattr(socket, "getaddrinfo", lambda host, *a, **k: [
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", (resolved[host], 443))])
    monkeypatch.setattr(production_recovery, "_PublicHTTPS", Scripted)
    Scripted.script, Scripted.opened = {}, []
    return Scripted


def test_a_redirect_to_another_public_host_is_followed_and_checked_again(scripted):
    scripted.script = {("a.example.com", "/x"): (302, {"Location": "https://b.example.net/y"}, b""),
                       ("b.example.net", "/y"): (200, {"Content-Type": "image/png"}, png())}
    data, content_type = PublicMedia(10**6).fetch("https://a.example.com/x")
    assert data == png() and content_type == "image/png" and scripted.opened == ["a.example.com", "b.example.net"]


@pytest.mark.parametrize("location, code", [("https://inside.example.com/z", MEDIA_ADDRESS_BLOCKED),
                                            ("https://meta.example.com/latest/meta-data", MEDIA_ADDRESS_BLOCKED),
                                            ("http://b.example.net/y", MEDIA_URL_BLOCKED),
                                            ("https://user@b.example.net/y", MEDIA_URL_BLOCKED),
                                            ("https://b.example.net:8443/y", MEDIA_URL_BLOCKED)])
def test_a_redirect_to_a_refused_target_is_blocked_at_that_hop(scripted, location, code):
    scripted.script = {("a.example.com", "/x"): (301, {"Location": location}, b"")}
    with pytest.raises(MediaAccessError) as caught:
        PublicMedia(10**6).fetch("https://a.example.com/x")
    assert block_code(caught.value, "https://a.example.com/x", (PUBLIC_HTTPS,)) == code
    assert scripted.opened == ["a.example.com"]


def test_at_most_four_requests_per_url(scripted):
    hosts = ["a.example.com", "b.example.net", "c.example.org", "d.example.io", "a.example.com"]
    scripted.script = {(hosts[i], f"/{i}"): (307, {"Location": f"https://{hosts[i + 1]}/{i + 1}"}, b"")
                       for i in range(4)}
    with pytest.raises(production_media.MediaResponseError, match="redirect limit"):
        PublicMedia(10**6).fetch("https://a.example.com/0")
    assert len(scripted.opened) == 4  # The same bound as v22's ApprovedMedia.


def test_http_sources_are_fetched_over_https_on_any_host_as_v22_did_for_approved_hosts():
    assert rewrite_url("http://any.example.com/a.png", (PUBLIC_HTTPS,)) == "https://any.example.com/a.png"
    assert rewrite_url("http://any.example.com:8080/a.png", (PUBLIC_HTTPS,)) is None  # Never another port.
    assert rewrite_url(f"http://{PUBLIC_HTTPS}/a.png", (PUBLIC_HTTPS,)) is None
    assert rewrite_url("http://any.example.com/a.png", ("cdn.example.com",)) is None  # List scope: as v22.


# ---- A list scope is v22 -------------------------------------------------------------------------------------------

def _load_v22_recovery():
    source = subprocess.run(["git", "show", f"{V22}:src/product_classifier/production_recovery.py"], cwd=ROOT,
                            capture_output=True, text=True, encoding="utf-8", check=True).stdout
    spec = importlib.util.spec_from_loader("product_classifier._v22_production_recovery", loader=None)
    module = importlib.util.module_from_spec(spec)
    module.__package__ = "product_classifier"
    sys.modules[spec.name] = module
    exec(compile(source, "v22_production_recovery.py", "exec"), module.__dict__)
    return module


def test_the_job_bundle_and_the_guarded_transport_are_byte_identical_to_v22():
    assert worker_bundle_sha256() == V22_BUNDLE  # So this Desktop still submits to v22, and v22 jobs resume.
    for name in ("production_media", "media", "classifier_v2", "fast_v2/classifier", "engine_v2", "production"):
        old = subprocess.run(["git", "show", f"{V22}:src/product_classifier/{name}.py"], cwd=ROOT,
                             capture_output=True, check=True).stdout
        new = (ROOT / "src" / "product_classifier" / f"{name}.py").read_bytes()
        if name == "production":
            continue  # Desktop-side only (legacy fingerprint table); not part of the bundle or the worker hash.
        assert old.replace(b"\r\n", b"\n") == new.replace(b"\r\n", b"\n"), name


HOSTS = ("cdn.example.com", "www.dropbox.com", "img.example.net")
ROWS = [
    {"designs": "https://cdn.example.com/a.png", "thumbnail": ""},
    {"designs": "http://cdn.example.com/b.png", "thumbnail": ""},  # Rewritten to https in Recovery.
    {"designs": "https://www.dropbox.com/s/x/c.png?dl=0", "thumbnail": ""},
    {"designs": "https://other.example.org/d.png", "thumbnail": "https://img.example.net/t.png"},
    {"designs": "https://cdn.example.com/missing.png|https://img.example.net/e.png", "thumbnail": ""},
    {"designs": "https://cdn.example.com/slow.png", "thumbnail": ""},
    {"designs": "https://user@cdn.example.com/f.png", "thumbnail": ""},
    {"designs": "", "thumbnail": "https://cdn.example.com/g.png"},
]


def _fake_open(url):
    """What each approved URL answers (no network); every guard check before it is the real v22 code."""
    parts = production_media.urlsplit(url)
    if parts.path.endswith("missing.png"):
        raise production_media.MediaResponseError("not_found", "Media server returned a non-success status")
    if parts.path.endswith("slow.png"):
        raise TimeoutError("timed out")
    return png(), "image/png"


def _run(module, hosts, monkeypatch):
    original = ApprovedMedia.open_response

    def fetch(self, url):
        # The real guard runs first (same as fetch -> open_response), then the scripted answer.
        production_media.approved_target(url, self.hosts)
        return _fake_open(production_media._normalize_verified_url(url, production_media.urlsplit(url)))

    monkeypatch.setattr(ApprovedMedia, "fetch", fetch)
    media = module.RecoveryMedia(hosts, sleep=lambda s: None, jitter=lambda: 0)
    outcome = []
    for index, row in enumerate(ROWS):
        loaded = media.load_row(index, row)
        outcome.append({"artworks": [(a["url"], a["source"], a["image"].size) for a in loaded["artworks"]],
                        "errors": len(loaded["errors"])})
    monkeypatch.setattr(ApprovedMedia, "open_response", original)
    return outcome, media.eligible, media.causes, media.oversized, type(media.transport)


def test_a_list_scope_loads_every_row_exactly_as_v22(monkeypatch):
    v22 = _load_v22_recovery()
    before = _run(v22, HOSTS, monkeypatch)
    after = _run(production_recovery, HOSTS, monkeypatch)
    assert after == before and after[4] is ApprovedMedia
    assert [v22.rewrite_url(row["designs"], HOSTS) for row in ROWS] == [rewrite_url(row["designs"], HOSTS) for row in ROWS]


# ---- Blocked rows ---------------------------------------------------------------------------------------------------

def test_guard_reasons_are_recorded_only_for_rows_without_any_media(monkeypatch):
    def fetch(self, url):
        parts = production_recovery.public_target(url) if PUBLIC_HTTPS in self.hosts else \
            production_media.approved_target(url, self.hosts)
        if parts.hostname == "inside.example.com":
            raise MediaAccessError("Media host has a non-public address")
        return png(), "image/png"

    monkeypatch.setattr(ApprovedMedia, "fetch", fetch)
    media = RecoveryMedia((PUBLIC_HTTPS,), sleep=lambda s: None, jitter=lambda: 0)
    rows = [{"designs": "https://inside.example.com/a.png", "thumbnail": ""},
            {"designs": "https://cdn.example.com:8443/a.png", "thumbnail": ""},
            {"designs": "https://inside.example.com/a.png", "thumbnail": "https://cdn.example.com/t.png"},
            {"designs": "http://legacy.example.com/a.png", "thumbnail": ""}]
    for index, row in enumerate(rows):
        media.load_row(index, row)
    assert media.blocked == {0: [MEDIA_ADDRESS_BLOCKED], 1: [MEDIA_URL_BLOCKED]}  # Row 2 decoded its thumbnail.
    assert 3 in media.eligible and 3 not in media.blocked  # http: fetched over https in Recovery, as in v22.
    listed = RecoveryMedia(("cdn.example.com",), sleep=lambda s: None, jitter=lambda: 0)
    listed.load_row(0, {"designs": "https://new.example.org/a.png", "thumbnail": ""})
    assert listed.blocked == {0: [MEDIA_HOST_NOT_APPROVED]}


def test_budget_network_and_http_failures_are_not_guard_reasons():
    hosts = (PUBLIC_HTTPS,)
    assert block_code(production_recovery.RecoveryBudgetExhausted("x"), "https://a.example.com", hosts) is None
    assert block_code(MediaAccessError("Media reference was not selected for Recovery"), "https://a", hosts) is None
    assert block_code(TimeoutError(), "https://a.example.com", hosts) is None
    assert block_code(production_media.MediaResponseError("not_found", "x"), "https://a.example.com", hosts) is None


FAILED = {"row_index": 0, "status": "failed", "classification": None, "needs_review": True, "confidence": None,
          "reason": "", "source_used": "none", "errors": ["MEDIA_ERROR", "NO_DECODABLE_MEDIA"]}
DONE = {"row_index": 1, "status": "completed", "classification": "FIX", "needs_review": False, "confidence": 0.95,
        "reason": "commercial_art", "source_used": "design", "errors": []}


def test_a_blocked_failed_row_names_the_reason_and_stays_a_valid_failed_row():
    row = annotate_blocked(FAILED, [MEDIA_ADDRESS_BLOCKED])
    assert row["errors"] == ["MEDIA_ERROR", "NO_DECODABLE_MEDIA", MEDIA_ADDRESS_BLOCKED]
    assert {k: v for k, v in row.items() if k != "errors"} == {k: v for k, v in FAILED.items() if k != "errors"}
    assert _valid_result(row, 0)
    assert annotate_blocked(DONE, [MEDIA_ADDRESS_BLOCKED]) is DONE  # A labelled row is never touched.
    model_failure = dict(FAILED, errors=["QWEN_INVALID_OUTPUT", "NO_VALID_INFERENCE"])
    assert annotate_blocked(model_failure, [MEDIA_URL_BLOCKED]) is model_failure


def _checkpoint(path, rows):
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE job (input BLOB, meta TEXT)")
        db.execute("CREATE TABLE results (row_index INTEGER PRIMARY KEY, classification TEXT, payload BLOB, "
                   "media_seconds REAL, features_seconds REAL, inference_seconds REAL)")
        db.execute("INSERT INTO job VALUES (?, ?)", (b"{}", json.dumps({"row_count": len(rows), "state": "COMPLETED"})))
        for row in rows:
            db.execute("INSERT INTO results VALUES (?,?,?,?,?,?)",
                       (row["row_index"], row["classification"], json.dumps(row), 0.0, 0.0, 0.0))


def test_publication_adds_reasons_only_to_blocked_failed_rows(tmp_path):
    source = tmp_path / "final.sqlite3"
    _checkpoint(source, [FAILED, DONE])
    assert publish_blocked(source, tmp_path / "out.sqlite3", {}) == source  # Nothing blocked: identical output.
    target = publish_blocked(source, tmp_path / "out.sqlite3", {"0": [MEDIA_URL_BLOCKED], "1": [MEDIA_URL_BLOCKED]})
    with closing(sqlite3.connect(target)) as db:
        rows = {index: (label, json.loads(payload)) for index, label, payload
                in db.execute("SELECT row_index, classification, payload FROM results")}
    assert rows[0][1]["errors"][-1] == MEDIA_URL_BLOCKED and rows[0][0] is None
    assert rows[1] == ("FIX", DONE)
    with closing(sqlite3.connect(source)) as db:  # The engine's own checkpoint is never rewritten.
        assert json.loads(db.execute("SELECT payload FROM results WHERE row_index=0").fetchone()[0]) == FAILED


# ---- Desktop -------------------------------------------------------------------------------------------------------

def _scope(hosts, approval="audit-" + "1" * 32):
    return mo.build_profile_scope(modal_app="pc-c05-v2", modal_environment="main", written_approval=approval,
                                  data_approval=approval, media_hosts=hosts, provider_permitted=True,
                                  require_approval=True)


def _engine(tmp_path, monkeypatch, scope):
    cfg_dir = tmp_path / "config"
    mo.save_profile_entry(cfg_dir, profile_id="co", workspace="co-ws", scope=scope, expires_at="2099-01-01T00:00:00+00:00")
    mo.write_credentials_atomic(cfg_dir, "co", "ak-co", "VALID-SECRET")
    submitted = []

    def fake_connect(profile, creds, **kw):
        return SimpleNamespace(
            client=SimpleNamespace(close=lambda: None), check=lambda: None, require_client=lambda: None,
            deployment={"app": profile.config.modal_app, "environment": profile.config.modal_environment},
            binding={"workspace": profile.workspace, "app": profile.config.modal_app,
                     "environment": profile.config.modal_environment, "scope_sha256": mc.scope_sha(profile.config)},
            submit_attempt=lambda job, data, checkpoint: submitted.append((job, data)) or {"modal_call_id": "fc-1"})

    monkeypatch.setattr(mc, "connect", fake_connect)
    engine = build_managed_modal_engine(tmp_path / "work", cfg_dir)
    engine.change_connection("select", "co")
    return engine, submitted


ROWS_NEW_HOSTS = [
    {"provider": "P", "title": "T", "product_type": "Mug", "size": "M", "thumbnail": "",
     "designs": "https://brand-new.example.org/a.png"},
    {"provider": "P", "title": "T", "product_type": "Tee", "size": "L", "thumbnail": "",
     "designs": "http://legacy.example.com/old.png"},
]


@pytest.mark.parametrize("hosts", [(PUBLIC_HTTPS,), ("cdn.example.com",)])
def test_a_new_host_never_stops_the_submission_or_changes_the_scope(tmp_path, monkeypatch, hosts):
    from product_classifier import linux_worker

    engine, submitted = _engine(tmp_path, monkeypatch, _scope(hosts))
    before = engine.profiles.profiles()["co"].config
    assert engine.start(ROWS_NEW_HOSTS, filename="new.csv")
    [(job, data)] = submitted
    assert job["media_hosts"] == list(hosts) and engine.profiles.profiles()["co"].config == before
    attempt = dict(job, execution_target="modal", remote_ref=None, remote_version=None)
    linux_worker.validate_attempt(attempt, data, before, target="modal")  # The worker accepts the attempt.
    if hosts == (PUBLIC_HTTPS,):
        attempt.pop("media_policy")  # Public scope: accepted even without the row-fallback flag.
        linux_worker.validate_attempt(attempt, data, before, target="modal")


def test_the_scope_hash_names_the_media_policy():
    listed, public = _scope(("cdn.example.com",)), _scope((PUBLIC_HTTPS,))
    assert mc.scope_sha(listed) != mc.scope_sha(public)
    assert mc.scope_sha(public) == mc.scope_sha(replace(listed, media_hosts=(PUBLIC_HTTPS,)))


class FakeSecret:
    payloads, fail = [], False

    @classmethod
    def from_name(cls, name, *, environment_name, client):
        assert name == "pc-c05-v2-scope" and environment_name == "main"
        return cls()

    def update(self, payload):
        if FakeSecret.fail:
            raise RuntimeError("provider refused")
        FakeSecret.payloads.append(json.loads(payload["C05_MODAL_ADMIN_JSON"]))


@pytest.mark.parametrize("fail", [False, True])
def test_switching_to_the_public_policy_is_audited_then_applied(tmp_path, fail):
    scope = _scope(("cdn.example.com", "img.example.net"))
    profile = mo.save_profile_entry(tmp_path, profile_id="co", workspace="co-ws", scope=scope,
                                    expires_at="2099-01-01T00:00:00+00:00")
    FakeSecret.payloads, FakeSecret.fail = [], fail
    sdk = SimpleNamespace(Secret=FakeSecret)
    identity = {"workspace_id": "ac-1", "role": "owner", "actor_sha256": "f" * 64}
    if fail:
        with pytest.raises(mc.ConnectionError, match="SCOPE_SECRET_SETUP_FAILED"):
            mo.switch_to_public_https(object(), sdk, profile, tmp_path, identity, via="update_ai")
        assert mc.ModalProfiles(tmp_path).profiles()["co"].config == scope  # The list scope stays in force.
    else:
        switched = mo.switch_to_public_https(object(), sdk, profile, tmp_path, identity, via="update_ai")
        assert switched.config == replace(scope, media_hosts=(PUBLIC_HTTPS,))
        assert switched.expires_at == profile.expires_at  # Approval and its end are unchanged.
        assert FakeSecret.payloads == [json.loads(json.dumps(mo.asdict(switched.config)))]
        assert mc.ModalProfiles(tmp_path).profiles()["co"] == switched
    [record] = [json.loads(p.read_text(encoding="utf-8")) for p in (tmp_path / "modal-scope-audit").glob("*.json")]
    assert record["kind"] == "media_policy" and record["media_policy"] == "public_https" and record["via"] == "update_ai"
    assert record["previous_media_hosts"] == ["cdn.example.com", "img.example.net"]
    assert record["previous_scope_sha256"] == mc.scope_sha(scope)
    assert record["scope_sha256"] == mc.scope_sha(replace(scope, media_hosts=(PUBLIC_HTTPS,)))
    assert record["role"] == "owner" and "VALID-SECRET" not in json.dumps(record)


def test_update_ai_moves_only_a_desktop_managed_scope():
    source = Path(mo.__file__).read_text(encoding="utf-8")
    update = source[source.index("def update_existing_worker("):source.index("def guided_setup(")]
    assert 'cfg.written_approval.startswith("audit-") and not is_public_https(cfg.media_hosts)' in update
    # The switch happens only after the new worker is deployed and verified on the old scope.
    assert update.index("_deploy_packaged_app(client, app, env)") < update.index("switch_to_public_https(")
    assert update.index("verify_scope_and_worker(new_probe, scope_sha(cfg)") < update.index("switch_to_public_https(")


def test_the_desktop_never_asks_for_media_hosts_again():
    from product_classifier import ui_backend

    backend = Path(ui_backend.__file__).read_text(encoding="utf-8")
    assert "MEDIA_SCOPE_REQUIRED" not in backend
    js = (ROOT / "src" / "product_classifier" / "ui_assets" / "app.js").read_text(encoding="utf-8")
    for gone in ("MEDIA_SCOPE_REQUIRED", "openMediaScopeConfirmation", "draftNeedsMediaScope", "Xác nhận nguồn ảnh",
                 "resumeStartAfterScope"):
        assert gone not in js, gone
    for code in (MEDIA_ADDRESS_BLOCKED, MEDIA_URL_BLOCKED, MEDIA_HOST_NOT_APPROVED):
        assert f"{code}:" in js


def test_the_fast_engine_keeps_the_public_guard_on_every_request(scripted, monkeypatch):
    """PC_ENGINE=fast wraps transport.fetch (host gate, Content-Length precheck) but every request still goes through
    PublicMedia.open_response, so each hop is checked exactly as above."""
    from product_classifier.fast_v2.media import _precheck_supported, accelerate

    media = RecoveryMedia((PUBLIC_HTTPS,), sleep=lambda s: None, jitter=lambda: 0)
    assert _precheck_supported(media.transport)
    accelerate(media, host_limit=4, mode="fixed", dedup_bytes=0, length_precheck=True)
    scripted.script = {("a.example.com", "/x"): (302, {"Location": "https://inside.example.com/z"}, b""),
                       ("b.example.net", "/y"): (200, {"Content-Type": "image/png"}, png())}
    loaded = media.load_row(0, {"designs": "https://a.example.com/x", "thumbnail": ""})
    assert not loaded["artworks"] and media.blocked == {0: [MEDIA_ADDRESS_BLOCKED]}
    loaded = media.load_row(1, {"designs": "https://b.example.net/y", "thumbnail": ""})
    assert len(loaded["artworks"]) == 1 and 1 not in media.blocked


def test_a_scope_without_any_source_is_refused_with_a_message_not_a_dialog(tmp_path, monkeypatch):
    """Set up before RC.29 and never used: on any worker every row would fail, so nothing is sent."""
    from product_classifier import user_messages
    from product_classifier.production import RemoteError

    engine, submitted = _engine(tmp_path, monkeypatch, _scope((mo.AUTO_POLICY_HOST,)))
    with pytest.raises(RemoteError, match="Cập nhật AI"):
        engine.start(ROWS_NEW_HOSTS, filename="new.csv")
    assert not submitted and user_messages.MEDIA_POLICY_UPDATE_REQUIRED


@pytest.mark.parametrize(("worker", "refused"), [
    ("712edee498d64c7a80fbd99412f1aef39e1742c36b8c4765909ef5fac3ea243b", True),   # v22 (e.g. after a rollback).
    ("997bf661a107c00877ee01dfd4557b63ef79ba1b875baa2a29c51e06939d1109", True),   # v21.
    ("bc677a2a496b3afed54dbf963e96eed3a4d491e0bbc7ea89cd6ceb3b2cdc2830", False),  # v23: knows the policy.
])
def test_a_public_scope_is_never_sent_to_a_worker_that_would_block_every_image(tmp_path, monkeypatch, worker, refused):
    from product_classifier.production import RemoteError

    engine, submitted = _engine(tmp_path, monkeypatch, _scope((PUBLIC_HTTPS,)))
    engine._connection[1].worker_sha256 = worker
    if refused:
        with pytest.raises(RemoteError, match="Cập nhật AI"):
            engine.start(ROWS_NEW_HOSTS, filename="new.csv")
        assert not submitted
    else:
        assert engine.start(ROWS_NEW_HOSTS, filename="new.csv") and len(submitted) == 1


def test_a_list_scope_still_goes_to_v22_before_the_update():
    from product_classifier.production import WORKERS_WITHOUT_PUBLIC_HTTPS, worker_compatibility_sha256

    assert "712edee498d64c7a80fbd99412f1aef39e1742c36b8c4765909ef5fac3ea243b" in WORKERS_WITHOUT_PUBLIC_HTTPS
    assert worker_compatibility_sha256() not in WORKERS_WITHOUT_PUBLIC_HTTPS
