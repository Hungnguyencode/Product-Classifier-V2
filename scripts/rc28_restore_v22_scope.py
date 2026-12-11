"""Undo the media-policy switch of Cập nhật AI (docs/RC28_HANDOVER_VI.md, section 00.7), before a rollback to v22.

Dry-run by default: reads only the local Desktop config, changes nothing, prints no host name.

--apply --confirm-workspace <workspace> does, in this order:
  1. checks the Owner/Manager role on that workspace (the same check as Cập nhật AI);
  2. writes an audit record (kind media_policy_restore);
  3. writes the Modal Secret <app>-scope back to the exact previous scope. The restored scope hash must equal the
     audit record's previous_scope_sha256, so the host list cannot drift;
  4. confirms it with one CPU scope probe (check_connection_scope; no GPU, no data);
  5. saves the local profile.
It never deploys and never rolls back: the Modal CLI rollback commands are printed for the operator.
The Secret goes back first, on purpose: v23 runs a host list exactly as v22, so no moment exists where v22 runs
with the public policy (which would refuse every image).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import uuid
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from product_classifier import modal_onboarding as mo  # noqa: E402
from product_classifier.modal_backend import SCOPE_FUNCTION  # noqa: E402
from product_classifier.modal_connection import (ModalProfiles, close_client, scope_sha,  # noqa: E402
                                                 verify_scope_and_worker)
from product_classifier.production import worker_compatibility_candidates  # noqa: E402
from product_classifier.production_recovery import is_public_https  # noqa: E402

V22 = "712edee498d64c7a80fbd99412f1aef39e1742c36b8c4765909ef5fac3ea243b"


class RestoreError(RuntimeError):
    pass


def default_config_dir():
    return Path(os.environ.get("LOCALAPPDATA", "")) / "ProductClassifierV2" / "config"


def media_policy_records(config_dir):
    records = []
    for path in sorted((Path(config_dir) / "modal-scope-audit").glob("audit-*.json")):
        record = json.loads(path.read_text(encoding="utf-8"))
        if record.get("kind") == "media_policy":
            records.append(record)
    return sorted(records, key=lambda record: record["confirmed_at"])


def plan(config_dir, audit_id=None):
    records = media_policy_records(config_dir)
    if audit_id:
        records = [record for record in records if record["id"] == audit_id]
    if not records:
        raise RestoreError("NO_MEDIA_POLICY_RECORD: Cập nhật AI has not switched any scope on this machine")
    audit = records[-1]
    profiles = ModalProfiles(config_dir).profiles()
    profile = profiles.get(audit["profile_id"])
    if profile is None:
        raise RestoreError("PROFILE_NOT_FOUND")
    cfg = profile.config
    if (profile.workspace, cfg.modal_app, cfg.modal_environment) != (
            audit["workspace"], audit["app"], audit["environment"]):
        raise RestoreError("BINDING_CHANGED: the profile no longer names the audited workspace/app/environment")
    previous = tuple(audit["previous_media_hosts"])
    if not previous or is_public_https(previous):
        raise RestoreError("NO_PREVIOUS_LIST")
    restored = replace(cfg, media_hosts=previous)
    if scope_sha(restored) != audit["previous_scope_sha256"]:
        raise RestoreError("PREVIOUS_SCOPE_MISMATCH: the rebuilt scope is not the audited one; nothing is written")
    current = scope_sha(cfg)
    if current == audit["scope_sha256"]:
        state = "public_https"
    elif current == audit["previous_scope_sha256"]:
        state = "already_restored_locally"
    else:
        raise RestoreError("PROFILE_CHANGED: the local scope is neither the switched nor the previous one")
    return {"audit": audit, "profile": profile, "restored": replace(profile, config=restored), "local_state": state,
            "current_scope_sha256": current, "restored_scope_sha256": audit["previous_scope_sha256"]}


def describe(p):
    audit, profile = p["audit"], p["profile"]
    cfg = profile.config
    return "\n".join([
        f"audit record        : {audit['id']} (switched {audit['confirmed_at']}, via {audit.get('via')})",
        f"workspace / app / env: {profile.workspace} / {cfg.modal_app} / {cfg.modal_environment}",
        f"local scope now     : {p['local_state']} ({p['current_scope_sha256'][:12]}…)",
        f"restore to          : host list of {len(audit['previous_media_hosts'])} hosts "
        f"(scope {p['restored_scope_sha256'][:12]}…, checked against the audit record)",
        f"approval end        : {profile.expires_at.isoformat()} (unchanged)",
    ])


def rollback_commands(app, env):
    return "\n".join([
        f"modal container list --env {env}                 # must be empty: no job running",
        f"modal app history {app} --env {env}              # note the current version (v23 = worker bc677a2a…)",
        f"modal app rollback {app} v22 --env {env}         # v22 = worker 712edee4…",
        f"modal app history {app} --env {env}              # the newest version is a copy of v22",
    ])


def apply(p, *, sdk, confirm_workspace, config_dir):
    profile, restored = p["profile"], p["restored"]
    if confirm_workspace != profile.workspace:
        raise RestoreError("WORKSPACE_NOT_CONFIRMED")
    cfg = profile.config
    client = sdk.Client.from_credentials(*ModalProfiles(config_dir).credentials(profile))
    try:
        identity = mo._role_and_identity(client, profile.workspace)  # Owner/Manager on this very workspace.
        now = datetime.now(timezone.utc)
        record_id = "audit-" + uuid.uuid4().hex
        record = {"id": record_id, "kind": "media_policy_restore", "restores": p["audit"]["id"],
                  "confirmed_at": now.isoformat(), "workspace": profile.workspace, "profile_id": profile.id,
                  "app": cfg.modal_app, "environment": cfg.modal_environment, "approval": cfg.written_approval,
                  "expires_at": profile.expires_at.isoformat(), "media_hosts": list(restored.config.media_hosts),
                  "previous_scope_sha256": p["current_scope_sha256"],
                  "scope_sha256": p["restored_scope_sha256"], **(identity or {})}
        mo._atomic_write_text(Path(config_dir) / "modal-scope-audit" / f"{record_id}.json",
                              json.dumps(record, indent=2))
        secret = sdk.Secret.from_name(f"{cfg.modal_app}-scope", environment_name=cfg.modal_environment, client=client)
        secret.update(mo._scope_payload(restored))
        probe = sdk.Function.from_name(cfg.modal_app, SCOPE_FUNCTION, environment_name=cfg.modal_environment,
                                       client=client)
        worker = verify_scope_and_worker(probe, p["restored_scope_sha256"], worker_compatibility_candidates())
        mo.save_profile_entry(config_dir, profile_id=profile.id, workspace=profile.workspace, scope=restored.config,
                              expires_at=profile.expires_at.isoformat(), replace=True)
        return {"audit_id": record_id, "worker_sha256": worker}
    finally:
        close_client(client)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--config-dir", type=Path, default=default_config_dir())
    parser.add_argument("--audit-id", help="a media_policy audit record id (default: the newest)")
    parser.add_argument("--apply", action="store_true", help="write the Secret back (default: dry-run)")
    parser.add_argument("--confirm-workspace", help="required with --apply: the workspace name, typed out")
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # Windows consoles default to a legacy code page.
    try:
        p = plan(args.config_dir, args.audit_id)
    except RestoreError as exc:
        print(f"STOP: {exc}")
        return 2
    print(describe(p))
    cfg = p["profile"].config
    if not args.apply:
        print("\nDRY-RUN: nothing was written. To restore the Secret (step 1), run again with "
              f"--apply --confirm-workspace {p['profile'].workspace}")
    else:
        import modal

        result = apply(p, sdk=modal, confirm_workspace=args.confirm_workspace, config_dir=args.config_dir)
        print(f"\nSecret restored and confirmed by the scope probe (worker {result['worker_sha256'][:12]}…), "
              f"local profile saved, audit {result['audit_id']}.")
    print("\nStep 2, rollback (Modal CLI, run by the operator):\n" + rollback_commands(cfg.modal_app,
                                                                                       cfg.modal_environment))
    print("\nStep 3: in the Desktop press Kết nối lại; expect CONNECTED on worker 712edee4… (v22).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
