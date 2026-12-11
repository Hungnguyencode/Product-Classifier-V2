"""General remote classification API using the C03 lifecycle and C04 engine."""

import argparse
import json
import logging
import os
import re
import sqlite3
import time
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from zipfile import BadZipFile, ZipFile

from . import user_messages
from .config import SOURCE_FIELDS
from .engine_v2 import _lease
from .io import export_results, read_products
from .production_artifacts import ARTIFACT_LIMIT, SCOPE, SQLITE, read_artifact
from .production_media import approved_target
from .remote import SLUG, KaggleBackend, RemoteError, _prepare, _script_source, kaggle_cli
from .remote_artifacts import json_bytes, sha256
from .runtime_v2 import RuntimeConfig

INPUT_LIMIT = 8 * 1024 * 1024
ABANDON_FILE = "abandoned.json"  # Sidecar of one job folder; job.json and every result archive stay untouched.
WORKER_MODULES = (
    "__init__", "config", "dataset", "engine", "checkpoint", "classifier", "evidence", "media",
    "captions", "prompt", "qwen", "classifier_v2", "policy_v2", "engine_v2", "runtime_v2", "profile_v2",
    "remote_artifacts", "production_artifacts", "production_media", "quality_v21",
    "fast_v2/__init__", "fast_v2/cache", "fast_v2/batching", "fast_v2/router", "fast_v2/classifier",
    "fast_v2/engine", "fast_v2/staged",
)
HOST = r"(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{0,61}[a-z0-9]"


@dataclass(frozen=True)
class ProductionConfig:
    kaggle_owner: str
    written_approval: str = ""
    provider_permitted: bool = False
    data_approval: str = ""
    media_hosts: tuple[str, ...] = ()
    qwen_devices: tuple[int, ...] = (0,)
    max_seconds: int = 1800
    provider: str = "kaggle"
    modal_app: str = ""
    modal_environment: str = ""

    def __post_init__(self):
        if not isinstance(self.kaggle_owner, str) or not re.fullmatch(SLUG, self.kaggle_owner):
            raise ValueError("Invalid Kaggle owner")
        if not all(isinstance(value, str) for value in (self.written_approval, self.data_approval)):
            raise ValueError("Approval references must be strings")
        if type(self.provider_permitted) is not bool or type(self.max_seconds) is not int or not 1 <= self.max_seconds <= 3600:
            raise ValueError("Invalid provider permission or attempt budget")
        if not isinstance(self.media_hosts, (list, tuple)) or any(
            not isinstance(host, str) or not re.fullmatch(HOST, host) for host in self.media_hosts
        ):
            raise ValueError("Use exact, lowercase HTTPS hostnames")
        if not isinstance(self.qwen_devices, (tuple, list)):
            raise ValueError("GPU devices must be an array")
        devices = tuple(self.qwen_devices)
        RuntimeConfig(qwen_devices=devices)
        if self.provider not in ("kaggle", "modal"):
            raise ValueError("Unsupported production provider")
        if self.provider == "modal":
            from .modal_backend import PROCESSING_LIMIT

            if (devices != (0,) or self.max_seconds > PROCESSING_LIMIT
                    or any(not isinstance(value, str) or not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,49}", value)
                           for value in (self.modal_app, self.modal_environment))):
                raise ValueError("Modal requires app, environment, CUDA:0 and a bounded processing budget")
        object.__setattr__(self, "media_hosts", tuple(sorted(set(self.media_hosts))))
        object.__setattr__(self, "qwen_devices", devices)

    @classmethod
    def load(cls, path):
        data = json.loads(Path(path).read_bytes())
        try:
            return cls(**data)
        except TypeError:
            raise ValueError("Unknown or missing production admin configuration fields") from None

    def is_authorized(self):
        return bool(self.written_approval.strip() and self.data_approval.strip()
                    and self.provider_permitted is True and self.media_hosts)


def _worker_files():
    source = Path(__file__).parent
    files = {f"product_classifier/{name}.py": (source / f"{name}.py").read_text(encoding="utf-8")
             for name in WORKER_MODULES}
    files["c05_worker.py"] = (source / "production_worker.py").read_text(encoding="utf-8")
    return files


def worker_compatibility_sha256():
    """Fingerprint the worker and the deployed background protocol."""
    files = dict(_worker_files())
    source = Path(__file__).parent
    # The Modal worker also runs these opt-in fast modules; fingerprint them so a stale deployment is detected.
    for name in ("linux_worker", "modal_app_entry", "modal_background", "production_recovery", "deploy_config",
                 "fast_v2/setup", "fast_v2/media", "fast_v2/precision", "fast_v2/triton_cache", "fast_v2/recovery",
                 "fast_v2/prewarm", "fast_v2/warm", "fast_v2/fault", "fast_v2/telemetry"):
        files[f"product_classifier/{name}.py"] = (source / f"{name}.py").read_text(encoding="utf-8")
    return sha256(json_bytes(files))


# Fingerprints of previously released workers that speak the current client protocol. The deployed worker
# still verifies its own source against the value the client pins, so this only widens the pinned set.
# RC.15/v6 and RC.19/v7 share one frozen C05 bundle.
LEGACY_WORKER_SHA256 = (
    "2e89ace69f2b12fc33683d783e20196d52221cb2d38e56fe3e817c19e2daab1e",
    "6f19bf4020fe2b4864b16c588390b163d055d547bd769714f66dc76332429d6c",
    "b7ed3f86a0035fab524c168b95d20d11856af1539c2afc334d9e8f1cdc532603",
    "a350afa33f1815f44e463efe0a0c8b4fac9617f6e0c0745be850257353699dfd",
    # RC.25 (before the opt-in fast engine joined the worker bundle).
    "39f90a4ee65a732ce7bb487b6d9b3f47b0013f30a2fb6157d691533f3c73f4bd",
    # Fast V2 "v13" (batch 12, parallel setup), deployed and used for the 21- and 816-row production runs.
    "b18d732ff1563cf60061cd87dbf1fc76326b64e3ba4103bb88999d13e4c86e8e",
    # Fast V2 "v14" (L4 + bf16 + fla, media 12/4), deployment version 14, used for the L4 21- and 816-row runs.
    "dbafcdf744d1aa2975f67d328a7dd010b59d07dcdc6ae01d5e8701312e7deb7f",
    # Fast V2 "v15" (v14 + window carry, concurrent large downloads, Triton cache), deployment version 15.
    "7622da773e5f8727c1167ddd241823239b75505a57d88293728030ebb8e242ca",
    # Fast V2 "v16" (v15 + Intelligent Recovery, Triton cache format 2), deployment version 16.
    "a57964bb048e88f2d1426163dea16c42dae463e28bfed3d942b89c86a408d4ec",
    # Fast V2 "v17" (L4 low latency: staged setup, parallel weight hashing), deployment version 17.
    "a01c373270ec10fa35060b4af32f8c4c1d0bf3f5903c97bd57d2fd19c7b6947a",
    # Fast V2 "v18" (v17 + deploy-config digest, adaptive Recovery, reuse 256), deployment version 18: the proven
    # production baseline of section 19 (R21 50.0 s, 816 rows 12m34s).
    "c88b4c152c93d1f6f0fc5b70f1978b767d33fef3c760a9912876ede28c3322c4",
    # Fast V2 "v19" (v18 + host-aware dispatch + Content-Length precheck), deployment version 19, the measured
    # release baseline of section 20 (R21 47.8 s, 816 rows 9m12s). Section 20 changed only Desktop-side profile data
    # out of the fingerprinted deploy_config.py: every module the worker executes is byte-identical to v19.
    "72e3b2e8f1f5eed4a98f82400e9eabf1165e0605ec0af8909037f252c0c6dd9a",
    # RC.26 ("v20", policy v2-po-direction-1). Its jobs cannot continue on the RC.27 worker: finish them first.
    "4cd1b489595ff1fbfd9b58bf2f7ff031fd4a2d13097f8291b22e8a27f55f399b",
    # RC.27 (deployment v21, policy C). RC.28 research changed only Modal-side modules (telemetry, opt-in parallel
    # scope check and kernel prewarm): RC.27 jobs, paused ones included, keep their bundle and resume on the new worker.
    "997bf661a107c00877ee01dfd4557b63ef79ba1b875baa2a29c51e06939d1109",
    # RC.28 (deployment v22, policy C). RC.29 changed only Modal-side modules (public HTTPS media policy, blocked-row
    # reasons); the job bundle is unchanged, so this Desktop still submits to v22 (its exact host list applies there).
    "712edee498d64c7a80fbd99412f1aef39e1742c36b8c4765909ef5fac3ea243b",
)


# Released workers that predate the public HTTPS media policy (RC.29): with a public scope (for example after a
# rollback to v22 while the Secret already names the policy) they would refuse every image and fail every row, so the
# Desktop sends them nothing under that scope. Explicit up to RC.28 (v22): later workers support the policy.
WORKERS_WITHOUT_PUBLIC_HTTPS = frozenset(LEGACY_WORKER_SHA256[:LEGACY_WORKER_SHA256.index(
    "712edee498d64c7a80fbd99412f1aef39e1742c36b8c4765909ef5fac3ea243b") + 1])


# Released workers that predate commit b452ecc ("empty-checkpoint Resume"): they reject a Resume whose parent was
# stopped before the model loaded ({"initialized": False}). Deployment v6 only; v7 and every later worker accept it.
WORKERS_WITHOUT_EMPTY_CHECKPOINT_RESUME = frozenset({
    "2e89ace69f2b12fc33683d783e20196d52221cb2d38e56fe3e817c19e2daab1e",
})


# The job bundle fingerprint (_worker_files) is checked again inside the deployed worker, which only accepts
# jobs prepared from its own files. Fingerprint -> bundle fingerprint of each released worker.
LEGACY_WORKER_BUNDLE_SHA256 = {
    "2e89ace69f2b12fc33683d783e20196d52221cb2d38e56fe3e817c19e2daab1e":
        "e7a4a04c8784d22a7222c43f8b3d74ce488d1e2999d9e972dfae5dcad045b80f",
    "6f19bf4020fe2b4864b16c588390b163d055d547bd769714f66dc76332429d6c":
        "e7a4a04c8784d22a7222c43f8b3d74ce488d1e2999d9e972dfae5dcad045b80f",
    "b7ed3f86a0035fab524c168b95d20d11856af1539c2afc334d9e8f1cdc532603":
        "f0393884a4070175c335d97229ef5748865faefd6a507f75529db4bcebaf32d8",
    "a350afa33f1815f44e463efe0a0c8b4fac9617f6e0c0745be850257353699dfd":
        "f0393884a4070175c335d97229ef5748865faefd6a507f75529db4bcebaf32d8",
    "39f90a4ee65a732ce7bb487b6d9b3f47b0013f30a2fb6157d691533f3c73f4bd":
        "f0393884a4070175c335d97229ef5748865faefd6a507f75529db4bcebaf32d8",
    "b18d732ff1563cf60061cd87dbf1fc76326b64e3ba4103bb88999d13e4c86e8e":
        "eec2dfa99d2f298d779d76e0679e5187745f367622754ccbb5c4e1ee62278940",
    "dbafcdf744d1aa2975f67d328a7dd010b59d07dcdc6ae01d5e8701312e7deb7f":
        "d7e2db2e4d17bb9b03b0b029a4b06d424d23d9d45216c021146a376f1a6327f5",
    "7622da773e5f8727c1167ddd241823239b75505a57d88293728030ebb8e242ca":
        "e00b2f6fe731640cd61737ea2bbe0ba914f79c5cbf12e4a77ee6649e767ee5d0",
    "a57964bb048e88f2d1426163dea16c42dae463e28bfed3d942b89c86a408d4ec":
        "e00b2f6fe731640cd61737ea2bbe0ba914f79c5cbf12e4a77ee6649e767ee5d0",
    "a01c373270ec10fa35060b4af32f8c4c1d0bf3f5903c97bd57d2fd19c7b6947a":
        "4b96da487a9a5a1cc4d82520c4ae5bac544fdd71eed809b874ab3920cd198aa3",
    "c88b4c152c93d1f6f0fc5b70f1978b767d33fef3c760a9912876ede28c3322c4":
        "4b96da487a9a5a1cc4d82520c4ae5bac544fdd71eed809b874ab3920cd198aa3",
    "72e3b2e8f1f5eed4a98f82400e9eabf1165e0605ec0af8909037f252c0c6dd9a":
        "3b91e87ffa98d79bb151af9af14df81d4046d2dd69a53bcf3502e38a8e5b8118",
    "4cd1b489595ff1fbfd9b58bf2f7ff031fd4a2d13097f8291b22e8a27f55f399b":
        "3b91e87ffa98d79bb151af9af14df81d4046d2dd69a53bcf3502e38a8e5b8118",
    "997bf661a107c00877ee01dfd4557b63ef79ba1b875baa2a29c51e06939d1109":
        "0b9e1d333c66292d26e602b97d6c43b4a977427e19d8fc85397c13b8c989101a",
    "712edee498d64c7a80fbd99412f1aef39e1742c36b8c4765909ef5fac3ea243b":
        "0b9e1d333c66292d26e602b97d6c43b4a977427e19d8fc85397c13b8c989101a",
}


def worker_bundle_sha256():
    return sha256(json_bytes(_worker_files()))


def worker_compatibility_candidates():
    """Current fingerprint first, then the explicitly pinned released fingerprints, newest first.

    Each candidate costs one cold single-use probe container (~5 s). Without a remembered hint (new machine, first
    connect), the oldest-first order made an RC.28 Desktop send 16 probes (76.23 s measured on staging) before
    reaching the RC.27 worker; newest first, 3. Order never changes what is accepted: each probe must match one exact pinned fingerprint."""
    return (worker_compatibility_sha256(), *reversed(LEGACY_WORKER_SHA256))


class ProductionBackend(KaggleBackend):
    def __init__(self, job_dir, admin, *, cli=kaggle_cli, transport=None):
        super().__init__(job_dir, cli=cli)
        self.admin = admin
        if transport is None and admin is not None and admin.provider == "modal":
            from .modal_backend import ModalTransport

            transport = ModalTransport(admin.modal_app, admin.modal_environment)
        if transport is not None and admin.provider != "modal":
            raise ValueError("Modal transport requires a Modal production configuration")
        self.transport = transport

    def prepare_rows(self, rows, *, selection=None, allow_unapproved_row_fallback=False):
        if self.admin is None:
            raise PermissionError("No authorized production connection")
        if not isinstance(rows, (list, tuple)) or not rows:
            raise ValueError("At least one validated product row is required")
        prepared = []
        for index, row in enumerate(rows):
            if not isinstance(row, dict) or any(not isinstance(row.get(field), str) for field in SOURCE_FIELDS):
                raise ValueError(f"Row {index} must provide six validated string fields")
            product = {field: row[field] for field in SOURCE_FIELDS}
            if not allow_unapproved_row_fallback:
                urls = product["designs"].split("|") + [product["thumbnail"]]
                for url in (item.strip() for item in urls if item.strip()):
                    try:
                        approved_target(url, self.admin.media_hosts)
                    except ValueError:
                        raise ValueError(f"Row {index} contains an invalid or unapproved media URL") from None
            prepared.append(product)
        snapshot = {"rows": prepared}
        if selection is not None:
            from .input_selection import validate_selection

            validate_selection(selection, len(prepared))
            snapshot["selection"] = selection
        snapshot = json_bytes(snapshot)
        if len(snapshot) > INPUT_LIMIT:
            raise ValueError("Input exceeds the private-script transport limit")
        provider = {"provider": self.admin.provider}
        if allow_unapproved_row_fallback:
            provider["media_policy"] = "auto_https_fallback"
        if self.transport is not None:
            provider["modal_deployment"] = self.transport.deployment
            if getattr(self.transport, "binding", None) is not None:
                provider["modal_connection"] = self.transport.binding
        return _prepare(self.root, self.admin.kaggle_owner, SCOPE, len(prepared), sha256(snapshot),
                        snapshot=snapshot, files=_worker_files(), media_hosts=list(self.admin.media_hosts),
                        qwen_devices=list(self.admin.qwen_devices), **provider)

    def prepare_file(self, path, *, selection=None):
        if selection is None:
            return self.prepare_rows(read_products(Path(path)).rows)
        from .input_selection import select_products

        loaded = select_products(Path(path), selection)
        return self.prepare_rows(loaded.rows, selection=loaded.selection)

    def status(self):
        job = super().status()
        if job["scope"] != SCOPE:
            raise RemoteError("Job does not belong to the production V2 backend")
        return job

    def _authorize(self):
        if self.admin is None or not self.admin.is_authorized():
            raise PermissionError("Administrator must confirm provider and data authorization")
        job = self.status()
        if (job.get("provider", "kaggle") != self.admin.provider
                or (self.transport is not None and job.get("modal_deployment") != self.transport.deployment)
                or (self.transport is not None and job.get("modal_connection") != getattr(self.transport, "binding", None))
                or job["owner"] != self.admin.kaggle_owner or job["media_hosts"] != list(self.admin.media_hosts)
                or job["qwen_devices"] != list(self.admin.qwen_devices)):
            raise PermissionError("Job scope does not match current administrator configuration")
        return job

    @contextmanager
    def _writer(self):
        handle = _lease(self.root / "client.lock")
        if handle is None:
            raise RemoteError("Another client operation is active for this job")
        with handle:
            yield

    def _input(self, job):
        data = (self.root / "input.json").read_bytes()
        if sha256(data) != job["input_sha256"]:
            raise RemoteError("Frozen production input has changed")
        return data

    def _script(self, files, job, data, checkpoint):
        return _script_source(files, job, data, checkpoint, sqlite_checkpoint=True)

    def _start(self, job, approval, provider_permitted, max_rows, max_seconds, checkpoint=b"", **resume):
        if self.transport is None:
            return super()._start(job, approval, provider_permitted, max_rows, max_seconds, checkpoint, **resume)
        expected_bundle = getattr(self.transport, "worker_bundle_sha256", None)
        if expected_bundle and job["bundle_sha256"] != expected_bundle:
            raise RemoteError(user_messages.WORKER_BUNDLE_MISMATCH)
        if getattr(self.transport, "reconcile_only", False):
            raise RemoteError(user_messages.WORKER_UPDATE_REQUIRED)
        if max_rows is not None and (type(max_rows) is not int or not 1 <= max_rows <= job["row_count"]):
            raise ValueError("Invalid attempt row budget")
        if sha256((self.root / "bundle.json").read_bytes()) != job["bundle_sha256"]:
            raise RemoteError("Runtime source bundle changed after preparation")
        data = self._input(job)
        began = time.perf_counter()
        requested = time.time()  # "Submit" in Submit -> Hoàn tất (UI, RC.28): the Desktop starts this attempt.
        if hasattr(self.transport, "require_client"):
            self.transport.require_client()
        if getattr(self.transport, "check", None) is not None:
            self.transport.check()
        checked = time.perf_counter()
        # The submit mark is part of the attempt's own record (job.json) from the first write of the attempt, so a
        # lost spawn response, a reconnect, an adopted call or reopening the app never loses it.
        job.update(attempt=job["attempt"] + 1, state="SUBMITTING", result=None,
                   modal_call_id=None, modal_artifact_sha256=None, submit_requested_at=round(requested, 3))
        job.pop("background_progress", None)
        job.pop("results_ready_at", None)  # Belongs to the previous attempt.
        self._save(job)
        # The Desktop-only timing mark is not sent to the worker (attempt.json keeps its former shape).
        sent = {name: value for name, value in job.items() if name not in ("submit_requested_at", "results_ready_at")}
        receipt = self.transport.submit_attempt(dict(sent, max_rows=max_rows, max_seconds=max_seconds, **resume),
                                                data, checkpoint)
        job.update(state="QUEUED", **receipt)
        saved = self._save(job)
        # Desktop telemetry (RC.28): where the time between "submit" and the spawn goes. Durations only.
        logging.getLogger(__name__).info("PC_SUBMIT_TIMING %s", json.dumps({
            "check": round(checked - began, 3), "check_detail": getattr(self.transport, "last_check_timing", None),
            "submit": getattr(self.transport, "last_submit_timing", None),
            "total": round(time.perf_counter() - began, 3)}, sort_keys=True))
        return saved

    def submit(self, *, max_rows=None, auto_resume=True):
        with self._writer():
            job = self._authorize()
            if job["state"] == "PREPARED" and getattr(self.transport, "supports_background", False):
                if type(auto_resume) is not bool:
                    raise ValueError("Invalid background execution mode")
                job.update(modal_background=1, modal_auto_resume=auto_resume,
                           modal_authorization_expires_at=self.transport.authorization_expires_at)
                self._save(job)
            return super().submit(approval=self.admin.written_approval, provider_permitted=self.admin.provider_permitted,
                                  max_rows=max_rows, max_seconds=self.admin.max_seconds)

    def poll(self):
        with self._writer():
            job = self._authorize()
            if self.transport is None:
                return super().poll()
            if job["state"] not in ("SUBMITTING", "QUEUED", "RUNNING"):
                return job
            receipt = self.transport.poll_attempt(job)
            if receipt["state"] == "UNKNOWN":
                return dict(job, **receipt, last_known_state=job["state"])
            return self._save(dict(job, **receipt))

    def _download_artifact(self, job, payload):
        if self.transport is None:
            return super()._download_artifact(job, payload)
        self.transport.fetch_artifact(job, payload)

    def fetch_results(self):
        with self._writer():
            job = self._authorize()
            if job["result"] is not None and job["state"] in ("PARTIAL", "COMPLETED"):
                self._read(self._verified_path(job), job)
            fetched = super().fetch_results()
            if job["result"] is None and fetched.get("result") is not None and fetched.get("submit_requested_at"):
                # "Hoàn tất" in Submit -> Hoàn tất: the verified result is on this machine (set once, this fetch).
                fetched = self._save(dict(fetched, results_ready_at=round(time.time(), 3)))
            return fetched

    def _parent_archive(self, parent):
        path = self.root / f"result-a{parent['attempt']}.zip"
        if path.stat().st_size > ARTIFACT_LIMIT or sha256(path.read_bytes()) != parent["archive_sha256"]:
            raise ValueError("Prior verified artifact has changed")
        return path

    def _validated(self, path, job):
        try:
            if (job.get("provider") == "modal"
                    and (path.stat().st_size > ARTIFACT_LIMIT
                         or sha256(path.read_bytes()) != job["modal_artifact_sha256"])):
                raise ValueError("Modal result ZIP hash mismatch")
            original = json.loads(self._input(job))["rows"]
            summary, checkpoint, rows = read_artifact(path, job, original)
            parent = job.get("resume_from")
            if parent and checkpoint is not None:
                with ZipFile(self._parent_archive(parent)) as archive:
                    prior_rows = json.loads(archive.read("rows.json"))
                current = {row["row_index"]: row for row in rows}
                changed = [row for row in prior_rows if current.get(row["row_index"]) != row]
                if changed and job.get("modal_background") == 1:
                    from .production_recovery import needs_media_recovery

                    allowed = set(summary.get("recovery_indices", ()))
                    changed = [row for row in changed if (
                        not needs_media_recovery(row)
                        or row["row_index"] not in allowed
                        or current.get(row["row_index"], {}).get("status") != "completed")]
                if changed:
                    raise ValueError("Resumed checkpoint changed already committed rows")
                if summary["runtime"] != parent["runtime"] and not (
                        job.get("modal_background") == 1 and parent["runtime"] == {"initialized": False}):
                    raise ValueError("Resumed artifact used a different runtime")
            return summary, checkpoint, rows
        except (OSError, BadZipFile, sqlite3.Error, ValueError, KeyError, AttributeError, TypeError):
            raise RemoteError("Artifact is missing or inconsistent with the production job") from None

    def _read(self, path, job):
        summary, checkpoint, _ = self._validated(path, job)
        return summary, checkpoint

    def _verified_path(self, job):
        if job["state"] not in ("PARTIAL", "COMPLETED") or job["result"] is None:
            raise RemoteError("No verified results for the current attempt")
        return self.root / f"result-a{job['attempt']}.zip"

    def abandonment(self):
        """The record of an explicit, confirmed abandonment of the *current* attempt, or None (local, never raises).

        A record for another attempt or input is stale (the job moved on) and is ignored."""
        try:
            job = self.status()
            raw = json.loads((self.root / ABANDON_FILE).read_text(encoding="utf-8"))
            if (isinstance(raw, dict) and raw.get("version") == 1 and raw.get("job_id") == job["job_id"]
                    and raw.get("attempt") == job["attempt"] and raw.get("input_sha256") == job["input_sha256"]):
                return raw
        except (OSError, ValueError, KeyError, TypeError, RemoteError):
            pass
        return None

    def abandon(self, confirm_job_id):
        """Stop offering a paused job for Resume, and stop it from blocking an AI update. Local only: it needs no
        network, no matching deployment and no credentials. Nothing is deleted: job.json, the frozen input and
        every verified result archive stay byte for byte, so the partial results remain viewable and exportable."""
        with self._writer():
            job = self.status()
            if confirm_job_id != job["job_id"]:
                raise ValueError(user_messages.ABANDON_CONFIRMATION_REQUIRED)
            if not (job["state"] == "PARTIAL" or job["state"] in ("FAILED", "CANCELLED") and job.get("resume_from")):
                raise RemoteError(user_messages.ABANDON_NOT_ALLOWED)
            existing = self.abandonment()
            if existing is not None:
                return existing
            archive = self.root / f"result-a{job['attempt']}.zip"
            result = job.get("result") or {}
            record = {"version": 1, "job_id": job["job_id"], "attempt": job["attempt"],
                      "input_sha256": job["input_sha256"], "state_when_abandoned": job["state"],
                      "processed": result.get("processed"), "row_count": job["row_count"],
                      "result_archive_sha256": sha256(archive.read_bytes()) if archive.is_file() else None,
                      "abandoned_at": datetime.now(timezone.utc).isoformat(), "confirmed": "job_id"}
            self._write_sidecar(record)
            return record

    def reopen(self, confirm_job_id):
        """Undo ``abandon``. The record is renamed, not deleted, so the history of the decision is kept."""
        with self._writer():
            job = self.status()
            if confirm_job_id != job["job_id"]:
                raise ValueError(user_messages.ABANDON_CONFIRMATION_REQUIRED)
            if self.abandonment() is None:
                raise RemoteError(user_messages.REOPEN_NOT_ALLOWED)
            stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
            os.replace(self.root / ABANDON_FILE, self.root / f"{ABANDON_FILE}.reopened-{stamp}")
            return job

    def _write_sidecar(self, record):
        target = self.root / ABANDON_FILE
        temporary = target.with_suffix(".tmp")
        temporary.write_text(json.dumps(record, sort_keys=True), encoding="utf-8")
        os.replace(temporary, target)

    def resume(self, *, max_rows=None, auto_resume=None):
        with self._writer():
            job = self._authorize()
            if self.abandonment() is not None:
                raise RemoteError(user_messages.JOB_ABANDONED)
            if job["state"] == "PARTIAL":
                previous = self._verified_path(job)
                summary, seed = self._read(previous, job)
                if summary["outcome"] != "PARTIAL" or seed is None:
                    raise RemoteError("Resume requires a verified partial artifact")
                parent = {
                    "attempt": job["attempt"], "archive_sha256": sha256(previous.read_bytes()),
                    "checkpoint_sha256": summary["checkpoint_sha256"], "engine_job_id": summary["engine_job_id"],
                    "runtime": summary["runtime"],
                }
            elif job["state"] in ("FAILED", "CANCELLED") and job.get("resume_from"):
                # Recover the last accepted checkpoint, even if the latest attempt published nothing.
                parent = job["resume_from"]
                try:
                    with ZipFile(self._parent_archive(parent)) as archive:
                        seed = archive.read(SQLITE)
                    if sha256(seed) != parent["checkpoint_sha256"]:
                        raise ValueError("Checkpoint changed")
                except (OSError, BadZipFile, ValueError, KeyError):
                    raise RemoteError("Last verified checkpoint is unavailable") from None
            else:
                raise RemoteError("Resume requires a verified partial checkpoint")
            if (job.get("modal_background") == 1 and parent["runtime"] == {"initialized": False}
                    and getattr(self.transport, "legacy_worker", False)
                    and (getattr(self.transport, "worker_sha256", None) is None
                         or self.transport.worker_sha256 in WORKERS_WITHOUT_EMPTY_CHECKPOINT_RESUME)):
                # Only a worker that predates the empty-checkpoint Resume fix would reject this parent. "Legacy"
                # alone is not enough: every released worker from v7 on accepts it (production incident of
                # job 19d9827b43314d6d, PERFORMANCE_OPTIMIZATION.md section 16). An unidentified legacy worker
                # stays refused, because accepting it would be a guess.
                raise RemoteError(user_messages.EMPTY_CHECKPOINT_OLD_WORKER)
            job["resume_from"] = parent
            expires = getattr(self.transport, "authorization_expires_at", None)
            if job.get("modal_background") == 1 and type(expires) in (int, float):
                # The next attempt is bounded by the approval of the connection verified now (same binding). Before
                # RC.27 that always equalled the submit-time value; after an Owner/Manager renewal that kept the
                # scope (Thiết lập AI with a paused job), it carries the renewed end instead of the one that passed.
                job["modal_authorization_expires_at"] = expires
            if job.get("modal_background") == 1 and auto_resume is not None:
                if type(auto_resume) is not bool:
                    raise ValueError("Invalid background execution mode")
                job["modal_auto_resume"] = auto_resume
            return self._start(job, self.admin.written_approval, self.admin.provider_permitted,
                               max_rows, self.admin.max_seconds, seed, resume_runtime=parent["runtime"])

    def pause(self):
        job = self._authorize()
        if job.get("modal_background") != 1 or job["state"] not in ("SUBMITTING", "QUEUED", "RUNNING"):
            raise RemoteError("Remote attempt is no longer active")
        # This idempotent command writes a provider key for this exact attempt,
        # so an in-flight result poll needs no shared local writer lease.
        self.transport.pause(job)
        if self.status()["attempt"] != job["attempt"]:
            raise RemoteError("Remote attempt changed while requesting pause")

    def results(self):
        job = self.status()
        _, _, rows = self._validated(self._verified_path(job), job)
        return rows

    def export(self, output_dir, *, allow_partial=False):
        data = json.loads(self._input(self.status()))
        return export_results(data["rows"], self.results(), output_dir, allow_partial=allow_partial,
                              selection=data.get("selection"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--admin", required=True, type=Path)
    commands = parser.add_subparsers(dest="action", required=True)
    for action in ("prepare", "submit", "status", "poll", "fetch", "resume", "results", "export"):
        command = commands.add_parser(action)
        command.add_argument("job_dir", type=Path)
        if action == "prepare":
            command.add_argument("path", type=Path)
        if action in ("submit", "resume"):
            command.add_argument("--max-rows", type=int)
        if action == "export":
            command.add_argument("output_dir", type=Path)
            command.add_argument("--allow-partial", action="store_true")
    args = vars(parser.parse_args())
    action = args.pop("action")
    try:
        backend = ProductionBackend(args.pop("job_dir"), ProductionConfig.load(args.pop("admin")))
        method = {"prepare": "prepare_file", "fetch": "fetch_results"}.get(action, action)
        result = getattr(backend, method)(**args)
        if action == "export":
            result = {"processed": result.processed, "pending": result.pending,
                      "files": {name: str(path) for name, path in result.files.items()}}
    except (RemoteError, ValueError, OSError) as exc:
        parser.exit(1, f"C05: {exc}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
