"""Section 18: a changed deployment configuration must reach the Modal image, or be reported.

Incident (job 797cff41ef1541be): the Desktop was started with PC_RECOVERY_POLICY=adaptive and PC_FAST_REUSE_MB=256,
but the deployed v17 image carried ``full`` and ``0`` (baked at its 01:53 deploy). The worker code fingerprint hashes
sources only, so it was unchanged: Update AI answered UPDATE_NOT_REQUIRED and the old image kept running. These tests
pin the repair: a digest of the baked environment, a probe that compares it, an Update AI that deploys on a
difference and verifies the result, and a Desktop without an explicit configuration that behaves exactly as before.
"""

import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from product_classifier import deploy_config as dc
from product_classifier import modal_connection as mc
from product_classifier import modal_onboarding as mo
from product_classifier.production import worker_bundle_sha256, worker_compatibility_sha256
from tests.ui.test_modal_connections import configuration
from tests.ui.test_modal_onboarding import _approved_scope

ROOT = Path(__file__).resolve().parents[2]
V17 = {"PC_ENGINE": "fast", "PC_FAST_BATCH": "12", "PC_FAST_THREADS": "24", "PC_MODAL_GPU": "L4",
       "PC_FAST_PRECISION": "bf16", "PC_FAST_KERNELS": "fla", "PC_FAST_TRITON_CACHE": "1",
       "PC_RECOVERY_POLICY": "full", "PC_FAST_REUSE_MB": "0", "PC_FAST_EARLY_FEATURES": "1",
       "PC_FAST_VERIFY_READERS": "8"}  # The environment baked into the deployed v17 image (Modal build log).
INTENDED = dict(V17, PC_RECOVERY_POLICY="adaptive", PC_FAST_REUSE_MB="256")


# --- The digest -------------------------------------------------------------------------------------------

def test_the_incident_environments_have_different_digests_but_the_same_code_fingerprint():
    assert dc.expected_sha256(V17) != dc.expected_sha256(INTENDED)
    assert worker_compatibility_sha256() == worker_compatibility_sha256()  # Sources only: blind to the env.
    import product_classifier.production as production

    source = Path(production.__file__).read_text(encoding="utf-8")
    assert "os.environ" not in source.split("def worker_compatibility_sha256")[1].split("# Fingerprints of")[0]


def test_every_baked_value_changes_the_digest_and_the_order_does_not():
    base = dc.expected_sha256(V17)
    for name, other in (("PC_RECOVERY_POLICY", "adaptive"), ("PC_FAST_REUSE_MB", "128"), ("PC_MODAL_GPU", "T4"),
                        ("PC_FAST_BATCH", "8"), ("PC_FAST_VERIFY_READERS", "4"), ("PC_FAST_EARLY_FEATURES", "0"),
                        ("PC_MODAL_WARM_SECONDS", "60"), ("PC_MODAL_CPU", "4")):
        assert dc.expected_sha256(dict(V17, **{name: other})) != base, name
    assert dc.expected_sha256(dict(reversed(list(V17.items())))) == base
    assert dc.expected_sha256({**V17, "UNRELATED": "x", "PATH": "y"}) == base  # Only baked knobs count.


def test_a_desktop_without_the_fast_engine_expresses_no_configuration():
    only_policy = {"PC_RECOVERY_POLICY": "adaptive", "PC_FAST_REUSE_MB": "256"}
    assert dc.image_environment(only_policy) == {} and dc.expected_sha256(only_policy) is None
    assert dc.expected_sha256({}) is None
    report = dc.describe(only_policy)  # The silent trap is reported, not hidden.
    assert report["applied"] == {} and set(report["ignored"]) == set(only_policy)
    assert all("PC_ENGINE=fast" in reason for reason in report["ignored"].values())


def test_invalid_values_are_reported_as_ignored_instead_of_silently_dropped():
    report = dc.describe(dict(INTENDED, PC_FAST_REUSE_MB="300", PC_FAST_BATCH="99"))
    assert "PC_FAST_REUSE_MB" not in report["applied"] and "PC_FAST_BATCH" not in report["applied"]
    assert "0/64/128/256/512" in report["ignored"]["PC_FAST_REUSE_MB"]
    assert "1-32" in report["ignored"]["PC_FAST_BATCH"]
    assert report["applied"]["PC_RECOVERY_POLICY"] == "adaptive"


def test_the_helpers_match_what_modal_app_entry_bakes():
    code = ("import json, product_classifier.modal_app_entry as e, product_classifier.deploy_config as d; "
            "print(json.dumps({'image': e.FAST_IMAGE_ENV, 'extra': e.CONFIG_IMAGE_ENV, 'fast': e._FAST_ENV, "
            "'gpu': e.GPU, 'cpu': e.BACKGROUND_CPU, 'expected': d.expected_sha256(__import__('os').environ)}))")
    base = {k: v for k, v in os.environ.items() if not k.startswith(("PC_ENGINE", "PC_FAST", "PC_MODAL", "PC_RECOVERY"))}

    def run(env):
        done = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=dict(base, PYTHONPATH="src", **env),
                              capture_output=True, text=True, timeout=120)
        assert done.returncode == 0, done.stderr[-800:]
        return json.loads(done.stdout.strip().splitlines()[-1])

    fast = run(INTENDED)
    assert fast["image"] == dc.image_environment(INTENDED) and fast["fast"] == dc.choices(INTENDED)
    assert fast["extra"] == {dc.CONFIG_ENV: dc.expected_sha256(INTENDED)} == {dc.CONFIG_ENV: fast["expected"]}
    assert run(V17)["extra"] != fast["extra"]
    default = run({})
    assert default["image"] == {} and default["extra"] == {} and default["expected"] is None  # Image unchanged.
    assert (default["gpu"], default["cpu"]) == ("T4", 2.0)


def test_the_deployed_probe_compares_the_baked_digest_and_only_when_asked():
    """Runs the real worker-side function with a fabricated image environment."""
    script = r"""
import dataclasses, json, os, sys
sys.path[:0] = ["src", "."]
from tests.ui.test_modal_onboarding import _approved_scope
from product_classifier import modal_connection as mc
cfg = _approved_scope()
data = {k: (list(v) if isinstance(v, tuple) else v) for k, v in dataclasses.asdict(cfg).items()}
os.environ.update(C05_MODAL_ADMIN_JSON=json.dumps(data, default=str), PC_MODAL_APP=cfg.modal_app,
                  PC_MODAL_ENVIRONMENT=cfg.modal_environment)
import product_classifier.modal_app_entry as e
from product_classifier.production import worker_compatibility_sha256 as worker, worker_bundle_sha256 as bundle
probe, scope = e.check_connection_scope._raw_f_, mc.scope_sha(cfg)
baked = e.CONFIG_IMAGE_ENV.get("PC_DEPLOY_CONFIG_SHA256")
os.environ.update(e.CONFIG_IMAGE_ENV)  # What Modal does with the image environment inside the container.
print(json.dumps({"two_args": probe(scope, worker()), "three_args": probe(scope, worker(), bundle()),
                  "match": probe(scope, worker(), None, baked), "other": probe(scope, worker(), None, "0" * 64),
                  "no_worker": probe(scope, None, None, baked), "no_worker_plain": probe(scope),
                  "bad_type": probe(scope, worker(), None, 5)}))
"""
    base = {k: v for k, v in os.environ.items() if not k.startswith(("PC_ENGINE", "PC_FAST", "PC_MODAL", "PC_RECOVERY"))}

    def run(env):
        done = subprocess.run([sys.executable, "-c", script], cwd=ROOT, env=dict(base, PYTHONPATH="src", **env),
                              capture_output=True, text=True, timeout=120)
        assert done.returncode == 0, done.stderr[-800:]
        return json.loads(done.stdout.strip().splitlines()[-1])

    # The released two- and three-argument calls behave as before on both kinds of image.
    for env in (INTENDED, {}):
        got = run(env)
        assert got["two_args"] is True and got["three_args"] is True and got["no_worker_plain"] is True
        assert got["other"] is False and got["bad_type"] is False
    # A digest is meaningless without the worker fingerprint it qualifies.
    assert run(INTENDED)["no_worker"] is False
    assert run(INTENDED)["match"] is True
    # A default image carries no digest, so every digest the Desktop could expect ("other" above) is refused.


# --- Client: connect, Update AI --------------------------------------------------------------------------

def _connect_fixture(deployed_digest):
    cfg = configuration()
    calls = []

    class Client:
        @classmethod
        def from_credentials(cls, tid, tsec):
            client = SimpleNamespace(workspace=tid, closed=False)
            client.close = lambda: setattr(client, "closed", True)
            return client

    class Handle:
        def __init__(self, object_id):
            self.object_id = object_id

        def hydrate(self):
            return None

        def remote(self, *args):
            calls.append(args)
            scope, worker = args[0], (args[1] if len(args) > 1 else None)
            config = args[3] if len(args) > 3 else None
            return (scope == mc.scope_sha(cfg) and worker in (None, worker_compatibility_sha256())
                    and (config is None or config == deployed_digest))

    sdk = SimpleNamespace(
        Client=Client,
        Function=SimpleNamespace(from_name=lambda app, fn, *, environment_name, client: Handle(f"fu-{fn}")),
        Volume=SimpleNamespace(from_name=lambda name, *, environment_name, client: Handle(f"vo-{name}")),
        Dict=SimpleNamespace(from_name=lambda name, *, environment_name, client: Handle(f"di-{name}")))
    profile = mc.Profile(id="company-a", workspace="company-a", config=cfg,
                         expires_at=mc.datetime(2099, 1, 1, tzinfo=mc.timezone.utc))

    def connect(**kwargs):
        return mc.connect(profile, ("company-a", "PRIVATE-FIXTURE"), sdk=sdk, workspace_lookup=lambda c: c.workspace,
                          deployment_lookup=lambda c, a, e: ("ap-1", 17),
                          expected_worker_sha256=worker_compatibility_sha256(), **kwargs)

    return connect, calls


def test_connect_without_an_expected_configuration_makes_no_extra_probe():
    connect, calls = _connect_fixture(deployed_digest="whatever")
    mc.close_client(connect().client)
    assert all(len(args) <= 2 for args in calls) and calls  # Exactly the released probe calls.


def test_connect_accepts_the_matching_configuration_and_rejects_a_different_one_with_an_actionable_message():
    deployed = dc.expected_sha256(V17)
    connect, calls = _connect_fixture(deployed)
    mc.close_client(connect(expected_config_sha256=deployed).client)
    assert any(len(args) == 4 and args[3] == deployed for args in calls)
    with pytest.raises(mc.ConnectionError) as caught:
        connect(expected_config_sha256=dc.expected_sha256(INTENDED))
    error = caught.value
    assert error.code == "WORKER_VERSION_MISMATCH" and error.stage == "deploy_config"  # Update AI is offered.


def test_the_mismatch_message_names_the_variables_and_leaks_nothing_else(monkeypatch):
    for name in list(os.environ):
        if name.startswith("PC_"):
            monkeypatch.delenv(name)
    for name, value in dict(INTENDED, PC_FAST_REUSE_MB="300", SECRET_TOKEN="do-not-print").items():
        monkeypatch.setenv(name, value)
    detail = mc.config_mismatch_error().detail
    assert "PC_RECOVERY_POLICY=adaptive" in detail and "Cập nhật AI" in detail
    assert "PC_FAST_REUSE_MB" in detail and "bị bỏ qua" in detail  # The invalid 300 is called out.
    assert "do-not-print" not in detail and "SECRET" not in detail


def test_reconcile_only_connections_do_not_demand_a_matching_configuration():
    connect, _ = _connect_fixture(dc.expected_sha256(V17))
    transport = connect(reconcile_only=True, expected_config_sha256=dc.expected_sha256(INTENDED))
    assert transport.reconcile_only  # Observing an existing attempt is never blocked by a config difference.
    mc.close_client(transport.client)


def test_local_ui_returns_the_configuration_detail_to_the_client():
    source = (ROOT / "src/product_classifier/local_ui.py").read_text(encoding="utf-8")
    assert 'exc.stage in ("update_guard", "deploy_config")' in source


class Deployment:
    """An in-memory Modal deployment whose image carries a baked digest (None = default image)."""

    def __init__(self, digest, *, takes_config=True):
        self.digest, self.version, self.deploys, self.takes_config, self.calls = digest, 17, 0, takes_config, []

    def deploy(self, desktop_digest):
        self.deploys += 1
        self.version += 1
        if self.takes_config:
            self.digest = desktop_digest


def _update(monkeypatch, tmp_path, deployment, desktop_env):
    cfg = _approved_scope()
    profile = SimpleNamespace(id="company", workspace="company-ws", config=cfg)
    scope = mc.scope_sha(cfg)

    class Handle:
        def __init__(self, name, client, versioned):
            # Functions get a new id with each deployment; the attempts Dict and the Volumes keep theirs.
            self.name, self.client = name, client
            self.object_id = f"{name}-{deployment.version}" if versioned else name

        def hydrate(self):
            return None

        def remote(self, *args):
            deployment.calls.append(args)
            worker = args[1] if len(args) > 1 else None
            bundle = args[2] if len(args) > 2 else None
            config = args[3] if len(args) > 3 else None
            return (args[0] == scope and worker in (None, worker_compatibility_sha256())
                    and bundle in (None, worker_bundle_sha256()) and (config is None or config == deployment.digest))

    def resource(name, *function, client, environment_name):
        return Handle(function[0] if function else name, client, versioned=bool(function))

    sdk = SimpleNamespace(__name__="modal", exception=SimpleNamespace(NotFoundError=KeyError),
                          Client=SimpleNamespace(from_credentials=lambda *a: SimpleNamespace(close=lambda: None)),
                          Function=SimpleNamespace(from_name=resource), Volume=SimpleNamespace(from_name=resource),
                          Dict=SimpleNamespace(from_name=resource))
    for name in list(os.environ):
        if name.startswith("PC_"):
            monkeypatch.delenv(name)
    for name, value in desktop_env.items():
        monkeypatch.setenv(name, value)
    desktop_digest = dc.expected_sha256(desktop_env)
    identity = lambda *args: ("ap-company", deployment.version)
    monkeypatch.setattr(mo, "_require_workspace_setup_approval", lambda profile: None)
    monkeypatch.setattr(mo, "_check_sdk_runtime", lambda: sdk)
    monkeypatch.setattr(mo, "_role_and_identity", lambda *args: None)
    monkeypatch.setattr(mo, "lookup_deployment", identity)
    monkeypatch.setattr(mo, "_assert_update_idle", lambda *args, **kwargs: None)
    monkeypatch.setattr(mo, "_deploy_packaged_app", lambda *args: deployment.deploy(desktop_digest))
    monkeypatch.setattr(mo, "inspect_workspace", lambda *args, **kwargs: {"profile_id": "company"})
    monkeypatch.setattr(mc, "connect", lambda *args, **kwargs: SimpleNamespace(
        binding={"app_id": "ap-company", "deployment_version": deployment.version,
                 "scope_function_id": f"{mo.SCOPE_FUNCTION}-{deployment.version}"},
        worker_sha256=worker_compatibility_sha256(), worker_bundle_sha256=worker_bundle_sha256(), client=None))
    verified = []
    result = mo.update_existing_worker(profile, ("ak", "secret"), expected_deployment=("ap-company", 17),
                                       on_verified=lambda transport, inspection: verified.append(inspection))
    return result, verified


def test_update_ai_deploys_when_only_the_environment_changed_and_verifies_it_took_effect(monkeypatch, tmp_path):
    deployment = Deployment(dc.expected_sha256(V17))  # The incident: same code, image baked with ``full``.
    result, verified = _update(monkeypatch, tmp_path, deployment, INTENDED)
    assert deployment.deploys == 1 and result["deployment_version"] == 18 and verified
    assert deployment.digest == dc.expected_sha256(INTENDED)  # The image now carries ``adaptive`` / 256.
    assert any(len(args) == 4 and args[3] == dc.expected_sha256(INTENDED) for args in deployment.calls)


def test_update_ai_still_reports_not_required_when_code_and_configuration_match(monkeypatch, tmp_path):
    deployment = Deployment(dc.expected_sha256(INTENDED))
    with pytest.raises(mc.ConnectionError, match="^UPDATE_NOT_REQUIRED$"):
        _update(monkeypatch, tmp_path, deployment, INTENDED)
    assert deployment.deploys == 0


def test_update_ai_is_unchanged_for_a_desktop_without_an_explicit_configuration(monkeypatch, tmp_path):
    deployment = Deployment(dc.expected_sha256(V17))
    with pytest.raises(mc.ConnectionError, match="^UPDATE_NOT_REQUIRED$"):
        _update(monkeypatch, tmp_path, deployment, {})  # Nothing to compare: never overwrite a deployed setup.
    assert deployment.deploys == 0 and all(len(args) <= 3 for args in deployment.calls)


def test_a_deployment_that_did_not_take_the_configuration_fails_loudly(monkeypatch, tmp_path):
    deployment = Deployment(dc.expected_sha256(V17), takes_config=False)
    with pytest.raises(mc.ConnectionError) as caught:
        _update(monkeypatch, tmp_path, deployment, INTENDED)
    assert caught.value.code == "WORKER_VERSION_MISMATCH" and caught.value.stage == "deploy_config"
    assert deployment.deploys == 1


# --- Worker: effective configuration is logged ------------------------------------------------------------

def test_the_worker_logs_its_effective_configuration_once_per_job(monkeypatch, capsys):
    from product_classifier import modal_background

    for name in list(os.environ):
        if name.startswith("PC_"):
            monkeypatch.delenv(name)
    for name, value in dict(V17, **{dc.CONFIG_ENV: dc.expected_sha256(V17)}, SECRET_TOKEN="do-not-print").items():
        monkeypatch.setenv(name, value)
    modal_background._print_effective_config()
    line = capsys.readouterr().out.strip()
    assert line.startswith("PC_FAST_CONFIG ")
    payload = json.loads(line.split(" ", 1)[1])
    assert payload["recovery_policy"] == "full" and payload["reuse_mb"] == "0"
    assert payload["baked_sha256"] == dc.expected_sha256(V17)
    assert payload["env"]["PC_RECOVERY_POLICY"] == "full" and "do-not-print" not in line


def test_the_desktop_configuration_is_written_to_the_log_on_update_and_connect(monkeypatch, tmp_path, caplog):
    import logging

    deployment = Deployment(dc.expected_sha256(V17))
    with caplog.at_level(logging.INFO):
        _update(monkeypatch, tmp_path, deployment, dict(INTENDED, PC_FAST_REUSE_MB="300"))
    text = " | ".join(record.getMessage() for record in caplog.records)
    assert "Update AI: deploy_config=" in text and '"PC_RECOVERY_POLICY": "adaptive"' in text
    assert "PC_FAST_REUSE_MB" in text and "value is not one of" in text  # The invalid value is visible afterwards.
    assert "configuration differs from the Desktop's; deploying" in text
    caplog.clear()
    with caplog.at_level(logging.INFO):
        dc.log_desktop_configuration({}, logging.getLogger("x"), "Connect")
    assert "Connect: deploy_config=none" in caplog.text
