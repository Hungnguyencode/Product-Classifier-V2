"""Offline tests for Modal Account Onboarding, workspace inspection, and explicit admin setup."""

from __future__ import annotations

import base64
import importlib
import json
import os
import shlex
import threading
import time
from dataclasses import asdict, replace
from datetime import datetime, timezone
from importlib.metadata import version
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from product_classifier import modal_connection as mc
from product_classifier import modal_onboarding as mo
from product_classifier.local_ui import LocalUIApp, create_server
from product_classifier.production import ProductionBackend
from product_classifier.ui_backend import build_managed_modal_engine
from tests.parity.test_production_backend import HOST, products
from tests.ui.test_local_ui import _get_json, _post_json


def _make_fake_sdk(
    *,
    workspace_map: dict[str, str],
    envs: list[str] | None = None,
    has_deployment: bool = False,
    has_storage: bool = False,
    has_secret: bool = False,
    cache_hf: list[str] | None = None,
    cache_helpers: list[str] | None = None,
    env_create_error: Exception | None = None,
    preflight_status: str = "PASS",
):
    state = {
        "envs": list(envs if envs is not None else ["main"]),
        "has_deployment": has_deployment,
        "has_storage": has_storage,
        "has_secret": has_secret,
        "cache_hf": list(cache_hf or []),
        "cache_helpers": list(cache_helpers or []),
        "deployed_calls": [],
        "secret_calls": [],
        "spawn_calls": [],
        "clients": [],
    }

    class Client:
        @classmethod
        def from_credentials(cls, tid, tsec):
            if tid not in workspace_map or tsec != "VALID-SECRET":
                raise RuntimeError("auth rejected")
            c = SimpleNamespace(workspace=workspace_map[tid], closed=False)
            c.close = lambda: setattr(c, "closed", True)
            state["clients"].append(c)
            return c

    class Handle:
        def __init__(self, obj_id, *, exists=True, kind="fn"):
            self.object_id = obj_id
            self._exists = exists
            self._kind = kind

        def hydrate(self):
            if not self._exists:
                raise FileNotFoundError(self.object_id)

        def listdir(self, path, *, recursive=False):
            if path == "/hf/hub":
                return [SimpleNamespace(path=f"hf/hub/{name}") for name in state["cache_hf"]]
            if path == "/helpers":
                return [SimpleNamespace(path=f"helpers/{name}") for name in state["cache_helpers"]]
            return []

        def spawn(self, key):
            state["spawn_calls"].append(key)
            return SimpleNamespace(
                object_id="fc-fixture-preflight",
                get=lambda timeout=1000: {"status": preflight_status},
            )

    class EnvManager:
        @staticmethod
        def list(*, client):
            return [SimpleNamespace(name=e) for e in state["envs"]]

        @staticmethod
        def create(name, *, client):
            if env_create_error is not None:
                raise env_create_error
            state["envs"].append(name)

    class SecretManager:
        @staticmethod
        def create(name, env_dict, *, allow_existing=False, environment_name=None, client=None):
            state["secret_calls"].append((name, env_dict, environment_name))
            state["has_secret"] = True

    def fn_from_name(app_name, fn_name, *, environment_name, client):
        return Handle(f"fu-{fn_name}", exists=state["has_deployment"], kind="fn")

    def vol_from_name(name, *, environment_name, client):
        return Handle(f"vo-{name}", exists=state["has_storage"], kind="vol")

    def dict_from_name(name, *, environment_name, client):
        return Handle(f"di-{name}", exists=state["has_storage"], kind="dict")

    def secret_from_name(name, *, environment_name, client):
        return Handle(f"st-{name}", exists=state["has_secret"], kind="secret")

    sdk = SimpleNamespace(
        Client=Client,
        Environment=SimpleNamespace(objects=EnvManager),
        Function=SimpleNamespace(from_name=fn_from_name),
        Volume=SimpleNamespace(from_name=vol_from_name),
        Dict=SimpleNamespace(from_name=dict_from_name),
        Secret=SimpleNamespace(from_name=secret_from_name, objects=SecretManager),
    )

    def dep_lookup(client, app_name, env_name):
        if not state["has_deployment"]:
            raise ValueError("not deployed")
        return ("ap-fixture", 1)

    return sdk, state, dep_lookup


def _approved_scope(app="pc-company-v2", env="main"):
    return mo.build_profile_scope(
        modal_app=app,
        modal_environment=env,
        kaggle_owner="company-ops",
        written_approval="APR-2026-001",
        data_approval="DATA-2026-001",
        media_hosts=(HOST,),
        provider_permitted=True,
        require_approval=True,
    )


def test_read_only_inspection_distinguishes_account_verified_from_ai_ready(tmp_path):
    scope = _approved_scope()
    profile = mo.save_profile_entry(
        tmp_path,
        profile_id="company-new",
        workspace="company-ws",
        scope=scope,
        expires_at="2099-01-01T00:00:00+00:00",
    )

    # Case 1: Fresh brand-new workspace — account authenticated, NO deployment/storage/secret/cache
    sdk, st, dep_lookup = _make_fake_sdk(workspace_map={"ak-co": "company-ws"}, has_deployment=False)
    insp = mo.inspect_workspace(
        profile,
        ("ak-co", "VALID-SECRET"),
        sdk=sdk,
        workspace_lookup=lambda c: c.workspace,
        deployment_lookup=dep_lookup,
    )
    assert insp["account_verified"] is True
    assert insp["actual_workspace"] == "company-ws"
    assert insp["workspace_matches"] is True
    assert insp["readiness_state"] == "NEEDS_DEPLOY"
    assert insp["ready_for_ai"] is False
    assert insp["scope_verified"] is False
    assert set(insp["missing_components"]) == {"deployment", "storage", "scope_secret", "model_cache"}
    assert not st["secret_calls"] and not st["spawn_calls"]
    assert all(c.closed for c in st["clients"])

    # Case 2: Deployed + storage + secret exist, but model cache is still empty
    sdk2, st2, dep2 = _make_fake_sdk(
        workspace_map={"ak-co": "company-ws"},
        has_deployment=True,
        has_storage=True,
        has_secret=True,
        cache_hf=[],
        cache_helpers=[],
    )
    insp2 = mo.inspect_workspace(
        profile,
        ("ak-co", "VALID-SECRET"),
        sdk=sdk2,
        workspace_lookup=lambda c: c.workspace,
        deployment_lookup=dep2,
    )
    assert insp2["readiness_state"] == "NEEDS_MODEL_CACHE"
    assert insp2["ready_for_ai"] is False
    assert insp2["missing_components"] == ["model_cache"]
    assert insp2["model_cache"]["status"] == "empty"

    # Case 3: Fully deployed with all 4 pinned model families & Secret object present
    # Passive read-only inspection MUST report INFRASTRUCTURE_PRESENT (NEVER ready_for_ai=True / scope_verified=True)
    sdk3, _, dep3 = _make_fake_sdk(
        workspace_map={"ak-co": "company-ws"},
        has_deployment=True,
        has_storage=True,
        has_secret=True,
        cache_hf=[d for _, d in mo.EXPECTED_HF_MODEL_DIRS],
        cache_helpers=list(mo.EXPECTED_RAPIDOCR_FILES),
    )
    insp3 = mo.inspect_workspace(
        profile,
        ("ak-co", "VALID-SECRET"),
        sdk=sdk3,
        workspace_lookup=lambda c: c.workspace,
        deployment_lookup=dep3,
    )
    assert insp3["readiness_state"] == "INFRASTRUCTURE_PRESENT"
    assert insp3["infrastructure_ready"] is True
    assert insp3["scope_verified"] is False
    assert insp3["ready_for_ai"] is False
    assert insp3["missing_components"] == []
    assert insp3["model_cache"]["present_count"] == 4

    # Case 4: Credential belongs to a different workspace -> WORKSPACE_MISMATCH
    sdk4, _, dep4 = _make_fake_sdk(workspace_map={"ak-other": "personal-ws"})
    insp4 = mo.inspect_workspace(
        profile,
        ("ak-other", "VALID-SECRET"),
        sdk=sdk4,
        workspace_lookup=lambda c: c.workspace,
        deployment_lookup=dep4,
    )
    assert insp4["account_verified"] is True
    assert insp4["workspace_matches"] is False
    assert insp4["readiness_state"] == "WORKSPACE_MISMATCH"


def test_browser_auth_manager_requires_zero_approvals_and_never_exposes_tokens(tmp_path):
    sdk, st, dep_lookup = _make_fake_sdk(workspace_map={"ak-new": "company-alpha"}, has_deployment=False)
    gate = threading.Event()

    def fake_token_flow(*, on_ready, cancel_event):
        on_ready("https://modal.com/token-flow/tf-123", "ABCD-1234")
        gate.wait(timeout=5.0)
        if cancel_event.is_set():
            return None
        return {"token_id": "ak-new", "token_secret": "VALID-SECRET", "sdk": sdk}

    mgr = mo.BrowserAuthManager(
        tmp_path / "config",
        token_flow_runner=fake_token_flow,
        workspace_lookup=lambda c: c.workspace,
        inspect_fn=lambda prof, creds, **kw: mo.inspect_workspace(
            prof, creds, sdk=sdk, workspace_lookup=lambda c: c.workspace, deployment_lookup=dep_lookup
        ),
    )
    # Linking an account with EMPTY metadata requires zero approvals or media hosts
    started = mgr.start({})
    assert started["state"] == "WAITING"
    assert started["web_url"] == "https://modal.com/token-flow/tf-123"
    assert started["code"] == "ABCD-1234"
    assert "ak-new" not in json.dumps(started) and "VALID-SECRET" not in json.dumps(started)

    gate.set()
    deadline = time.monotonic() + 5.0
    snap = started
    while time.monotonic() < deadline:
        snap = mgr.status(started["flow_id"])
        if snap["state"] == "COMPLETED":
            break
        time.sleep(0.05)

    assert snap["state"] == "COMPLETED"
    assert snap["workspace"] == "company-alpha"
    assert snap["profile_id"] == "company-alpha"
    assert snap["inspection"]["account_verified"] is True
    assert snap["inspection"]["readiness_state"] == "APPROVAL_REQUIRED"
    assert snap["inspection"]["approval_ready"] is False
    # Raw credentials MUST NEVER appear in status JSON
    dumped = json.dumps(snap)
    assert "ak-new" not in dumped and "VALID-SECRET" not in dumped
    # Saved profile is unapproved (provider_permitted=False, empty approvals)
    saved_prof = mc.ModalProfiles(tmp_path / "config").profiles()["company-alpha"]
    assert saved_prof.config.provider_permitted is False
    assert saved_prof.config.written_approval == "" and saved_prof.config.data_approval == ""
    assert saved_prof.config.media_hosts == ()
    assert mc.ModalProfiles(tmp_path / "config").credentials(saved_prof) == ("ak-new", "VALID-SECRET")
    # Zero auto-deploy, zero GPU calls during account linking
    assert not st["secret_calls"] and not st["spawn_calls"]


def test_legacy_rc5_placeholder_approvals_can_inspect_but_cannot_connect_or_deploy(tmp_path, caplog):
    config_dir = tmp_path / "config"
    (config_dir / "modal-credentials").mkdir(parents=True)
    legacy_profiles = {
        "rc5-legacy": {
            "workspace": "legacy-ws",
            "expires_at": "2099-01-01T00:00:00+00:00",
            "scope": {
                "provider": "modal",
                "modal_app": "pc-c05-v2",
                "modal_environment": "main",
                "kaggle_owner": "company-ops",
                "provider_permitted": True,
                "written_approval": "ADMIN-ONBOARDED",
                "data_approval": "ADMIN-DATA-APPROVED",
                "media_hosts": [HOST],
                "qwen_devices": [0],
                "max_seconds": 120,
            },
        }
    }
    (config_dir / "modal-profiles.json").write_text(json.dumps(legacy_profiles), encoding="utf-8")
    mo.write_credentials_atomic(config_dir, "rc5-legacy", "ak-leg", "VALID-SECRET")

    prof = mc.ModalProfiles(config_dir).profiles()["rc5-legacy"]
    sdk, _, dep_lookup = _make_fake_sdk(
        workspace_map={"ak-leg": "legacy-ws"},
        has_deployment=True,
        has_storage=True,
        has_secret=True,
        cache_hf=[d for _, d in mo.EXPECTED_HF_MODEL_DIRS],
        cache_helpers=list(mo.EXPECTED_RAPIDOCR_FILES),
    )

    # Read-only inspection still authenticates account, flags placeholder approval, and blocks AI
    insp = mo.inspect_workspace(prof, ("ak-leg", "VALID-SECRET"), sdk=sdk, workspace_lookup=lambda c: c.workspace, deployment_lookup=dep_lookup)
    assert insp["account_verified"] is True
    assert insp["has_placeholder_approval"] is True
    assert insp["approval_ready"] is False
    assert insp["readiness_state"] == "APPROVAL_REQUIRED"
    assert insp["ready_for_ai"] is False

    # Connect and Deploy MUST both fail closed with APPROVAL_REQUIRED
    with pytest.raises(mc.ConnectionError, match="APPROVAL_REQUIRED"):
        mc.connect(prof, ("ak-leg", "VALID-SECRET"), sdk=sdk, workspace_lookup=lambda c: c.workspace, deployment_lookup=dep_lookup)
    with pytest.raises(mc.ConnectionError, match="APPROVAL_REQUIRED"):
        mo.deploy_workspace_infrastructure(prof, ("ak-leg", "VALID-SECRET"), sdk=sdk, workspace_lookup=lambda c: c.workspace)

    # The advanced route cannot mint approvals, including plausible manual references.
    engine = build_managed_modal_engine(tmp_path / "work", config_dir)
    with pytest.raises(mc.ConnectionError, match="INVALID_PROFILE_CONFIG"):
        engine.update_profile_settings("rc5-legacy", {
            "written_approval": "PENDING-APPROVAL",
            "data_approval": "ADMIN-DATA-APPROVED",
            "media_hosts": [HOST],
            "provider_permitted": True,
        })
    with pytest.raises(mc.ConnectionError, match="INVALID_PROFILE_CONFIG"):
        engine.update_profile_settings("rc5-legacy", {"written_approval": "APR-REAL-2026"})
    assert not engine.connection_status()["profiles"][0]["approval"]["approved_for_ai"]
    assert engine.profiles.credentials(prof) == ("ak-leg", "VALID-SECRET")


def test_explicit_admin_setup_enforces_confirmation_logs_sanitized_stage_and_handles_starter_env_error(tmp_path, caplog):
    scope_custom = _approved_scope(app="pc-co-v2", env="pilot")
    profile_custom = mo.save_profile_entry(
        tmp_path,
        profile_id="co-pilot",
        workspace="company-ws",
        scope=scope_custom,
        expires_at="2099-01-01T00:00:00+00:00",
    )

    # Modal Starter rejecting custom environment creation must surface ENVIRONMENT_CREATE_UNSUPPORTED
    sdk_starter, _, dep_lookup = _make_fake_sdk(
        workspace_map={"ak-co": "company-ws"},
        envs=["main"],
        env_create_error=RuntimeError("Starter plan cannot create environments"),
    )
    with pytest.raises(mc.ConnectionError, match="ENVIRONMENT_CREATE_UNSUPPORTED"):
        mo.deploy_workspace_infrastructure(
            profile_custom,
            ("ak-co", "VALID-SECRET"),
            sdk=sdk_starter,
            workspace_lookup=lambda c: c.workspace,
        )

    # On 'main', failing deploy logs sanitized stage & exception type without leaking credentials
    scope_main = _approved_scope(app="pc-co-v2", env="main")
    profile_main = mo.save_profile_entry(
        tmp_path,
        profile_id="co-main",
        workspace="company-ws",
        scope=scope_main,
        expires_at="2099-01-01T00:00:00+00:00",
    )
    sdk_fail, _, _ = _make_fake_sdk(workspace_map={"ak-co": "company-ws"}, envs=["main"])
    with caplog.at_level("ERROR"):
        with pytest.raises(mc.ConnectionError, match="DEPLOY_FAILED") as exc_info:
            mo.deploy_workspace_infrastructure(
                profile_main,
                ("ak-co", "VALID-SECRET"),
                sdk=sdk_fail,
                workspace_lookup=lambda c: c.workspace,
                deploy_fn=lambda **kw: (_ for _ in ()).throw(FileNotFoundError("secret-path-not-logged")),
            )
    assert exc_info.value.stage == "deploy_app"
    assert exc_info.value.error_type == "FileNotFoundError"
    assert "stage=deploy_app" in caplog.text and "error_type=FileNotFoundError" in caplog.text
    assert "VALID-SECRET" not in caplog.text and "ak-co" not in caplog.text and "secret-path-not-logged" not in caplog.text

    # Successful explicit deploy creates <app>-scope Secret (no tokens!) and deploys app
    sdk_ok, st_ok, dep_ok = _make_fake_sdk(workspace_map={"ak-co": "company-ws"}, envs=["main"])

    def fake_deploy(*, app_name, environment_name, client):
        st_ok["deployed_calls"].append((app_name, environment_name))
        st_ok["has_deployment"] = True
        st_ok["has_storage"] = True
        return SimpleNamespace(app_id="ap-deployed")

    res = mo.deploy_workspace_infrastructure(
        profile_main,
        ("ak-co", "VALID-SECRET"),
        sdk=sdk_ok,
        workspace_lookup=lambda c: c.workspace,
        deploy_fn=fake_deploy,
        inspect_fn=lambda prof, creds, **kw: mo.inspect_workspace(
            prof, creds, sdk=sdk_ok, workspace_lookup=lambda c: c.workspace, deployment_lookup=dep_ok
        ),
    )
    assert res["status"] == "COMPLETED"
    assert st_ok["deployed_calls"] == [("pc-co-v2", "main")]
    assert len(st_ok["secret_calls"]) == 1
    sec_name, sec_env_dict, sec_env = st_ok["secret_calls"][0]
    assert sec_name == "pc-co-v2-scope" and sec_env == "main"
    assert "VALID-SECRET" not in json.dumps(sec_env_dict) and "ak-co" not in json.dumps(sec_env_dict)
    assert json.loads(sec_env_dict["C05_MODAL_ADMIN_JSON"])["modal_app"] == "pc-co-v2"
    assert res["inspection"]["readiness_state"] == "NEEDS_MODEL_CACHE"

    # Explicit Step 2: bootstrap model cache spawns preflight-hf04
    cache_res = mo.bootstrap_workspace_model_cache(
        profile_main,
        ("ak-co", "VALID-SECRET"),
        sdk=sdk_ok,
        workspace_lookup=lambda c: c.workspace,
        inspect_fn=lambda prof, creds, **kw: mo.inspect_workspace(
            prof, creds, sdk=sdk_ok, workspace_lookup=lambda c: c.workspace, deployment_lookup=dep_ok
        ),
    )
    assert cache_res["preflight_status"] == "PASS"
    assert st_ok["spawn_calls"] == [mo.PREFLIGHT_KEY]


def test_http_onboarding_blocks_raw_tokens_enforces_job_locks_and_preserves_history(tmp_path):
    config_dir = tmp_path / "config"
    scope = _approved_scope(app="pc-co", env="main")
    mo.save_profile_entry(
        config_dir,
        profile_id="company-a",
        workspace="company-a",
        scope=scope,
        expires_at="2099-01-01T00:00:00+00:00",
    )
    mo.write_credentials_atomic(config_dir, "company-a", "ak-a", "VALID-SECRET")

    engine = build_managed_modal_engine(tmp_path / "work", config_dir)
    launched_native = []
    engine.set_native_credential_opener(lambda meta: launched_native.append(meta))

    # Persist a local completed/partial job to verify delete preserves local history
    backend = ProductionBackend(engine.jobs_root / "c05_history1", scope)
    job = backend.prepare_rows(products())
    backend._save(dict(job, state="PARTIAL", attempt=1))

    app = LocalUIApp(tmp_path / "work", classification_engine=engine)
    with create_server(app, port=0) as server:
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        url = f"http://127.0.0.1:{server.server_port}"
        headers = {"Origin": url}
        try:
            # 1. Raw tokens/passwords MUST be rejected at the HTTP boundary
            for bad_body in (
                {"token_id": "ak-x", "token_secret": "as-y"},
                {"profile_id": "p1", "password": "secret"},
                {"nested": {"credentials": "nope"}},
            ):
                st, payload = _post_json(url + "/api/modal/onboarding/auth/start", bad_body, headers=headers)
                assert st == 400 and payload["error"] == "RAW_CREDENTIALS_FORBIDDEN_IN_BROWSER_API"

            # 2. Missing Origin header rejected (403)
            st, _ = _post_json(url + "/api/modal/onboarding/profile/delete", {"profile_id": "company-a", "confirm_profile_id": "company-a"})
            assert st == 403

            # 3. Native OS dialog hook passes non-secret defaults only
            st, payload = _post_json(
                url + "/api/modal/onboarding/native-credential",
                {"modal_app": "pc-co", "modal_environment": "main"},
                headers=headers,
            )
            assert st == 200 and payload["launched"] is True
            assert launched_native == [{"modal_app": "pc-co", "modal_environment": "main"}]

            # 4. Admin setup rejects missing confirmation
            st, payload = _post_json(
                url + "/api/modal/onboarding/setup/start",
                {
                    "profile_id": "company-a",
                    "action": "setup_ai",
                    "confirm_workspace": "wrong-ws",
                    "acknowledge_cost_and_permissions": True,
                    "app": "pc-co", "environment": "main", "upload_job_id": None, "hosts": [],
                },
                headers=headers,
            )
            assert st == 400 and payload["error"] == "ADMIN_CONFIRMATION_REQUIRED"

            # Only hosts from the locally validated selection can enter a guided scope.
            media = b"provider;title;product_type;size;thumbnail;designs\nP;A;Mug;1;http://not-https.example/a;https://cdn.example/a?signature=private\n"
            _, draft = _post_json(url + "/api/validate", {
                "filename": "scope.csv", "content_b64": base64.b64encode(media).decode(),
            })
            assert draft["media_sources"] == {"hosts": [{"hostname": "cdn.example", "references": 1}], "blocked_references": 1}
            st, payload = _post_json(url + "/api/modal/onboarding/setup/start", {
                "profile_id": "company-a", "action": "enable_scope", "confirm_workspace": "company-a",
                "acknowledge_cost_and_permissions": True, "app": "pc-co", "environment": "main",
                "upload_job_id": draft["job_id"], "hosts": ["unseen.example"],
            }, headers=headers)
            assert st == 400 and payload == {"error": "INVALID_SCOPE_SOURCES"}

            # 5. Active/UNKNOWN job blocks delete AND setup AND auth start
            backend._save(dict(job, state="RUNNING", attempt=1))
            st, payload = _post_json(
                url + "/api/modal/onboarding/profile/delete",
                {"profile_id": "company-a", "confirm_profile_id": "company-a"},
                headers=headers,
            )
            assert st == 409 and payload["error"] == "JOB_ACTIVE_OR_UNKNOWN"

            # 6. Once job is PARTIAL (safe), delete requires exact confirmation and preserves history
            backend._save(dict(job, state="PARTIAL", attempt=1))
            st, payload = _post_json(
                url + "/api/modal/onboarding/profile/delete",
                {"profile_id": "company-a", "confirm_profile_id": "wrong"},
                headers=headers,
            )
            assert st == 400 and payload["error"] == "DELETE_CONFIRMATION_REQUIRED"

            st, payload = _post_json(
                url + "/api/modal/onboarding/profile/delete",
                {"profile_id": "company-a", "confirm_profile_id": "company-a"},
                headers=headers,
            )
            assert st == 200
            assert payload["deleted"]["credential_deleted"] is True
            assert payload["deleted"]["history_preserved"] is True
            assert payload["deleted"]["remote_token_revoked"] is False
            assert payload["deleted"]["cloud_resources_stopped"] is False
            assert not (config_dir / "modal-credentials" / "company-a.json").exists()
            assert _get_json(url + "/api/modal/connection")[1]["profiles"] == []
            # Local job history MUST still be intact and readable
            assert len(engine.discover_jobs()) == 1
            assert engine.load_input_rows(job["job_id"]) == products()
        finally:
            server.shutdown()
            worker.join()


def test_parse_it_json_file_supports_credential_and_bundle_formats(tmp_path):
    cred_path = tmp_path / "cred.json"
    cred_path.write_text(json.dumps({"token_id": "ak-1", "token_secret": "as-1"}), encoding="utf-8-sig")
    parsed = mo.parse_it_json_file(cred_path)
    assert parsed["credentials"] == ("ak-1", "as-1") and parsed["profile"] is None

    bundle_path = tmp_path / "bundle.json"
    bundle_path.write_text(
        json.dumps(
            {
                "profile_id": "co-1",
                "workspace": "co-ws",
                "expires_at": "2099-01-01T00:00:00+00:00",
                "scope": {"modal_app": "pc-co", "modal_environment": "main"},
                "credentials": {"token_id": "ak-2", "token_secret": "as-2"},
            }
        ),
        encoding="utf-8",
    )
    parsed2 = mo.parse_it_json_file(bundle_path)
    assert parsed2["credentials"] == ("ak-2", "as-2")
    assert parsed2["profile"]["profile_id"] == "co-1"

    bad_path = tmp_path / "bad.json"
    bad_path.write_text(json.dumps({"password": "never"}), encoding="utf-8")
    with pytest.raises(mc.ConnectionError, match="INVALID_CREDENTIALS"):
        mo.parse_it_json_file(bad_path)


def test_expired_approval_blocks_setup_before_any_provider_access(tmp_path):
    profile = mo.save_profile_entry(
        tmp_path, profile_id="company-expired", workspace="company-ws",
        scope=mo.build_profile_scope(written_approval="OPS-4601", data_approval="DATA-4602",
                                     media_hosts=[HOST], provider_permitted=True),
        expires_at="2099-01-01T00:00:00+00:00",
    )
    profile = replace(profile, expires_at=datetime(2000, 1, 1, tzinfo=timezone.utc))
    creds = ("ak-fixture", "as-fixture")
    manager = mo.WorkspaceSetupManager()
    for action, runner in (("deploy_app_and_scope", mo.deploy_workspace_infrastructure),
                           ("bootstrap_model_cache", mo.bootstrap_workspace_model_cache)):
        with pytest.raises(mc.ConnectionError, match="APPROVAL_EXPIRED"):
            manager.start(action=action, profile=profile, credentials=creds,
                          confirm_workspace=profile.workspace, acknowledge_cost_and_permissions=True)
        with pytest.raises(mc.ConnectionError, match="APPROVAL_EXPIRED"):
            runner(profile, creds, sdk=object())


def test_guided_setup_checks_role_records_confirmation_and_separates_setup_from_enable(tmp_path, monkeypatch):
    profile = mo.save_profile_entry(tmp_path, profile_id="company", workspace="company-ws",
                                    scope=mo.build_profile_scope(), expires_at="2099-01-01T00:00:00+00:00")
    creds = ("ak-co", "VALID-SECRET")
    stages = []

    class Secret:
        class objects:
            @staticmethod
            def create(name, payload, **kwargs):
                assert name == "pc-c05-v2-scope" and kwargs["environment_name"] == "main"

        @staticmethod
        def from_name(name, **kwargs):
            return SimpleNamespace(update=lambda payload: stages.append(("secret", payload)))

    sdk = SimpleNamespace(Secret=Secret, Client=SimpleNamespace(from_credentials=lambda *args: object()))
    ready = False

    def inspect(p, *args, **kwargs):
        return {"workspace_matches": True, "deployment": dict(exists=ready, run_gpu_ready=ready, scope_fn_ready=ready),
                "infrastructure_ready": ready, "storage": {"all_ready": ready},
                "model_cache": {"status": "ready" if ready else "empty"}}

    def deploy(p, *args, **kwargs):
        # RC.29 (PO 2026-12-11): Thiết lập AI scopes every public HTTPS host; no host list is asked.
        assert kwargs["audited_setup"] and p.config.provider_permitted and p.config.media_hosts == (mo.PUBLIC_HTTPS,)
        assert len(list((tmp_path / "modal-scope-audit").glob("audit-*.json"))) == 1
        stages.append(("deploy", None))

    def bootstrap(p, *args, **kwargs):
        nonlocal ready
        assert kwargs["audited_setup"] and p.config.is_authorized()
        stages.append(("cache", None))
        ready = True
        return {"inspection": inspect(p)}

    monkeypatch.setattr(mo, "_check_sdk_runtime", lambda: sdk)
    monkeypatch.setattr(mo, "close_client", lambda client: None)
    monkeypatch.setattr(mo, "inspect_workspace", inspect)
    monkeypatch.setattr(mo, "_listed_apps", lambda *args: set())
    monkeypatch.setattr(mo, "deploy_workspace_infrastructure", deploy)
    monkeypatch.setattr(mo, "bootstrap_workspace_model_cache", bootstrap)
    monkeypatch.setattr(mc, "connect", lambda p, *a, **kw: (
        stages.append(("verify", p.config.media_hosts)) or SimpleNamespace(client=object())))

    def deny(*args):
        raise mc.ConnectionError("WORKSPACE_ADMIN_REQUIRED")

    monkeypatch.setattr(mo, "_role_and_identity", deny)
    with pytest.raises(mc.ConnectionError, match="WORKSPACE_ADMIN_REQUIRED"):
        mo.guided_setup(profile, creds, directory=tmp_path, action="setup_ai", hosts=())
    assert not stages and not (tmp_path / "modal-scope-audit").exists()
    monkeypatch.setattr(mo, "_role_and_identity", lambda *args: dict(workspace_id="ac-test", role="owner", actor_sha256="f" * 64))
    setup_res = mo.guided_setup(profile, creds, directory=tmp_path, action="setup_ai", hosts=())
    assert [key for key, value in stages] == ["deploy", "secret", "cache", "verify"]
    activated = mc.ModalProfiles(tmp_path).profiles()["company"]
    assert mc.is_profile_approved_for_ai(activated)
    assert activated.config.media_hosts == (mo.PUBLIC_HTTPS,)
    first = json.loads((tmp_path / "modal-scope-audit" / f"{setup_res['audit_id']}.json").read_bytes())
    assert first["media_policy"] == "public_https" and first["scope_sha256"] == mc.scope_sha(activated.config)
    granted = mo.guided_setup(activated, creds, directory=tmp_path, action="enable_scope", hosts=(HOST,), upload_sha256="a" * 64)
    assert [key for key, value in stages] == ["deploy", "secret", "cache", "verify", "secret", "verify"]
    record = json.loads((tmp_path / "modal-scope-audit" / f"{granted['audit_id']}.json").read_bytes())
    assert record["role"] == "owner" and record["media_hosts"] == [HOST] and record["input_sha256"] == "a" * 64
    assert "VALID-SECRET" not in json.dumps(record)
    configured = mc.ModalProfiles(tmp_path).profiles()["company"]
    assert mc.is_profile_approved_for_ai(configured)
    assert json.loads(stages[4][1]["C05_MODAL_ADMIN_JSON"]) == json.loads(json.dumps(asdict(configured.config)))
    assert record["expires_at"] == stages[4][1]["C05_MODAL_SCOPE_EXPIRES_AT"] == configured.expires_at.isoformat()


def test_workspace_admin_uses_the_sdk_authenticated_human_membership():
    from modal_proto import api_pb2

    class Stub:
        identity = api_pb2.TokenInfoGetResponse(workspace_name="company-ws", workspace_id="ac-1",
                                                user_identity=api_pb2.UserIdentity(user_id="user-1"))
        role = api_pb2.MEMBER_ROLE_OWNER

        async def TokenInfoGet(self, request, *, retry, timeout):
            assert retry is None and timeout == 10
            return self.identity

        async def WorkspaceMembersList(self, request, *, retry, timeout):
            return api_pb2.WorkspaceMembersListResponse(members=[
                api_pb2.WorkspaceMembersListItem(user_id="someone-else", member_role=api_pb2.MEMBER_ROLE_OWNER),
                api_pb2.WorkspaceMembersListItem(user_id="user-1", member_role=self.role),
            ])

    stub = Stub()
    client = SimpleNamespace(_stub=stub)
    assert mo._role_and_identity(client, "company-ws")["role"] == "owner"
    stub.role = api_pb2.MEMBER_ROLE_USER
    with pytest.raises(mc.ConnectionError, match="WORKSPACE_ADMIN_REQUIRED"):
        mo._role_and_identity(client, "company-ws")
    stub.role = api_pb2.MEMBER_ROLE_MANAGER
    assert mo._role_and_identity(client, "company-ws")["role"] == "manager"
    with pytest.raises(mc.ConnectionError, match="WORKSPACE_ADMIN_REQUIRED"):
        mo._role_and_identity(client, "another-ws")


def test_modal_app_entry_builds_non_serialized_posix_image_from_packaged_dir(tmp_path, monkeypatch):
    modal = pytest.importorskip("modal", reason="Install modal==1.6.4 to inspect real Dockerfile definitions")
    assert version("modal") == "1.6.4"
    from modal._image import LATEST_IMAGE_BUILDER_VERSION, _Image
    from modal.mount import _select_files

    # Simulate an extracted PyInstaller _MEIPASS/product_classifier directory containing worker .py files
    fake_pkg = tmp_path / "meipass" / "product_classifier"
    fake_pkg.mkdir(parents=True)
    src_root = Path(__file__).resolve().parents[2] / "src" / "product_classifier"
    for py_file in src_root.glob("*.py"):
        (fake_pkg / py_file.name).write_bytes(py_file.read_bytes())

    monkeypatch.setenv("PC_MODAL_APP", "pc-company-onboard")
    monkeypatch.setenv("PC_MODAL_ENVIRONMENT", "main")
    monkeypatch.setenv("PC_MODAL_SOURCE_DIR", str(fake_pkg))

    layers, source_targets = [], []
    original = _Image._from_args

    def capture(*args, **kwargs):
        build = kwargs.get("dockerfile_function")
        if build is not None:
            layers.append(build(LATEST_IMAGE_BUILDER_VERSION).commands)
        context = kwargs.get("context_mount_function")
        if context is not None:
            mount = context(LATEST_IMAGE_BUILDER_VERSION)
            if mount is not None:
                source_targets.extend(remote.as_posix() for _, remote in _select_files(mount._entries))
        return original(*args, **kwargs)

    with patch.object(_Image, "_from_args", side_effect=capture):
        from product_classifier import modal_app_entry

        entry = importlib.reload(modal_app_entry)

    # Functions MUST be global non-serialized so Python 3.12 Windows deploys cleanly to Python 3.13 Linux
    from modal._utils.async_utils import synchronizer

    for fn_name, fn in (("check_connection_scope", entry.check_connection_scope), ("run_gpu", entry.run_gpu)):
        raw_fn = synchronizer._translate_in(fn)
        assert raw_fn._source_info.function_name == fn_name
        assert raw_fn._source_info.module_name == "product_classifier.modal_app_entry"
        assert raw_fn._source_info.is_serialized() is False
    docker_commands = [line for layer in layers for line in layer]
    install, constraint = sorted({line for line in docker_commands if "torchvision==" in line},
                                 key=lambda line: line.startswith("RUN printf "))
    assert "torch==2.11.0+cu130" in install and "torchvision==0.26.0+cu130" in install
    assert constraint == r"RUN printf '%s\n' 'torch==2.11.0+cu130' 'torchvision==0.26.0+cu130' > /c05-constraints.txt"
    assert layers[-2] == [
        "FROM base",
        "ENV HF_HOME=/c05-models/hf",
        "ENV CUDA_VISIBLE_DEVICES=0",
        "ENV PC_MODAL_APP=pc-company-onboard",
        "ENV PC_MODAL_ENVIRONMENT=main",
    ]
    assert "/root/product_classifier/modal_app_entry.py" in source_targets
    assert "/root/product_classifier/modal_worker.py" in source_targets
    assert "/root/product_classifier/production_worker.py" in source_targets
    assert all(p.startswith("/root/product_classifier/") and "\\" not in p for p in source_targets)


def test_connect_never_grants_scope_to_old_profiles_even_with_existing_infra(tmp_path, monkeypatch):
    """Connecting to a workspace with existing AI auto-activates audited scope without uploading a file."""
    cfg_dir = tmp_path / "config"
    # Seed a legacy RC.5 placeholder profile (like PO's existing personal-rc5)
    legacy_scope = {
        "kaggle_owner": "po-local",
        "written_approval": "ADMIN-ONBOARDED",
        "provider_permitted": True,
        "data_approval": "ADMIN-DATA-APPROVED",
        "media_hosts": [HOST],
        "qwen_devices": [0],
        "max_seconds": 300,
        "provider": "modal",
        "modal_app": "pc-c05-r03-v1",
        "modal_environment": "main",
    }
    (cfg_dir / "modal-credentials").mkdir(parents=True)
    (cfg_dir / "modal-profiles.json").write_text(
        json.dumps({"personal-rc5": {"workspace": "ws-ready", "expires_at": "2099-01-01T00:00:00+00:00", "scope": legacy_scope}}),
        encoding="utf-8",
    )
    (cfg_dir / "modal-credentials" / "personal-rc5.json").write_text(
        json.dumps({"token_id": "ak-ready", "token_secret": "VALID-SECRET"}), encoding="utf-8"
    )
    # Seed a second workspace without AI infrastructure yet
    unready_scope = mo.build_profile_scope(modal_app="pc-c05-v2", modal_environment="main")
    mo.save_profile_entry(cfg_dir, profile_id="ws-empty", workspace="ws-empty", scope=unready_scope, expires_at="2099-01-01T00:00:00+00:00")
    mo.write_credentials_atomic(cfg_dir, "ws-empty", "ak-empty", "VALID-SECRET")

    secret_updates = []
    class FakeSecret:
        objects = SimpleNamespace(create=lambda *a, **kw: None)
        @staticmethod
        def from_name(*a, **kw):
            return SimpleNamespace(update=lambda payload: secret_updates.append(payload))

    fake_sdk = SimpleNamespace(Client=SimpleNamespace(from_credentials=lambda *a: SimpleNamespace(close=lambda: None)), Secret=FakeSecret)
    monkeypatch.setattr(mo, "_check_sdk_runtime", lambda sdk=None: fake_sdk)
    monkeypatch.setattr(mo, "close_client", lambda client: None)
    monkeypatch.setattr(mo, "_role_and_identity", lambda client, ws: {"workspace_id": f"ac-{ws}", "role": "owner", "actor_sha256": "a" * 64})
    monkeypatch.setattr(mo, "discover_target", lambda prof, creds: prof)

    def fake_inspect(prof, creds, **kw):
        ready = prof.workspace == "ws-ready"
        return {
            "profile_id": prof.id,
            "expected_workspace": prof.workspace,
            "actual_workspace": prof.workspace,
            "account_verified": True,
            "workspace_matches": True,
            "infrastructure_ready": ready,
            "deployment": {"app": prof.config.modal_app, "exists": ready, "run_gpu_ready": ready, "scope_fn_ready": ready},
            "environment": {"target": prof.config.modal_environment, "exists": True},
            "storage": {"all_ready": ready},
            "model_cache": {"status": "ready" if ready else "empty", "present_count": 4 if ready else 0},
        }

    monkeypatch.setattr(mo, "inspect_workspace", fake_inspect)

    def fake_connect(prof, creds, **kw):
        assert mc.is_profile_approved_for_ai(prof)
        return SimpleNamespace(
            client=SimpleNamespace(close=lambda: None),
            deployment={"app": prof.config.modal_app, "environment": prof.config.modal_environment},
            binding={"workspace": prof.workspace, "app": prof.config.modal_app, "environment": prof.config.modal_environment, "scope_sha256": mc.scope_sha(prof.config)},
            check=lambda: None,
        )

    monkeypatch.setattr(mc, "connect", fake_connect)

    engine = build_managed_modal_engine(tmp_path / "work", cfg_dir)
    with pytest.raises(mc.ConnectionError, match="APPROVAL_REQUIRED"):
        engine.change_connection("select", "personal-rc5")
    assert engine.connection_status()["state"] == "DISCONNECTED"
    assert secret_updates == []
    assert not (cfg_dir / "modal-scope-audit").exists()
    # 2. Switch to empty workspace -> fails cleanly with SETUP_REQUIRED so UI offers single 'Thiết lập AI' CTA
    engine.change_connection("disconnect")
    with pytest.raises(mc.ConnectionError, match="SETUP_REQUIRED"):
        engine.change_connection("select", "ws-empty")


def test_job_cannot_rotate_scope_and_row_fallback_preserves_ssrf_guard(tmp_path, monkeypatch):
    """Keep relative row fallback inside the previously confirmed allowlist."""
    from product_classifier import linux_worker
    from product_classifier.config import V1Config
    from product_classifier.media import MediaLoader
    from product_classifier.production_media import ApprovedMedia

    cfg_dir = tmp_path / "config"
    initial_scope = mo.build_profile_scope(
        modal_app="pc-c05-v2", modal_environment="main",
        written_approval="audit-" + "1" * 32, data_approval="audit-" + "1" * 32,
        media_hosts=(mo.AUTO_POLICY_HOST,), provider_permitted=True, require_approval=True,
    )
    mo.save_profile_entry(cfg_dir, profile_id="co", workspace="co-ws", scope=initial_scope, expires_at="2099-01-01T00:00:00+00:00")
    mo.write_credentials_atomic(cfg_dir, "co", "ak-co", "VALID-SECRET")

    submitted_payloads = []
    def fake_connect(profile, creds, **kw):
        transport = SimpleNamespace(
            client=SimpleNamespace(close=lambda: None),
            deployment={"app": profile.config.modal_app, "environment": profile.config.modal_environment},
            binding={"workspace": profile.workspace, "app": profile.config.modal_app,
                     "environment": profile.config.modal_environment, "scope_sha256": mc.scope_sha(profile.config)},
            check=lambda: None,
            require_client=lambda: None,
            submit_attempt=lambda job, data, checkpoint: (submitted_payloads.append((job, data)) or {"modal_call_id": "fc-1"}),
        )
        return transport

    monkeypatch.setattr(mc, "connect", fake_connect)

    engine = build_managed_modal_engine(tmp_path / "work", cfg_dir)
    engine.change_connection("select", "co")

    mixed_rows = [
        {"provider": "P1", "title": "Good HTTPS", "product_type": "Mug", "size": "M",
         "thumbnail": "", "designs": "https://cdn.example.com/a.png"},
        {"provider": "P2", "title": "HTTP design + HTTPS thumb", "product_type": "Tee", "size": "L",
         "thumbnail": "https://thumb.example.com/t.png", "designs": "http://legacy.example.com/old.png"},
        {"provider": "P3", "title": "Non-HTTP path", "product_type": "Cap", "size": "",
         "thumbnail": "", "designs": r"\\private\share\file.png"},
    ]
    # RC.29 (PO 2026-12-11): a new host no longer stops the submission (tests/ui/test_rc29_public_https.py); a
    # submission never rotates the scope either.
    assert engine.profiles.profiles()["co"].config == initial_scope
    engine.change_connection("disconnect")
    approved = replace(initial_scope, media_hosts=("cdn.example.com", "thumb.example.com"))
    mo.save_profile_entry(cfg_dir, profile_id="co", workspace="co-ws", scope=approved,
                          expires_at="2099-01-01T00:00:00+00:00", replace=True)
    engine.change_connection("select", "co")
    job_id = engine.start(mixed_rows, filename="mixed.csv")
    assert job_id and len(submitted_payloads) == 1
    job_doc, data_bytes = submitted_payloads[0]
    assert job_doc["media_policy"] == "auto_https_fallback"
    assert job_doc["media_hosts"] == ["cdn.example.com", "thumb.example.com"]
    # Worker validation accepts auto_https_fallback while keeping exact media_hosts/scope binding
    updated_prof = mc.ModalProfiles(cfg_dir).profiles()["co"]
    attempt_doc = dict(job_doc, execution_target="modal", remote_ref=None, remote_version=None)
    linux_worker.validate_attempt(attempt_doc, data_bytes, updated_prof.config, target="modal")

    # Meanwhile ApprovedMedia + MediaLoader strictly refuse HTTP / non-HTTP / SSRF and preserve thumbnail fallback / FAILED
    loader = MediaLoader(V1Config())
    loader.fetch_bytes = ApprovedMedia(job_doc["media_hosts"], V1Config().max_download_bytes).fetch
    row3_result = loader.load_row(2, mixed_rows[2])
    assert row3_result["artworks"] == [] and len(row3_result["errors"]) == 1
    # Private IP / loopback URL is strictly refused with MediaAccessError
    with pytest.raises(ValueError, match="outside the approved HTTPS hosts"):
        ApprovedMedia(job_doc["media_hosts"], V1Config().max_download_bytes).fetch("https://127.0.0.1/secret")
    with pytest.raises(ValueError, match="outside the approved HTTPS hosts"):
        ApprovedMedia(job_doc["media_hosts"], V1Config().max_download_bytes).fetch("http://cdn.example.com/a.png")


def test_full_4409_rows_auto_resume_conservation_and_exports_offline(tmp_path, monkeypatch):
    """One Start chains 37 verified attempts, including ambiguous claim and transient outages."""
    monkeypatch.setattr("product_classifier.local_ui.MODAL_RECOVERY_DELAYS", (0.001,) * 3)
    import csv
    from openpyxl import load_workbook

    from product_classifier.config import SOURCE_FIELDS
    from product_classifier.ui_backend import C05ProductionEngineAdapter

    total_rows = 4409
    lines = ["provider;title;product_type;size;thumbnail;designs"]
    for i in range(total_rows):
        if i < 4:
            design = f"\\\\local-share\\missing_{i}.png"
            thumb = ""
        elif i < 150:
            design = f"http://legacy-http.example/design_{i}.png"
            thumb = ""
        else:
            design = f"https://cdn.example.com/design_{i}.png"
            thumb = f"https://thumb.example.com/thumb_{i}.png"
        lines.append(f"Prov{i % 5};Product {i};Mug;M;{thumb};{design}")
    csv_bytes = ("\n".join(lines) + "\n").encode("utf-8")

    # Fake managed Modal engine inheriting C05ProductionEngineAdapter so LocalUIApp treats it as managed Modal
    class MultiAttemptOfflineModalEngine(C05ProductionEngineAdapter):
        def __init__(self, jobs_root, config_dir):
            self.jobs_root = jobs_root
            self.profiles = SimpleNamespace(directory=config_dir)
            self._rows = {}
            self._processed = {}
            self._attempts = {}
            self._batch_size = 120
            self.calls = []
            self.transitions = set()
            self.visited = []
            self._zero_progress_mode = False

        def discover_jobs(self):
            return []

        def get_job_dir(self, job_id):
            d = self.jobs_root / job_id
            d.mkdir(parents=True, exist_ok=True)
            return d

        def get_verified_artifact_fingerprint(self, job_id):
            return None

        def start(self, rows, *, max_rows=None, filename="", selection=None):
            jid = "b1b2c3d4e5f60708" if hasattr(self, "_seq") else "a1b2c3d4e5f60708"
            self._seq = True
            self._rows[jid] = rows
            self._processed[jid] = 0
            self._attempts[jid] = 1
            self.calls.append((jid, 1))
            return jid

        def resume(self, job_id, *, max_rows=None):
            attempt = self._attempts[job_id] + 1
            if attempt == 9 and "preclaim" not in self.transitions:
                self.transitions.add("preclaim")
                raise mc.ConnectionError("CONNECTION_CHECK_FAILED")
            self._attempts[job_id] = attempt
            self.calls.append((job_id, attempt))
            if attempt == 14:
                self.transitions.add("lost_submit")
                raise OSError("fixture lost submit response")
            return job_id

        def local_status(self, job_id):
            partial = (job_id, self._attempts[job_id], "verified") in self.transitions
            return {"job_id": job_id, "state": "INTERRUPTED" if partial else "STARTING",
                    "remote_state": "PARTIAL" if partial else "QUEUED", "provider": "modal",
                    "attempt": self._attempts[job_id], "row_count": len(self._rows[job_id]),
                    "processed": self._processed[job_id], "pending": len(self._rows[job_id]) - self._processed[job_id],
                    "counts": {"PER": 0, "FIX": 0, "failed": 0}, "devices": [0], "elapsed_seconds": 0.1}

        def status(self, job_id):
            total = len(self._rows[job_id])
            attempt = self._attempts[job_id]
            key = (job_id, attempt)
            if attempt in (3, 12, 27) and (*key, "outage") not in self.transitions:
                self.transitions.add((*key, "outage"))
                return dict(self.local_status(job_id), state="UNKNOWN", remote_state="UNKNOWN", processed=None)
            if (*key, "verified") not in self.transitions and not self._zero_progress_mode:
                old = self._processed[job_id]
                self._processed[job_id] = min(total, old + self._batch_size)
                self.visited.extend(range(old, self._processed[job_id]))
            self.transitions.add((*key, "verified"))
            proc = self._processed[job_id]
            done = proc >= total
            per = sum(1 for i in range(proc) if i >= 150 and i % 2 == 0)
            fix = sum(1 for i in range(proc) if i >= 150 and i % 2 == 1)
            fail = min(proc, 150)
            return {
                "job_id": job_id,
                "state": "COMPLETED" if done else "INTERRUPTED",
                "remote_state": "COMPLETED" if done else "PARTIAL",
                "provider": "modal",
                "attempt": self._attempts[job_id],
                "row_count": total,
                "processed": proc,
                "pending": total - proc,
                "counts": {"PER": per, "FIX": fix, "failed": fail},
                "devices": [0],
                "elapsed_seconds": round(self._attempts[job_id] * 0.5, 2),
            }

        def results(self, job_id):
            proc = self._processed[job_id]
            out = []
            for i in range(proc):
                if i < 150:
                    out.append({"row_index": i, "status": "failed", "classification": "", "confidence": 0.0,
                                "needs_review": True, "evidence": "HTTPS policy blocked", "media_errors": ["blocked"],
                                "artworks_analyzed": 0, "used_thumbnail": False, "model_error": ""})
                else:
                    label = "PER" if i % 2 == 0 else "FIX"
                    out.append({"row_index": i, "status": "completed", "classification": label, "confidence": 0.92,
                                "needs_review": False, "evidence": "mock", "media_errors": [],
                                "artworks_analyzed": 1, "used_thumbnail": False, "model_error": ""})
            return out

    engine = MultiAttemptOfflineModalEngine(tmp_path / "jobs", tmp_path / "cfg")
    ui_app = LocalUIApp(tmp_path / "ui_work", classification_engine=engine, engine_poll_interval=0.005)

    # 1. Validate full 4,409-row CSV with default selection (all rows)
    draft = ui_app.validate_upload("merged_designs_4409.csv", csv_bytes)
    assert len(draft.loaded.rows) == total_rows

    # 2. Start once with backend-default automatic mode.
    managed = ui_app.start_engine_job(draft.job_id)
    deadline = time.time() + 30
    while managed.active and time.time() < deadline:
        time.sleep(0.05)
    assert not managed.active
    snap = managed.to_dict()
    assert snap["state"] == "COMPLETED"
    assert snap["attempt"] == 37
    assert engine.calls == [(managed.job_id, n) for n in range(1, 38)]
    assert engine.visited == list(range(total_rows))
    assert {"preclaim", "lost_submit"} <= engine.transitions
    assert snap["processed"] == total_rows
    assert snap["counts"]["PER"] + snap["counts"]["FIX"] + snap["counts"]["failed"] == total_rows
    assert snap["counts"]["failed"] == 150
    assert snap["export_ready"] is True and snap["is_partial_export"] is False

    # 3. Verify all 5 exports & exact row conservation (4,409 rows, FAILED has empty classification)
    assert set(snap["export_files"].keys()) == {"combined_xlsx", "combined_csv", "personalized_csv", "fixed_csv", "failed_csv"}
    exports = managed.export_summary.files
    for key, path in exports.items():
        assert path.is_file() and path.stat().st_size > 0

    with exports["combined_csv"].open("r", encoding="utf-8-sig", newline="") as fh:
        combined_rows = list(csv.DictReader(fh, delimiter=";"))
    assert len(combined_rows) == total_rows
    failed_exported = [r for r in combined_rows if r["status"] == "failed"]
    assert len(failed_exported) == 150
    assert all(r["classification"] == "" for r in failed_exported)
    assert {r["classification"] for r in combined_rows if r["status"] == "completed"} == {"PER", "FIX"}

    wb = load_workbook(exports["combined_xlsx"], read_only=True)
    try:
        assert wb.active.max_row == total_rows + 1
    finally:
        wb.close()

    # 4. Zero-progress guard: if an attempt makes zero progress, auto-resume MUST stop safely instead of looping
    engine._zero_progress_mode = True
    draft2 = ui_app.validate_upload("small.csv", b"provider;title;product_type;size;thumbnail;designs\nP;T;M;S;;https://cdn.example.com/1.png\n")
    m2 = ui_app.start_engine_job(draft2.job_id)
    deadline = time.time() + 10
    while m2.active and time.time() < deadline:
        time.sleep(0.02)
    assert not m2.active
    assert m2.to_dict()["state"] == "INTERRUPTED"
    assert m2.to_dict()["attempt"] == 1
    assert m2.pause_requested


def test_rc10_modal_app_entry_disables_redundant_source_automount():
    """Packaged image already copies worker sources into /root/product_classifier; functions must not auto-mount local files/ui_assets."""
    from product_classifier import modal_app_entry

    entry = importlib.reload(modal_app_entry)
    for fn_name, fn in (("check_connection_scope", entry.check_connection_scope), ("run_gpu", entry.run_gpu)):
        local_mounts = [m for m in fn._spec_.mounts if m.is_local()]
        assert local_mounts == [], f"{fn_name} must not attach redundant local entrypoint_mounts"


def test_rc10_sanitized_modal_error_detail_and_duplicate_setup_guard(tmp_path, caplog):
    """Modal/gRPC errors surface sanitized detail (redacting secrets/paths); OSError stays hidden; concurrent start returns SETUP_BUSY."""
    from modal.exception import InvalidError

    leaky = InvalidError(
        "App deployment rejected for token ak-12345678 / as-99999999 Bearer supersecret "
        "url=https://private.corp/x email=ops@example.com path=C:\\Users\\Alice\\secret.json"
    )
    sanitized = mo._sanitize_modal_error_detail(leaky)
    assert sanitized is not None
    assert "App deployment rejected" in sanitized
    assert "ak-12345678" not in sanitized
    assert "as-99999999" not in sanitized
    assert "supersecret" not in sanitized
    assert "private.corp" not in sanitized
    assert "ops@example.com" not in sanitized
    assert "Alice" not in sanitized
    assert mo._sanitize_modal_error_detail(FileNotFoundError(r"C:\Users\Alice\local.txt")) is None

    scope = _approved_scope(app="pc-co-v2", env="main")
    profile = mo.save_profile_entry(
        tmp_path, profile_id="co-main", workspace="company-ws", scope=scope, expires_at="2099-01-01T00:00:00+00:00"
    )
    sdk, _, _ = _make_fake_sdk(workspace_map={"ak-co": "company-ws"}, envs=["main"])
    with caplog.at_level("ERROR"):
        with pytest.raises(mc.ConnectionError, match="DEPLOY_FAILED") as exc_info:
            mo.deploy_workspace_infrastructure(
                profile,
                ("ak-co", "VALID-SECRET"),
                sdk=sdk,
                workspace_lookup=lambda c: c.workspace,
                deploy_fn=lambda **kw: (_ for _ in ()).throw(leaky),
            )
    assert exc_info.value.stage == "deploy_app"
    assert exc_info.value.error_type == "InvalidError"
    assert exc_info.value.detail and "App deployment rejected" in exc_info.value.detail
    assert "ak-12345678" not in caplog.text and "supersecret" not in caplog.text

    # WorkspaceSetupManager surfaces error_detail and rejects concurrent duplicate starts with SETUP_BUSY
    gate = threading.Event()
    started = threading.Event()

    def slow_fail(prof, creds):
        started.set()
        gate.wait(timeout=5.0)
        raise mc.ConnectionError("DEPLOY_FAILED", stage="deploy_app", error_type="InvalidError", detail=sanitized)

    mgr = mo.WorkspaceSetupManager(deploy_runner=slow_fail)
    job = mgr.start(
        action="setup_ai",
        profile=profile,
        credentials=("ak-co", "VALID-SECRET"),
        confirm_workspace="company-ws",
        acknowledge_cost_and_permissions=True,
        guided_runner=slow_fail,
    )
    assert started.wait(timeout=3.0)
    with pytest.raises(mc.ConnectionError, match="SETUP_BUSY"):
        mgr.start(
            action="setup_ai",
            profile=profile,
            credentials=("ak-co", "VALID-SECRET"),
            confirm_workspace="company-ws",
            acknowledge_cost_and_permissions=True,
            guided_runner=slow_fail,
        )
    gate.set()
    deadline = time.monotonic() + 5.0
    snap = job
    while time.monotonic() < deadline:
        snap = mgr.status(job["setup_id"])
        if snap["state"] == "FAILED":
            break
        time.sleep(0.02)
    assert snap["state"] == "FAILED"
    assert snap["error_stage"] == "deploy_app"
    assert snap["error_type"] == "InvalidError"
    assert snap["error_detail"] == sanitized


def test_guided_setup_resumes_partial_state_and_status_does_not_switch_account(tmp_path, monkeypatch):
    """Partial setup skips re-deploy when app+volumes exist, hydrates attempts dict, and auto-connects on completion."""
    cfg_dir = tmp_path / "config"
    scope_a = _approved_scope(app="pc-a", env="main")
    scope_b = _approved_scope(app="pc-b", env="main")
    mo.save_profile_entry(cfg_dir, profile_id="acc-a", workspace="ws-a", scope=scope_a, expires_at="2099-01-01T00:00:00+00:00")
    mo.save_profile_entry(cfg_dir, profile_id="acc-b", workspace="ws-b", scope=scope_b, expires_at="2099-01-01T00:00:00+00:00")
    mo.write_credentials_atomic(cfg_dir, "acc-a", "ak-a", "VALID-SECRET")
    mo.write_credentials_atomic(cfg_dir, "acc-b", "ak-b", "VALID-SECRET")

    dict_hydrated = []
    secret_updated = []
    deploy_called = []
    cache_called = []
    cache_ready = {"value": False}

    class FakeDict:
        def hydrate(self):
            dict_hydrated.append(True)

    class FakeSecret:
        def update(self, payload):
            secret_updated.append(payload)

    fake_sdk = SimpleNamespace(
        Client=SimpleNamespace(from_credentials=lambda tid, tsec: SimpleNamespace(close=lambda: None)),
        Dict=SimpleNamespace(from_name=lambda name, **kw: FakeDict()),
        Secret=SimpleNamespace(
            objects=SimpleNamespace(create=lambda *a, **kw: None),
            from_name=lambda name, **kw: FakeSecret(),
        ),
    )

    def fake_inspect(profile, creds, **kw):
        return {
            "profile_id": profile.id,
            "expected_workspace": profile.workspace,
            "actual_workspace": profile.workspace,
            "account_verified": True,
            "workspace_matches": True,
            "infrastructure_ready": cache_ready["value"],
            "environment": {"target": "main", "exists": True, "available": ["main"]},
            "deployment": {"app": profile.config.modal_app, "exists": True, "run_gpu_ready": True, "scope_fn_ready": True},
            "storage": {"jobs_volume": True, "models_volume": True, "attempts_dict": bool(dict_hydrated), "all_ready": bool(dict_hydrated)},
            "model_cache": {"status": "ready" if cache_ready["value"] else "empty", "present_count": 4 if cache_ready["value"] else 0},
        }

    def fake_cache(profile, creds, **kw):
        cache_called.append(profile.id)
        cache_ready["value"] = True
        return {"inspection": fake_inspect(profile, creds)}

    def fake_connect(profile, creds, **kw):
        return SimpleNamespace(
            client=SimpleNamespace(close=lambda: None),
            deployment={"app": profile.config.modal_app, "environment": profile.config.modal_environment},
            binding={"workspace": profile.workspace, "app": profile.config.modal_app, "environment": profile.config.modal_environment},
            check=lambda: None,
        )

    monkeypatch.setattr(mo, "_check_sdk_runtime", lambda sdk=None: fake_sdk)
    monkeypatch.setattr(mo, "inspect_workspace", fake_inspect)
    monkeypatch.setattr(mo, "_role_and_identity", lambda client, ws: {"workspace_id": "ws-id", "actor_sha256": "a" * 64, "role": "owner"})
    monkeypatch.setattr(mo, "deploy_workspace_infrastructure", lambda *a, **kw: deploy_called.append(True))
    monkeypatch.setattr(mo, "bootstrap_workspace_model_cache", fake_cache)
    monkeypatch.setattr(mc, "connect", fake_connect)

    prof_b = mc.ModalProfiles(cfg_dir).profiles()["acc-b"]
    res = mo.guided_setup(prof_b, ("ak-b", "VALID-SECRET"), directory=cfg_dir, action="setup_ai")
    assert deploy_called == []  # Skipped redundant deploy because app + volumes already existed
    assert dict_hydrated == [True]
    assert len(secret_updated) == 1
    assert cache_called == ["acc-b"]
    assert res["inspection"]["model_cache"]["status"] == "ready"

    # Polling a setup result is read-only. An explicit UI selection switches connections.
    engine = build_managed_modal_engine(tmp_path / "work", cfg_dir)
    engine.change_connection("select", "acc-a")
    assert engine.connection_status()["profile_id"] == "acc-a"
    started = engine.start_workspace_setup(
        "acc-b",
        action="setup_ai",
        confirm_workspace="ws-b",
        acknowledge_cost_and_permissions=True,
        hosts=(),
        upload_sha256=None,
        expected_app="pc-b",
        expected_environment="main",
    )
    deadline = time.monotonic() + 5.0
    snap = started
    while time.monotonic() < deadline:
        snap = engine.get_workspace_setup(started["setup_id"])
        if snap["state"] == "COMPLETED":
            break
        time.sleep(0.02)
    assert snap["state"] == "COMPLETED"
    assert engine.connection_status()["profile_id"] == "acc-a"
    assert engine.change_connection("select", "acc-b")["profile_id"] == "acc-b"
    engine.change_connection("select", "acc-a")
    engine.get_workspace_setup(started["setup_id"])
    assert engine.connection_status()["profile_id"] == "acc-a"


def test_rc11_guided_setup_upgrades_outdated_worker_without_running_gpu_preflight(tmp_path, monkeypatch):
    """Outdated deployment (v4) with ready model cache triggers CPU-only redeploy and 0 GPU preflight calls."""
    from product_classifier.production import worker_compatibility_sha256

    cfg_dir = tmp_path / "config"
    scope = _approved_scope(app="pc-c05-r03-v1", env="main")
    prof = mo.save_profile_entry(cfg_dir, profile_id="personal-rc5", workspace="van21727", scope=scope, expires_at="2099-01-01T00:00:00+00:00")
    mo.write_credentials_atomic(cfg_dir, "personal-rc5", "ak-v", "VALID-SECRET")

    worker_state = {"upgraded": False, "deploy_calls": 0, "cache_calls": 0}
    expected_worker = worker_compatibility_sha256()

    class ScopeProbe:
        def remote(self, *args):
            if not worker_state["upgraded"]:
                if len(args) > 1:
                    raise TypeError("check_connection_scope() takes 1 positional argument but 2 were given")
                return True
            return len(args) == 2 and args[1] == expected_worker

    fake_sdk = SimpleNamespace(
        Client=SimpleNamespace(from_credentials=lambda tid, tsec: SimpleNamespace(close=lambda: None)),
        Function=SimpleNamespace(from_name=lambda *a, **kw: ScopeProbe()),
        Secret=SimpleNamespace(
            objects=SimpleNamespace(create=lambda *a, **kw: None),
            from_name=lambda *a, **kw: SimpleNamespace(update=lambda payload: None),
        ),
    )

    def fake_inspect(p, creds, **kw):
        return {
            "profile_id": p.id, "expected_workspace": p.workspace, "actual_workspace": p.workspace,
            "account_verified": True, "workspace_matches": True, "infrastructure_ready": True,
            "environment": {"target": "main", "exists": True, "available": ["main"]},
            "deployment": {"app": p.config.modal_app, "exists": True, "run_gpu_ready": True, "scope_fn_ready": True},
            "storage": {"jobs_volume": True, "models_volume": True, "attempts_dict": True, "all_ready": True},
            "model_cache": {"status": "ready", "present_count": 4},
        }

    def fake_deploy(p, creds, **kw):
        worker_state["deploy_calls"] += 1
        worker_state["upgraded"] = True
        return {"status": "COMPLETED"}

    def fake_cache(p, creds, **kw):
        worker_state["cache_calls"] += 1
        raise AssertionError("GPU preflight MUST NOT run when model_cache is already ready")

    def fake_connect(p, creds, **kw):
        assert kw.get("expected_worker_sha256") == expected_worker
        assert worker_state["upgraded"] is True
        return SimpleNamespace(client=SimpleNamespace(close=lambda: None), binding={})

    monkeypatch.setattr(mo, "_check_sdk_runtime", lambda sdk=None: fake_sdk)
    monkeypatch.setattr(mo, "inspect_workspace", fake_inspect)
    monkeypatch.setattr(mo, "_role_and_identity", lambda client, ws: {"workspace_id": "ws-id", "actor_sha256": "b" * 64, "role": "owner"})
    monkeypatch.setattr(mo, "deploy_workspace_infrastructure", fake_deploy)
    monkeypatch.setattr(mo, "bootstrap_workspace_model_cache", fake_cache)
    monkeypatch.setattr(mc, "connect", fake_connect)

    res = mo.guided_setup(prof, ("ak-v", "VALID-SECRET"), directory=cfg_dir, action="setup_ai")
    assert worker_state["deploy_calls"] == 1
    assert worker_state["cache_calls"] == 0
    assert res["inspection"]["model_cache"]["status"] == "ready"


def test_update_worker_only_preserves_scope_storage_and_checks_remote_attempts(tmp_path, monkeypatch):
    from modal_proto import api_pb2

    profile = mo.save_profile_entry(tmp_path, profile_id="company", workspace="company-ws",
                                    scope=_approved_scope(), expires_at="2099-01-01T00:00:00+00:00")
    profiles = (tmp_path / "modal-profiles.json").read_bytes()
    running, dep_version = 0, 4
    claim_key = "a" * 16 + "/a1"
    claim = "b" * 64
    entries = {"submit:" + claim_key: claim}
    mutations = []

    class Stub:
        async def AppList(self, req, *, retry, timeout):
            assert req.environment_name == profile.config.modal_environment and retry is None and timeout == 10
            return api_pb2.AppListResponse(apps=[api_pb2.AppListResponse.AppListItem(
                app_id="ap-one", state=api_pb2.APP_STATE_DEPLOYED, n_running_tasks=running)])

    client = SimpleNamespace(_stub=Stub(), close=lambda: None)

    def resource(name, **kwargs):
        assert kwargs == {"client": client, "environment_name": profile.config.modal_environment}
        def missing(_):
            raise FileNotFoundError()
        return SimpleNamespace(object_id=name, hydrate=lambda: None, items=entries.items, remote=probe,
                               read_file=missing, get_current_stats=lambda: SimpleNamespace(
                                   backlog=0, num_running_inputs=0, num_total_runners=0))

    def probe(*args):
        if dep_version == 4:
            raise TypeError("check_connection_scope() takes 1 positional argument but 2 were given")
        expected = (mc.scope_sha(profile.config), mo.worker_compatibility_sha256())
        return args in (expected, (*expected, mo.worker_bundle_sha256()))

    sdk = SimpleNamespace(Client=SimpleNamespace(from_credentials=lambda *args: client),
                          Function=SimpleNamespace(from_name=lambda app, name, **kw: resource(name, **kw)),
                          Dict=SimpleNamespace(from_name=resource), Volume=SimpleNamespace(from_name=resource))

    def deploy(bound, app, env):
        nonlocal dep_version
        assert bound is client and app == profile.config.modal_app and env == profile.config.modal_environment
        mutations.append("deploy")
        dep_version = 5

    def connect(saved, credentials, *, sdk, expected_worker_sha256):
        assert saved == profile and probe(mc.scope_sha(saved.config), expected_worker_sha256)
        return SimpleNamespace(client=client, worker_sha256=expected_worker_sha256,
                               worker_bundle_sha256=mo.worker_bundle_sha256(),
                               binding={"app_id": "ap-one", "deployment_version": dep_version,
                                        "scope_function_id": "check_connection_scope"})

    monkeypatch.setattr(mo, "_check_sdk_runtime", lambda: sdk)
    monkeypatch.setattr(mo, "_role_and_identity", lambda *a: None)
    monkeypatch.setattr(mo, "lookup_deployment", lambda *a: ("ap-one", dep_version))
    monkeypatch.setattr(mo, "_deploy_packaged_app", deploy)
    monkeypatch.setattr(mo, "inspect_workspace", lambda *a, **kw: {"model_cache": {"status": "ready"}})
    monkeypatch.setattr(mc, "connect", connect)
    credentials = ("ak-fixture", "as-fixture")

    for remote_state in (None, "RUNNING", "OUTPUT_READY"):
        if remote_state is not None:
            entries["run:" + claim_key] = dict(key=claim_key, input_sha256=claim, state=remote_state)
        running = 1 if remote_state == "OUTPUT_READY" else 0
        # No worker record, or RUNNING with no call to ask about: undetermined (confirmable); a container: active.
        with pytest.raises(mc.ConnectionError, match="ATTEMPT_UNVERIFIED" if running == 0 else "JOB_ACTIVE_OR_UNKNOWN"):
            mo.update_existing_worker(profile, credentials, expected_deployment=("ap-one", 4))
    with pytest.raises(mc.ConnectionError, match="DEPLOYMENT_CHANGED"):
        mo.update_existing_worker(profile, credentials, expected_deployment=("ap-one", 3))
    assert mutations == []

    running = 0
    result = mo.update_existing_worker(profile, credentials, expected_deployment=("ap-one", 4))
    assert result["deployment_version"] == 5 and mutations == ["deploy"]
    assert (tmp_path / "modal-profiles.json").read_bytes() == profiles
    assert not (tmp_path / "modal-scope-audit").exists()
