"""Authenticated Modal SDK transport for C05 attempts."""

import io
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor

from .production_artifacts import ARTIFACT_LIMIT
from .remote import RemoteError
from .remote_artifacts import json_bytes, sha256

SDK_VERSION = "1.6.4"
EXECUTION_LIMIT = 720
STARTUP_LIMIT = 120
PROCESSING_LIMIT = 300
TARGET = "modal"
FUNCTION = "run_gpu"
BACKGROUND_FUNCTION = "run_background"
CONTROL_LIMIT = 8192
SCOPE_FUNCTION = "check_connection_scope"
BACKGROUND_INTERRUPTED = "Background worker interrupted"


def attempt_key(job):
    job_id, attempt = job["job_id"], job["attempt"]
    if not re.fullmatch(r"[0-9a-f]{16}", job_id) or type(attempt) is not int or not 1 <= attempt <= 9999:
        raise ValueError("Invalid Modal attempt identity")
    return f"{job_id}/a{attempt}"


def read_volume(volume, path, limit):
    data = bytearray()
    for chunk in volume.read_file(path):
        if len(data) + len(chunk) > limit:
            raise ValueError("Oversized Modal artifact")
        data.extend(chunk)
    return bytes(data)


def read_receipt(volume, path):
    try:
        return json.loads(read_volume(volume, path, CONTROL_LIMIT))
    except FileNotFoundError:
        return {}


def receipt_matches(job, receipt):
    return receipt.get("key") == attempt_key(job) and receipt.get("input_sha256") == job["input_sha256"]


class ModalTransport:
    def __init__(self, app, environment, *, sdk=None, client=None, binding=None, check=None):
        self.deployment = {"app": app, "environment": environment}
        self._sdk = sdk
        self.client = client
        self.binding = binding
        self.check = check
        self.authorization_expires_at = None
        self.reconcile_only = False
        self.legacy_worker = False
        self.worker_bundle_sha256 = None
        self._bound_resources = None

    @property
    def supports_background(self):
        return bool(self.binding and self.binding.get("background_function_id"))

    def background_function(self):
        self.require_client()
        function = self.sdk.Function.from_name(self.deployment["app"], BACKGROUND_FUNCTION,
                                               environment_name=self.deployment["environment"], client=self.client)
        function.hydrate()
        if function.object_id != self.binding["background_function_id"]:
            raise RemoteError("Modal background deployment changed")
        return function

    @property
    def sdk(self):
        if self._sdk is None:
            import modal
            from importlib.metadata import version

            if version("modal") != SDK_VERSION:
                raise RemoteError("Install the pinned Modal SDK")
            self._sdk = modal
        return self._sdk

    def resources(self, *, cached=False):
        if cached and self._bound_resources is not None:
            return self._bound_resources
        app, env = self.deployment["app"], self.deployment["environment"]
        sdk = self.sdk
        self.require_client()
        kwargs = {"environment_name": env}
        if self.client is not None:
            kwargs["client"] = self.client
        # Omit `version=` for Modal Starter compatibility (Starter rejects version-pinned
        # Function.from_name lookups). Exact deployment pinning is preserved via object_id
        # checks below plus deployment_version verification in modal_connection.check().
        resources = (sdk.Function.from_name(app, FUNCTION, **kwargs),
                     sdk.Volume.from_name(f"{app}-jobs", **kwargs),
                     sdk.Dict.from_name(f"{app}-attempts", **kwargs))
        if self.binding:
            # RC.28: the three lookups are sent at once; every id is still compared with the binding.
            with ThreadPoolExecutor(3, thread_name_prefix="modal-resolve") as pool:
                for done in [pool.submit(handle.hydrate) for handle in resources]:
                    done.result()
            for handle, field in zip(resources, ("function_id", "volume_id", "dict_id")):
                if handle.object_id != self.binding[field]:
                    raise RemoteError("Modal deployment or storage changed")
            self._bound_resources = resources
        return resources

    def require_client(self):
        if self.client is None:
            raise RemoteError("An explicitly verified Modal connection is required")

    def submit_attempt(self, job, data, checkpoint):
        if self.reconcile_only:
            raise RemoteError("Worker Modal cần cập nhật trước khi gửi phiên mới. Chọn Cập nhật AI.")
        try:
            key = attempt_key(job)
            began = time.perf_counter()
            background = job.get("modal_background") == 1
            # RC.28: the storage, ledger and worker handles are re-resolved and compared with the binding at once
            # (four ~0.5 s round trips from the Desktop), with the same checks and the same error as before.
            with ThreadPoolExecutor(2, thread_name_prefix="modal-submit") as pool:
                resolving = pool.submit(self.resources)
                worker = pool.submit(self.background_function) if background else None
                function, volume, ledger = resolving.result()
                if background:
                    function = worker.result()
            function.hydrate()
            resolved = time.perf_counter()
            function_id = function.object_id
            if job.get("modal_function_id") not in (None, function_id):
                raise ValueError("Deployment changed")
            job = dict(job, execution_target=TARGET, modal_function_id=function_id)
            # An atomic provider-side claim also protects two copies of the same local job.
            if not ledger.put(f"submit:{key}", job["input_sha256"], skip_if_exists=True):
                raise ValueError("Attempt was already submitted")
            claimed = time.perf_counter()
            with volume.batch_upload(force=False) as batch:
                batch.put_file(io.BytesIO(json_bytes(job)), f"/{key}/attempt.json")
                if not background:
                    batch.put_file(io.BytesIO(data), f"/{key}/input.json")
                    batch.put_file(io.BytesIO(checkpoint), f"/{key}/resume.sqlite3")
                elif job["attempt"] == 1:
                    batch.put_file(io.BytesIO(data), f"/{job['job_id']}/background/input.json")
            submitted_at, uploaded = time.time(), time.perf_counter()
            call = function.spawn(key)
            self.last_submit_timing = {"resolve": round(resolved - began, 3), "claim": round(claimed - resolved, 3),
                                       "upload": round(uploaded - claimed, 3),
                                       "spawn": round(time.perf_counter() - uploaded, 3)}
            return {"modal_function_id": function_id, "modal_call_id": call.object_id,
                    **({"modal_spawn_started_at": submitted_at, "modal_ack_at": time.time()} if background else {})}
        except Exception:
            # A response can be lost after spawn. Never retry submit at this boundary.
            raise RemoteError("Modal submission could not be confirmed. Monitor this existing attempt.") from None

    def poll_attempt(self, job):
        try:
            key = attempt_key(job)
            _, volume, ledger = self.resources(cached=True) if job.get("modal_background") == 1 else self.resources()
            receipt = ledger.get(f"run:{key}")
            if not receipt or receipt.get("state") == "RUNNING":
                # Volume receipts outlive Dict entries and cover a lost spawn response.
                receipt = read_receipt(volume, f"/{key}/receipt.json") or receipt
                if not receipt:
                    receipt = read_receipt(volume, f"/{key}/started.json")
            call_id = job.get("modal_call_id")
            current = {"modal_function_id": job.get("modal_function_id"), "modal_call_id": call_id}
            if receipt:
                if (not receipt_matches(job, receipt) or call_id not in (None, receipt["call_id"])
                        or job.get("modal_function_id") not in (None, receipt["function_id"])):
                    return {"state": "UNKNOWN", "unknown_reason": "RECEIPT_MISMATCH"}
                call_id = receipt["call_id"]
                current.update(modal_call_id=call_id, modal_function_id=receipt["function_id"])
                state = receipt["state"]
                if state == "OUTPUT_READY":
                    return dict(current, state=state, modal_artifact_sha256=receipt["artifact_sha256"])
                if state == "FAILED":
                    return dict(current, state=state)
                if job.get("modal_background") == 1:
                    progress = ledger.get(f"bg-progress:{key}")
                    if (isinstance(progress, dict) and progress.get("input_sha256") == job["input_sha256"]
                            and progress.get("attempt") == job["attempt"]
                            and type(progress.get("processed")) is int
                            and 0 <= progress["processed"] <= job["row_count"]
                            and isinstance(progress.get("counts"), dict)
                            and set(progress["counts"]) == {"PER", "FIX", "failed"}
                            and all(type(value) is int and value >= 0 for value in progress["counts"].values())
                            and sum(progress["counts"].values()) == progress["processed"]):
                        current["background_progress"] = progress
            if call_id:
                try:
                    kwargs = {"client": self.client} if self.client is not None else {}
                    self.sdk.FunctionCall.from_id(call_id, **kwargs).get(timeout=0)
                except self.sdk.exception.FunctionTimeoutError:
                    return dict(current, state="FAILED")
                except (TimeoutError, self.sdk.exception.TimeoutError):
                    return dict(current, state="RUNNING" if receipt or job["state"] == "RUNNING" else "QUEUED")
                except Exception as exc:
                    if job.get("modal_background") == 1 and (
                            isinstance(exc, getattr(self.sdk.exception, "RemoteError", ()))
                            or type(exc) is RuntimeError and re.fullmatch(
                                re.escape(BACKGROUND_INTERRUPTED) + r" \([A-Za-z_][A-Za-z0-9_]{0,63}\)", str(exc))):
                        return dict(current, state="FAILED")
                    raise
            # The receipts above were read before the call status. The worker publishes its terminal receipt
            # (Volume, then ledger) before its call returns, so a call that ended in between is read once more
            # (RC.28: this race showed a transient UNKNOWN on almost every job's last poll).
            if call_id:
                late = ledger.get(f"run:{key}")
                if not late or late.get("state") == "RUNNING":
                    late = read_receipt(volume, f"/{key}/receipt.json") or late
                if late and late.get("state") in ("OUTPUT_READY", "FAILED"):
                    if (not receipt_matches(job, late) or late.get("call_id") != call_id
                            or job.get("modal_function_id") not in (None, late.get("function_id"))):
                        return {"state": "UNKNOWN", "unknown_reason": "RECEIPT_MISMATCH"}
                    current.update(modal_function_id=late["function_id"])
                    if late["state"] == "OUTPUT_READY":
                        return dict(current, state="OUTPUT_READY", modal_artifact_sha256=late["artifact_sha256"])
                    return dict(current, state="FAILED")
            # A completed SDK call without a verified publication receipt is ambiguous.
            return dict(current, state="UNKNOWN", unknown_reason="CALL_DONE_NO_RECEIPT")
        except Exception as exc:
            return {"state": "UNKNOWN", "unknown_reason": type(exc).__name__[:64]}

    def fetch_artifact(self, job, payload):
        try:
            _, volume, _ = self.resources(cached=True) if job.get("modal_background") == 1 else self.resources()
            data = read_volume(volume, f"/{attempt_key(job)}/result.zip", ARTIFACT_LIMIT)
            if sha256(data) != job["modal_artifact_sha256"]:
                raise ValueError("Artifact hash mismatch")
            payload.write_bytes(data)
        except Exception:
            raise RemoteError("Modal artifact unavailable or hash mismatch. Monitor again to retry download.") from None

    def pause(self, job):
        try:
            key = attempt_key(job)
            _, _, ledger = self.resources()
            ledger.put(f"bg-pause:{key}", job["input_sha256"])
        except Exception:
            raise RemoteError("Modal pause could not be confirmed") from None
