"""scripts/rc28_restore_v22_scope.py on synthetic profiles: exact previous scope, dry-run writes nothing."""
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from product_classifier import modal_connection as mc
from product_classifier import modal_onboarding as mo
from product_classifier.production import worker_compatibility_sha256
from product_classifier.production_recovery import PUBLIC_HTTPS

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("rc28_restore", ROOT / "scripts" / "rc28_restore_v22_scope.py")
restore = importlib.util.module_from_spec(spec)
spec.loader.exec_module(restore)

HOSTS = ("cdn.example.com", "img.example.net")


class Secret:
    payloads = []

    @classmethod
    def from_name(cls, name, *, environment_name, client):
        assert name == "pc-c05-v2-scope" and environment_name == "main"
        return cls()

    def update(self, payload):
        Secret.payloads.append(json.loads(payload["C05_MODAL_ADMIN_JSON"]))


@pytest.fixture
def switched(tmp_path, monkeypatch):
    scope = mo.build_profile_scope(modal_app="pc-c05-v2", modal_environment="main", written_approval="audit-" + "1" * 32,
                                   data_approval="audit-" + "1" * 32, media_hosts=HOSTS, provider_permitted=True,
                                   require_approval=True)
    profile = mo.save_profile_entry(tmp_path, profile_id="co", workspace="co-ws", scope=scope,
                                    expires_at="2099-01-01T00:00:00+00:00")
    mo.write_credentials_atomic(tmp_path, "co", "ak-co", "VALID-SECRET")
    Secret.payloads = []
    mo.switch_to_public_https(object(), SimpleNamespace(Secret=Secret), profile, tmp_path,
                              {"role": "owner"}, via="update_ai")
    Secret.payloads = []
    monkeypatch.setattr(mo, "_role_and_identity", lambda client, workspace: {"role": "owner"})
    return tmp_path, scope


def sdk(calls):
    class Probe:
        def remote(self, scope, worker=None, bundle=None):
            calls.append((scope, worker))
            return scope == mc.scope_sha(calls_scope[0]) and worker in (None, worker_compatibility_sha256())

    calls_scope = []
    return SimpleNamespace(Secret=Secret, Client=SimpleNamespace(from_credentials=lambda *a: SimpleNamespace()),
                           Function=SimpleNamespace(from_name=lambda *a, **k: Probe())), calls_scope


def test_dry_run_reads_only_and_prints_no_host(switched, capsys):
    directory, scope = switched
    before = sorted(p.name for p in directory.rglob("*"))
    assert restore.main(["--config-dir", str(directory)]) == 0
    out = capsys.readouterr().out
    assert "DRY-RUN" in out and "host list of 2 hosts" in out and "public_https" in out
    assert not any(host in out for host in HOSTS) and "VALID-SECRET" not in out
    assert "modal app rollback pc-c05-v2 v22 --env main" in out
    assert sorted(p.name for p in directory.rglob("*")) == before and not Secret.payloads


def test_apply_restores_the_exact_previous_scope_then_probes_it(switched):
    directory, scope = switched
    calls = []
    fake, expected = sdk(calls)
    expected.append(scope)
    p = restore.plan(directory)
    with pytest.raises(restore.RestoreError, match="WORKSPACE_NOT_CONFIRMED"):
        restore.apply(p, sdk=fake, confirm_workspace="other", config_dir=directory)
    assert not Secret.payloads
    result = restore.apply(p, sdk=fake, confirm_workspace="co-ws", config_dir=directory)
    assert Secret.payloads == [json.loads(json.dumps(mo.asdict(scope)))]
    assert result["worker_sha256"] == worker_compatibility_sha256()
    assert mc.ModalProfiles(directory).profiles()["co"].config == scope
    record = json.loads((directory / "modal-scope-audit" / f"{result['audit_id']}.json").read_text(encoding="utf-8"))
    assert record["kind"] == "media_policy_restore" and record["scope_sha256"] == mc.scope_sha(scope)
    assert restore.plan(directory)["local_state"] == "already_restored_locally"


def test_a_tampered_audit_record_is_refused_before_anything_is_written(switched):
    directory, _ = switched
    [path] = list((directory / "modal-scope-audit").glob("audit-*.json"))
    record = json.loads(path.read_text(encoding="utf-8"))
    path.write_text(json.dumps(dict(record, previous_media_hosts=["evil.example.com"])), encoding="utf-8")
    with pytest.raises(restore.RestoreError, match="PREVIOUS_SCOPE_MISMATCH"):
        restore.plan(directory)


def test_nothing_to_restore_without_a_switch(tmp_path):
    with pytest.raises(restore.RestoreError, match="NO_MEDIA_POLICY_RECORD"):
        restore.plan(tmp_path)
    assert restore.main(["--config-dir", str(tmp_path)]) == 2
