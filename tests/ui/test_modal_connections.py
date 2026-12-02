import base64
import json
import threading
from dataclasses import asdict
from importlib.metadata import version
from types import SimpleNamespace

import pytest

from product_classifier import modal_connection as mc
from product_classifier.local_ui import LocalUIApp, create_server
from product_classifier.production import ProductionBackend, ProductionConfig
from product_classifier.ui_backend import build_managed_modal_engine
from tests.parity.test_production_backend import HOST, products
from tests.ui.test_local_ui import _get_json, _post_json


def configuration():
    return ProductionConfig("company", "fixture-approval", True, "fixture-data", (HOST,), (0,), 120,
                            provider="modal", modal_app="pc-fixture", modal_environment="pilot")


@pytest.fixture
def setup(tmp_path, monkeypatch):
    cfg = configuration()
    directory = tmp_path / "config"
    (directory / "modal-credentials").mkdir(parents=True)
    profiles = {n: dict(workspace=n, scope=asdict(cfg), expires_at="2099-01-01T00:00:00+00:00")
                for n in ("company-a", "company-b")}
    (directory / "modal-profiles.json").write_text(json.dumps(profiles), encoding="utf-8")

    def token(profile, value=None):
        path = directory / "modal-credentials" / f"{profile}.json"
        path.write_text(json.dumps(value or {"token_id": profile, "token_secret": "PRIVATE-FIXTURE"}), encoding="utf-8")
        return path

    clients, scope_calls = [], []
    checks = {"scope": True, "available": True, "version": 3}

    class Client:
        @classmethod
        def from_credentials(cls, identity, secret):
            if secret != "PRIVATE-FIXTURE":
                raise RuntimeError("private provider error")
            client = SimpleNamespace(workspace=identity, closed=False)
            client.close = lambda: setattr(client, "closed", True)
            clients.append(client)
            return client

    class Handle:
        def __init__(self, name, client):
            self.object_id = client.workspace + ":" + name
            self.client = client

        def hydrate(self):
            assert not self.client.closed
            if not checks["available"]:
                raise OSError("PRIVATE-FIXTURE")

        def remote(self, digest):
            assert self.object_id.endswith(":check_connection_scope")
            scope_calls.append(digest)
            return checks["scope"] and digest == mc.scope_sha(cfg)

    def lookup(name, *function, environment_name, client, version=None):
        assert environment_name == "pilot" and client in clients
        return Handle(function[0] if function else name, client)

    sdk = SimpleNamespace(Client=Client, Function=SimpleNamespace(from_name=lookup),
                          Dict=SimpleNamespace(from_name=lookup), Volume=SimpleNamespace(from_name=lookup))
    real_connect = mc.connect
    monkeypatch.setattr(mc, "connect", lambda profile, values: real_connect(
        profile, values, sdk=sdk, workspace_lookup=lambda client: client.workspace,
        deployment_lookup=lambda client, app, env: (client.workspace + ":app", checks["version"])))
    return SimpleNamespace(engine=build_managed_modal_engine(tmp_path / "work", directory), cfg=cfg,
                           clients=clients, checks=checks, token=token, scope_calls=scope_calls)


def test_explicit_credentials_and_server_scope_fail_closed(setup, monkeypatch):
    engine = setup.engine
    for key in ("MODAL_TOKEN_ID", "MODAL_TOKEN_SECRET", "MODAL_PROFILE", "MODAL_CONFIG_PATH"):
        monkeypatch.setenv(key, "PERSONAL-FIXTURE")
    with pytest.raises(mc.ConnectionError, match="MISSING_CREDENTIALS"):
        engine.change_connection("select", "company-a")
    assert not setup.clients
    setup.token("company-a", dict(token_id="a", token_secret="s", profile="personal"))
    with pytest.raises(mc.ConnectionError, match="INVALID_CREDENTIALS"):
        engine.change_connection("select", "company-a")
    setup.token("company-a", dict(token_id="company-a", token_secret="bad-token"))
    with pytest.raises(mc.ConnectionError, match="^AUTHENTICATION_FAILED$"):
        engine.change_connection("select", "company-a")
    setup.token("company-a", dict(token_id="personal", token_secret="PRIVATE-FIXTURE"))
    with pytest.raises(mc.ConnectionError, match="WORKSPACE_MISMATCH"):
        engine.change_connection("select", "company-a")
    assert setup.clients[-1].closed and not setup.scope_calls
    setup.token("company-a")
    setup.checks["available"] = False
    with pytest.raises(mc.ConnectionError, match="DEPLOYMENT_UNAVAILABLE"):
        engine.change_connection("select", "company-a")
    setup.checks.update(available=True, scope=False)
    with pytest.raises(mc.ConnectionError, match="SCOPE_MISMATCH"):
        engine.change_connection("select", "company-a")
    assert engine.connection_status()["state"] == "DISCONNECTED" and all(c.closed for c in setup.clients)


def test_sdk_identity_uses_explicit_client_and_server_deployment(monkeypatch):
    modal = pytest.importorskip("modal")
    from modal._grpc_client import UnaryUnaryWrapper
    from modal.client import _Client
    from modal_proto import api_pb2

    assert version("modal") == "1.6.4"

    # Use real Modal SDK 1.6.4 UnaryUnaryWrapper instances so calling any RPC with
    # `timeout=` without `retry=None` genuinely raises `InvalidError`.
    def wrap_rpc(name, handler):
        wrapper = UnaryUnaryWrapper(SimpleNamespace(name=name), None, "https://api.modal.com")
        async def direct(req, *, timeout=None, metadata=None):
            return handler(req, timeout=timeout)
        wrapper.direct = direct
        return wrapper

    ws_value = {"name": "company"}

    class Stub:
        TokenInfoGet = staticmethod(wrap_rpc(
            "/modal.client.ModalClient/TokenInfoGet",
            lambda req, *, timeout: (
                assert_eq((type(req), timeout), (api_pb2.TokenInfoGetRequest, 10)),
                api_pb2.TokenInfoGetResponse(workspace_name=ws_value["name"]),
            )[1],
        ))
        AppGetByDeploymentName = staticmethod(wrap_rpc(
            "/modal.client.ModalClient/AppGetByDeploymentName",
            lambda req, *, timeout: (
                assert_eq((req.name, req.environment_name, timeout), ("pc-fixture", "pilot", 10)),
                api_pb2.AppGetByDeploymentNameResponse(
                    app_id="ap-fixture",
                    environment_name="pilot",
                    lifecycle=api_pb2.AppLifecycle(app_state=api_pb2.APP_STATE_DEPLOYED),
                ),
            )[1],
        ))
        AppDeploymentHistory = staticmethod(wrap_rpc(
            "/modal.client.ModalClient/AppDeploymentHistory",
            lambda req, *, timeout: (
                assert_eq((req.app_id, timeout), ("ap-fixture", 10)),
                api_pb2.AppDeploymentHistoryResponse(production_app_version=3),
            )[1],
        ))

    def assert_eq(actual, expected):
        assert actual == expected

    async def mock_open(client):
        assert client._credentials == ("company-token", "company-key")

    monkeypatch.setenv("MODAL_TOKEN_ID", "personal-token")
    monkeypatch.setenv("MODAL_TOKEN_SECRET", "personal-key")
    monkeypatch.setattr(_Client, "_open", mock_open)
    monkeypatch.setattr(_Client, "_stub", property(lambda self: Stub()))
    client = modal.Client.from_credentials("company-token", "company-key")
    try:
        assert mc.lookup_workspace(client) == "company"
        assert mc.lookup_deployment(client, "pc-fixture", "pilot") == ("ap-fixture", 3)
        # Empty workspace_name must fail closed rather than silently succeeding
        ws_value["name"] = ""
        with pytest.raises(ValueError, match="Missing workspace name"):
            mc.lookup_workspace(client)
    finally:
        client.close()


def test_starter_function_lookup_omits_version_and_preserves_full_binding_guards(tmp_path, monkeypatch):
    cfg = configuration()
    directory = tmp_path / "config"
    (directory / "modal-credentials").mkdir(parents=True)
    profiles = {"company-a": dict(workspace="company-a", scope=asdict(cfg), expires_at="2099-01-01T00:00:00+00:00")}
    (directory / "modal-profiles.json").write_text(json.dumps(profiles), encoding="utf-8")
    (directory / "modal-credentials" / "company-a.json").write_text(
        json.dumps({"token_id": "company-a", "token_secret": "PRIVATE-FIXTURE"}), encoding="utf-8"
    )

    state = {"version": 4, "fn_suffix": "v4", "vol_suffix": "v4", "dict_suffix": "v4", "scope_suffix": "v4"}

    class Client:
        @classmethod
        def from_credentials(cls, identity, secret):
            c = SimpleNamespace(workspace=identity, closed=False)
            c.close = lambda: setattr(c, "closed", True)
            return c

    class Handle:
        def __init__(self, obj_id):
            self.object_id = obj_id

        def hydrate(self):
            return None

        def remote(self, digest):
            return digest == mc.scope_sha(cfg)

    def fn_from_name(app_name, fn_name, *, environment_name, client, **kwargs):
        # Modal Starter rejects version-pinned Function.from_name lookups
        assert "version" not in kwargs, "Must omit version= for Modal Starter compatibility"
        assert environment_name == "pilot"
        suffix = state["scope_suffix"] if fn_name == "check_connection_scope" else state["fn_suffix"]
        return Handle(f"{client.workspace}:{fn_name}:{suffix}")

    def vol_from_name(name, *, environment_name, client):
        return Handle(f"{client.workspace}:{name}:{state['vol_suffix']}")

    def dict_from_name(name, *, environment_name, client):
        return Handle(f"{client.workspace}:{name}:{state['dict_suffix']}")

    sdk = SimpleNamespace(
        Client=Client,
        Function=SimpleNamespace(from_name=fn_from_name),
        Volume=SimpleNamespace(from_name=vol_from_name),
        Dict=SimpleNamespace(from_name=dict_from_name),
    )
    real_connect = mc.connect
    monkeypatch.setattr(
        mc,
        "connect",
        lambda profile, creds: real_connect(
            profile,
            creds,
            sdk=sdk,
            workspace_lookup=lambda c: c.workspace,
            deployment_lookup=lambda c, a, e: (f"{c.workspace}:app", state["version"]),
        ),
    )

    engine = build_managed_modal_engine(tmp_path / "work", directory)
    conn = engine.change_connection("select", "company-a")
    assert conn["state"] == "CONNECTED"
    assert conn["binding"]["deployment_version"] == 4
    assert conn["binding"]["function_id"] == "company-a:run_gpu:v4"

    # Mutating ANY pinned deployment/object identifier must trigger DEPLOYMENT_CHANGED
    for field, mutated in (
        ("version", 5),
        ("fn_suffix", "v5"),
        ("vol_suffix", "v5"),
        ("dict_suffix", "v5"),
        ("scope_suffix", "v5"),
    ):
        original = state[field]
        state[field] = mutated
        with pytest.raises(mc.ConnectionError, match="DEPLOYMENT_CHANGED"):
            engine.change_connection("check")
        state[field] = original
    assert engine.change_connection("check")["state"] == "CONNECTED"


def test_switch_binding_and_historical_snapshot(setup):
    engine = setup.engine
    setup.token("company-a")
    setup.token("company-b")
    assert engine.change_connection("select", "company-a")["binding"]["workspace"] == "company-a"
    profile, transport, _ = engine._connection
    backend = ProductionBackend(engine.jobs_root / "c05_fixture", profile.config, transport=transport)
    job = backend.prepare_rows(products())
    backend._save(dict(job, state="SUBMITTING", attempt=1))
    for action in ("select", "disconnect"):
        with pytest.raises(mc.ConnectionError, match="JOB_ACTIVE_OR_UNKNOWN"):
            engine.change_connection(action, "company-b")
    assert engine.change_connection("check")["state"] == "CONNECTED"
    backend._save(dict(job, state="PARTIAL", attempt=1))
    assert engine.change_connection("select", "company-b")["binding"]["workspace"] == "company-b"
    assert setup.clients[0].closed
    with pytest.raises(PermissionError, match="different or unverified"):
        engine.resume(job["job_id"])
    assert engine.load_input_rows(job["job_id"]) == products()
    assert engine.change_connection("disconnect")["state"] == "DISCONNECTED" and all(c.closed for c in setup.clients)
    assert engine.discover_jobs()[0]["status"]["modal_connection"]["workspace"] == "company-a"


def test_scope_rechecked_before_submission_and_changed_credential_blocks(setup):
    setup.token("company-a")
    setup.engine.change_connection("select", "company-a")
    setup.checks["scope"] = False
    with pytest.raises(mc.ConnectionError, match="SCOPE_MISMATCH"):
        setup.engine.start(products())
    assert setup.engine.connection_status()["state"] == "INVALID"
    job = setup.engine.discover_jobs()[0]
    assert job["status"]["attempt"] == 0
    assert job["status"]["state"] == "FAILED" and setup.engine.find_active_or_unknown_job() is None
    setup.checks["version"] = 4
    with pytest.raises(mc.ConnectionError, match="DEPLOYMENT_CHANGED"):
        setup.engine.change_connection("check")
    setup.token("company-a", dict(token_id="company-a", token_secret="changed"))
    with pytest.raises(mc.ConnectionError, match="PROFILE_CHANGED"):
        setup.engine.change_connection("check")


def test_modal_connection_http_keeps_demo_and_redacts(setup, tmp_path):
    setup.token("company-a")
    app = LocalUIApp(tmp_path / "work", classification_engine=setup.engine)
    with create_server(app, port=0) as server:
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        url = f"http://127.0.0.1:{server.server_port}"
        try:
            assert _get_json(url + "/api/config")[1]["engine_available"] is False
            assert _post_json(url + "/api/modal/connection/select", {"profile_id": "company-a"})[0] == 403
            headers = {"Origin": url}
            status, data = _post_json(url + "/api/modal/connection/select", {"profile_id": "company-a"}, headers=headers)
            assert status == 200 and data["binding"]["workspace"] == "company-a"
            assert not any(s in json.dumps(data) for s in ("fixture-approval", "fixture-data", "PRIVATE-FIXTURE", "scope_sha256"))
            assert _post_json(url + "/api/modal/connection/check", {}, headers=headers)[0] == 200
            assert _post_json(url + "/api/modal/connection/disconnect", {}, headers=headers)[0] == 200
            content = base64.b64encode(b"provider;title;product_type;size;thumbnail;designs\np;Mug;Mug;11;;fake\n").decode()
            status, upload = _post_json(url + "/api/validate", {"filename": "fixture.csv", "content_b64": content})
            assert status == 200
            assert _post_json(url + "/api/engine/start", {"upload_job_id": upload["job_id"]})[0] == 403
            assert _post_json(url + "/api/start-demo", {"job_id": upload["job_id"]})[0] == 200
        finally:
            server.shutdown()
            worker.join()


def test_worker_version_compatibility_check_blocks_outdated_deployment_and_matches_current(tmp_path):
    from product_classifier.production import worker_compatibility_sha256

    cfg = configuration()
    expected_worker = worker_compatibility_sha256()
    assert len(expected_worker) == 64

    profile = mc.Profile(
        id="company-a",
        workspace="company-a",
        config=cfg,
        expires_at=mc.datetime(2099, 1, 1, tzinfo=mc.timezone.utc),
    )

    mode = {"behavior": "match"}

    class Client:
        @classmethod
        def from_credentials(cls, tid, tsec):
            c = SimpleNamespace(workspace=tid, closed=False)
            c.close = lambda: setattr(c, "closed", True)
            return c

    class Handle:
        def __init__(self, obj_id):
            self.object_id = obj_id

        def hydrate(self):
            return None

        def remote(self, *args):
            b = mode["behavior"]
            if b == "legacy_v4_typeerror":
                if len(args) > 1:
                    raise TypeError("check_connection_scope() takes 1 positional argument but 2 were given")
                return args[0] == mc.scope_sha(cfg)
            if b == "legacy_v4_remote_error":
                if len(args) > 1:
                    raise RuntimeError("TypeError: check_connection_scope() takes 1 positional argument but 2 were given")
                return args[0] == mc.scope_sha(cfg)
            if b == "worker_mismatch":
                return len(args) == 1 and args[0] == mc.scope_sha(cfg)
            if b == "scope_mismatch":
                return False
            return len(args) == 2 and args[0] == mc.scope_sha(cfg) and args[1] == expected_worker

    sdk = SimpleNamespace(
        Client=Client,
        Function=SimpleNamespace(from_name=lambda app, fn, *, environment_name, client: Handle(f"fu-{fn}")),
        Volume=SimpleNamespace(from_name=lambda name, *, environment_name, client: Handle(f"vo-{name}")),
        Dict=SimpleNamespace(from_name=lambda name, *, environment_name, client: Handle(f"di-{name}")),
    )

    # 1. Matching worker version succeeds
    transport = mc.connect(
        profile,
        ("company-a", "PRIVATE-FIXTURE"),
        sdk=sdk,
        workspace_lookup=lambda c: c.workspace,
        deployment_lookup=lambda c, a, e: ("ap-1", 5),
        expected_worker_sha256=expected_worker,
    )
    assert transport.binding["deployment_version"] == 5
    mc.close_client(transport.client)

    # 2. Legacy v4 worker (TypeError or wrapped RemoteError) and mismatched worker SHA fail closed with WORKER_VERSION_MISMATCH
    for bad_mode in ("legacy_v4_typeerror", "legacy_v4_remote_error", "worker_mismatch"):
        mode["behavior"] = bad_mode
        with pytest.raises(mc.ConnectionError, match="^WORKER_VERSION_MISMATCH$"):
            mc.connect(
                profile,
                ("company-a", "PRIVATE-FIXTURE"),
                sdk=sdk,
                workspace_lookup=lambda c: c.workspace,
                deployment_lookup=lambda c, a, e: ("ap-1", 4),
                expected_worker_sha256=expected_worker,
            )

    # 3. Scope mismatch is still distinguished cleanly from worker version mismatch
    mode["behavior"] = "scope_mismatch"
    with pytest.raises(mc.ConnectionError, match="^SCOPE_MISMATCH$"):
        mc.connect(
            profile,
            ("company-a", "PRIVATE-FIXTURE"),
            sdk=sdk,
            workspace_lookup=lambda c: c.workspace,
            deployment_lookup=lambda c, a, e: ("ap-1", 5),
            expected_worker_sha256=expected_worker,
        )

    unrelated = SimpleNamespace(remote=lambda *args: (_ for _ in ()).throw(TypeError("unrelated worker error")))
    with pytest.raises(TypeError, match="unrelated worker error"):
        mc.verify_scope_and_worker(unrelated, mc.scope_sha(cfg), expected_worker)
