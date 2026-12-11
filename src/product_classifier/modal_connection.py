"""Administrator-provisioned Modal profiles and explicitly authenticated sessions."""

import json
import re
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from importlib.metadata import version
from pathlib import Path

from .modal_backend import ModalTransport, SDK_VERSION, SCOPE_FUNCTION
from .production import (
    LEGACY_WORKER_BUNDLE_SHA256, ProductionConfig, worker_bundle_sha256, worker_compatibility_candidates,
)
from .remote import RemoteError
from .remote_artifacts import json_bytes, sha256


PROFILE_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,39}\Z")
OFFICIAL_API = "https://api.modal.com,https://api.modal2.com"
PLACEHOLDER_APPROVALS = frozenset({
    "admin-onboarded",
    "admin-data-approved",
    "pending-admin-approval",
    "pending-data-approval",
    "pending",
    "tbd",
    "todo",
    "none",
    "n/a",
    "na",
    "null",
    "test",
    "placeholder",
    "example",
    "default",
    "sample",
    "temp",
    "xxx",
})
PLACEHOLDER_PREFIXES = ("pending-", "placeholder-", "todo-", "tbd-", "default-")


def is_real_approval(value) -> bool:
    """Return True only when an approval reference is non-empty and not a placeholder."""
    if not isinstance(value, str):
        return False
    cleaned = value.strip()
    if len(cleaned) < 4:
        return False
    low = cleaned.lower()
    if low in PLACEHOLDER_APPROVALS or any(low.startswith(prefix) for prefix in PLACEHOLDER_PREFIXES):
        return False
    return True


def is_profile_approved_for_ai(profile) -> bool:
    """Return True only when profile has real (non-placeholder) admin/data approval and hosts."""
    cfg = profile.config
    return (
        cfg.provider == "modal"
        and cfg.is_authorized()
        and is_real_approval(cfg.written_approval)
        and is_real_approval(cfg.data_approval)
    )


class ConnectionError(RuntimeError):
    def __init__(
        self,
        code,
        *,
        stage: str | None = None,
        error_type: str | None = None,
        detail: str | None = None,
        attempts: list | None = None,
    ):
        self.code = code
        self.stage = stage
        self.error_type = error_type
        self.detail = detail
        self.attempts = attempts  # Update guard: the remote attempts that block, each named for the UI.
        super().__init__(code)


def _json_object(path):
    def object_pairs(pairs):
        obj = dict(pairs)
        if len(obj) != len(pairs):
            raise ValueError("Duplicate JSON key")
        return obj

    value = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=object_pairs)
    if not isinstance(value, dict):
        raise ValueError("Expected JSON object")
    return value


def scope_sha(config):
    return sha256(json_bytes(asdict(config)))


@dataclass(frozen=True)
class Profile:
    id: str
    workspace: str
    expires_at: datetime
    config: ProductionConfig = field(repr=False)

    def public(self):
        return {"profile_id": self.id, "expected_workspace": self.workspace,
                "app": self.config.modal_app, "environment": self.config.modal_environment,
                "expires_at": self.expires_at.isoformat()}


class ModalProfiles:
    def __init__(self, directory):
        self.directory = Path(directory)

    def profiles(self):
        path = self.directory / "modal-profiles.json"
        try:
            if not path.exists():
                return {}
            result = {}
            for key, raw in _json_object(path).items():
                if (not PROFILE_ID.fullmatch(key) or raw.keys() != {"workspace", "scope", "expires_at"}
                        or not PROFILE_ID.fullmatch(raw["workspace"])):
                    raise ValueError("Invalid profile")
                config = ProductionConfig(**raw["scope"])
                expires = datetime.fromisoformat(raw["expires_at"])
                if config.provider != "modal" or expires.tzinfo is None:
                    raise ValueError("Invalid modal profile")
                result[key] = Profile(key, raw["workspace"], expires, config)
            return result
        except (OSError, AttributeError, KeyError, TypeError, ValueError):
            raise ConnectionError("INVALID_PROFILE_CONFIG") from None

    def credentials(self, profile):
        try:
            raw = _json_object(self.directory / "modal-credentials" / f"{profile.id}.json")
        except FileNotFoundError:
            raise ConnectionError("MISSING_CREDENTIALS") from None
        except (OSError, TypeError, ValueError):
            raise ConnectionError("INVALID_CREDENTIALS") from None
        if (raw.keys() != {"token_id", "token_secret"}
                or not all(type(x) is str and x and not any(c.isspace() for c in x) for x in raw.values())):
            raise ConnectionError("INVALID_CREDENTIALS")
        return raw["token_id"], raw["token_secret"]


_NETWORK_ERRORS = {"ConnectionError", "TimeoutError", "RetryTimeoutError", "StreamTerminatedError", "ClientClosed"}


def lookup_failure_code(exc):
    """Tell a rejected token from an unreachable Modal API when the first authenticated call fails.

    Anything not recognisably a network failure stays AUTHENTICATION_FAILED, as before, so no error is softened.
    """
    if isinstance(exc, ConnectionError):
        return exc.code
    names = {cls.__name__ for cls in type(exc).__mro__}
    status = getattr(getattr(exc, "status", None), "name", "")
    if "AuthError" in names or status in ("UNAUTHENTICATED", "PERMISSION_DENIED"):
        return "AUTHENTICATION_FAILED"
    if isinstance(exc, (OSError, TimeoutError)) or names & _NETWORK_ERRORS or status in ("UNAVAILABLE", "DEADLINE_EXCEEDED"):
        return "NETWORK_UNAVAILABLE"
    return "AUTHENTICATION_FAILED"


def lookup_workspace(client):
    # SDK 1.6.4 requires retry=None when timeout is set, and TokenInfoGet reliably
    # returns workspace_name across both Starter/personal and Team workspaces.
    from modal._utils.async_utils import synchronize_api
    from modal_proto import api_pb2

    async def lookup(bound_client):
        response = await bound_client._stub.TokenInfoGet(
            api_pb2.TokenInfoGetRequest(), retry=None, timeout=10
        )
        if not isinstance(response.workspace_name, str) or not response.workspace_name:
            raise ValueError("Missing workspace name")
        return response.workspace_name

    return synchronize_api(lookup)(client)


def lookup_deployment(client, app, environment, app_id=None):
    """``(app_id, production_app_version)`` of the deployed app.

    ``app_id`` (the id bound at connect time, RC.28): both requests are sent at once instead of one after the other.
    The history is then that of the bound app; a name that now resolves to another app returns that other id, which
    never equals the bound identity, so the comparison made by the caller is unchanged."""
    import asyncio

    from modal._utils.async_utils import synchronize_api
    from modal_proto import api_pb2

    async def lookup(bound_client, name, env):
        stub = bound_client._stub
        named = stub.AppGetByDeploymentName(
            api_pb2.AppGetByDeploymentNameRequest(name=name, environment_name=env),
            retry=None,
            timeout=10,
        )
        if app_id is None:
            response = await named
            history = None
        else:
            response, history = await asyncio.gather(named, stub.AppDeploymentHistory(
                api_pb2.AppDeploymentHistoryRequest(app_id=app_id), retry=None, timeout=10))
        if (not response.app_id or response.environment_name != env
                or response.lifecycle.app_state != api_pb2.APP_STATE_DEPLOYED):
            raise ValueError("Wrong deployment environment")
        if history is None or response.app_id != app_id:
            history = await stub.AppDeploymentHistory(
                api_pb2.AppDeploymentHistoryRequest(app_id=response.app_id),
                retry=None,
                timeout=10,
            )
        if history.production_app_version < 1:
            raise ValueError("No production app version")
        return response.app_id, history.production_app_version

    return synchronize_api(lookup)(client, app, environment)


WORKER_HINTS = {}  # (workspace, app, environment) -> last confirmed released worker fingerprint


def deployment_config_matches(probe, expected_scope_sha256, worker_sha256, expected_config_sha256):
    """True when the deployed image carries the baked configuration the Desktop expects (one read-only probe).

    The code fingerprint cannot tell: environment variables such as PC_RECOVERY_POLICY are baked into the Modal
    image at deploy time and are not part of it (PERFORMANCE_OPTIMIZATION.md section 18)."""
    return probe.remote(expected_scope_sha256, worker_sha256, None, expected_config_sha256) is True


def config_mismatch_error(environ=None):
    """``WORKER_VERSION_MISMATCH`` (so Update AI is offered) that names what differs, without any secret."""
    import os

    from . import deploy_config

    report = deploy_config.describe(os.environ if environ is None else environ)
    applied = ", ".join(f"{name}={value}" for name, value in report["applied"].items() if name != "PC_ENGINE")
    ignored = ", ".join(f"{name} ({reason})" for name, reason in report["ignored"].items())
    detail = ("Cấu hình Desktop khác cấu hình worker đã triển khai trên Modal; chọn Cập nhật AI để áp dụng"
              + (f": {applied}." if applied else ".")
              + (f" Biến bị bỏ qua: {ignored}." if ignored else ""))
    return ConnectionError("WORKER_VERSION_MISMATCH", stage="deploy_config", detail=detail)


def verify_scope_and_worker(probe, expected_scope_sha256, expected_worker_sha256=None, *,
                            expected_bundle_sha256=None):
    """Verify server scope hash and (when supplied) remote worker compatibility fingerprint.

    ``expected_worker_sha256`` is one fingerprint or an ordered tuple of pinned, released fingerprints.
    Returns the fingerprint that the deployed worker confirmed (None when no worker check was requested).
    """
    if expected_worker_sha256 is None:
        if probe.remote(expected_scope_sha256) is not True:
            raise ConnectionError("SCOPE_MISMATCH")
        return None
    candidates = (expected_worker_sha256,) if isinstance(expected_worker_sha256, str) else tuple(expected_worker_sha256)
    try:
        for candidate in candidates:
            if probe.remote(expected_scope_sha256, candidate) is True:
                if (expected_bundle_sha256 is not None
                        and probe.remote(expected_scope_sha256, candidate, expected_bundle_sha256) is not True):
                    raise ConnectionError("WORKER_BUNDLE_MISMATCH", stage="scope_probe")
                return candidate
    except Exception as exc:
        # SDK 1.6.4 may wrap the remote Python TypeError. Match the observed
        # signature exactly so an unrelated runtime exception cannot offer redeploy.
        legacy = "check_connection_scope() takes 1 positional argument but 2 were given"
        if legacy in str(exc):
            raise ConnectionError("WORKER_VERSION_MISMATCH", stage="scope_probe",
                                  error_type="TypeError", detail=legacy) from None
        raise
    if probe.remote(expected_scope_sha256) is True:
        raise ConnectionError("WORKER_VERSION_MISMATCH")
    raise ConnectionError("SCOPE_MISMATCH")


def connect(
    profile,
    credentials,
    *,
    sdk=None,
    workspace_lookup=lookup_workspace,
    deployment_lookup=lookup_deployment,
    expected_worker_sha256=...,
    reconcile_only=False,
    expected_config_sha256=...,
    observe_expired=False,
):
    """Open a verified connection.

    ``reconcile_only`` is used only to observe and download attempts that already exist on a worker that is not
    current. The scope, workspace and deployment checks are unchanged, but the transport refuses new attempts.

    ``observe_expired`` (only with ``reconcile_only``) opens that same observe-only connection for a profile whose
    7-day approval has ended, so an attempt authorized before the end can still be watched and downloaded. The
    deployed scope check answers False for an ended approval, so it is skipped; the caller must then require the
    connection's binding (workspace, deployment, storage and function ids, local scope hash) to equal the binding
    recorded by that attempt. Nothing can be submitted or resumed on it, and the approval itself is never extended.
    """
    if observe_expired and not reconcile_only:
        raise ValueError("observe_expired requires reconcile_only")
    if not is_profile_approved_for_ai(profile):
        raise ConnectionError("APPROVAL_REQUIRED")
    if profile.expires_at <= datetime.now(timezone.utc) and not observe_expired:
        raise ConnectionError("APPROVAL_EXPIRED")
    use_real_sdk = sdk is None
    if expected_worker_sha256 is ...:
        expected_worker_sha256 = worker_compatibility_candidates() if use_real_sdk else None
    if expected_config_sha256 is ...:
        # Only a Desktop that asks for a deployment configuration (PC_ENGINE=fast) has one to compare; a default
        # Desktop keeps connecting to whatever is deployed, exactly as before.
        import os

        from . import deploy_config

        expected_config_sha256 = deploy_config.expected_sha256(os.environ) if use_real_sdk else None
        if use_real_sdk:
            import logging

            deploy_config.log_desktop_configuration(os.environ, logging.getLogger(__name__), "Connect")
    from .production import worker_compatibility_sha256

    current_worker_sha256 = worker_compatibility_sha256() if expected_worker_sha256 is not None else None
    if isinstance(expected_worker_sha256, (tuple, list)):
        # Probe the fingerprint confirmed last time first: each probe is a cold single-use CPU container.
        hinted = WORKER_HINTS.get((profile.workspace, profile.config.modal_app, profile.config.modal_environment))
        if hinted in expected_worker_sha256:
            expected_worker_sha256 = (hinted, *(c for c in expected_worker_sha256 if c != hinted))
    if reconcile_only:
        expected_worker_sha256 = None
    if sdk is None:
        import modal as sdk
        from modal.config import config as sdk_config

        if version("modal") != SDK_VERSION or sdk_config["server_url"] != OFFICIAL_API:
            raise ConnectionError("UNSUPPORTED_SDK_CONFIG")

    client = None
    try:
        try:
            client = sdk.Client.from_credentials(*credentials)
            workspace = workspace_lookup(client)
        except Exception as exc:
            raise ConnectionError(lookup_failure_code(exc)) from None
        if workspace != profile.workspace:
            raise ConnectionError("WORKSPACE_MISMATCH")
        cfg = profile.config
        transport = ModalTransport(cfg.modal_app, cfg.modal_environment, sdk=sdk, client=client)
        try:
            identity = deployment_lookup(client, cfg.modal_app, cfg.modal_environment)
            resources = transport.resources()
            # Omit `version=` for Modal Starter compatibility (Starter rejects version-pinned
            # Function.from_name lookups). Exact deployment pinning is enforced by checking
            # (app_id, production_app_version) before & after hydration plus all object_ids.
            probe = sdk.Function.from_name(cfg.modal_app, SCOPE_FUNCTION, environment_name=cfg.modal_environment,
                                           client=client)
            for handle in (*resources, probe):
                handle.hydrate()
            if deployment_lookup(client, cfg.modal_app, cfg.modal_environment) != identity:
                raise ValueError("Deployment changed during initial hydration")
            transport.binding = {"workspace": workspace, **transport.deployment,
                                 "app_id": identity[0], "deployment_version": identity[1],
                                 **{key: handle.object_id for handle, key in zip(
                                     resources, ("function_id", "volume_id", "dict_id"))},
                                 "scope_function_id": probe.object_id, "scope_sha256": scope_sha(cfg)}
        except Exception:
            raise ConnectionError("DEPLOYMENT_UNAVAILABLE") from None

        pinned_worker = [None]  # Later checks must see the same released worker that was first confirmed.
        if deployment_lookup is lookup_deployment:  # Bound app id known: name and history in one round trip.
            def bound_lookup(bound_client, app, environment):
                return lookup_deployment(bound_client, app, environment, app_id=identity[0])
        else:
            bound_lookup = deployment_lookup

        def check(initial=False):
            if not is_profile_approved_for_ai(profile):
                raise ConnectionError("APPROVAL_REQUIRED")
            if profile.expires_at <= datetime.now(timezone.utc) and not observe_expired:
                raise ConnectionError("APPROVAL_EXPIRED")
            timing, began = {}, time.perf_counter()
            try:
                if initial:
                    # Workspace, deployment, storage and scope function were verified moments ago on this client.
                    current = probe
                else:
                    # RC.28: the four read-only lookups are sent at once (each is a ~0.5 s round trip from the
                    # Desktop) and their results are checked in the former order, so the first failure raises the
                    # same error as before. Nothing is sent to the scope function before all of them passed.
                    def scope_function():
                        function = sdk.Function.from_name(cfg.modal_app, SCOPE_FUNCTION,
                                                          environment_name=cfg.modal_environment, client=client)
                        function.hydrate()
                        return function

                    with ThreadPoolExecutor(4, thread_name_prefix="modal-check") as pool:
                        pending = (pool.submit(workspace_lookup, client),
                                   pool.submit(bound_lookup, client, cfg.modal_app, cfg.modal_environment),
                                   pool.submit(transport.resources), pool.submit(scope_function))
                        if pending[0].result() != workspace:
                            raise ConnectionError("WORKSPACE_MISMATCH")
                        if pending[1].result() != identity:
                            raise ConnectionError("DEPLOYMENT_CHANGED")
                        try:
                            pending[2].result()
                        except RemoteError as exc:
                            if "deployment or storage changed" in str(exc).lower():
                                raise ConnectionError("DEPLOYMENT_CHANGED") from None
                            raise
                        current = pending[3].result()
                    timing["lookups"] = time.perf_counter() - began
                if current.object_id != transport.binding["scope_function_id"]:
                    raise ConnectionError("DEPLOYMENT_CHANGED")
                probing = time.perf_counter()
                matched = None
                first = pinned_worker[0] or next(iter(
                    (expected_worker_sha256,) if isinstance(expected_worker_sha256, str)
                    else expected_worker_sha256 or ()), None)
                if (not observe_expired and not reconcile_only and expected_config_sha256 is not None
                        and first is not None and first == current_worker_sha256):
                    # RC.28: scope, worker fingerprint and baked configuration in ONE call to the single-use scope
                    # container (each call is a cold container, ~4-5 s). The function returns True only when all
                    # three hold, exactly the conjunction of the two former calls. Anything else (False, an older
                    # signature, an error) falls back to the former calls, which classify the failure as before.
                    try:
                        if current.remote(transport.binding["scope_sha256"], first, None,
                                          expected_config_sha256) is True:
                            matched = first
                    except Exception:  # noqa: BLE001  Classified by the former sequence below.
                        matched = None
                    timing["combined_probe"] = 1.0
                if matched is None:
                    matched = None if observe_expired else verify_scope_and_worker(
                        current, transport.binding["scope_sha256"], pinned_worker[0] or expected_worker_sha256)
                    pinned_worker[0] = matched or pinned_worker[0]
                    if (expected_config_sha256 is not None and not reconcile_only and matched
                            and matched == current_worker_sha256
                            and not deployment_config_matches(current, transport.binding["scope_sha256"], matched,
                                                              expected_config_sha256)):
                        raise config_mismatch_error()
                else:
                    pinned_worker[0] = matched
                timing["probe"] = time.perf_counter() - probing
                closing = time.perf_counter()
                if bound_lookup(client, cfg.modal_app, cfg.modal_environment) != identity:
                    raise ConnectionError("DEPLOYMENT_CHANGED")
                timing["final_lookup"] = time.perf_counter() - closing
            except ConnectionError:
                raise
            except Exception:
                raise ConnectionError("CONNECTION_CHECK_FAILED") from None
            finally:
                timing["total"] = time.perf_counter() - began
                transport.last_check_timing = {name: round(value, 3) for name, value in timing.items()}

        transport.check = check
        check(initial=getattr(sdk, "__name__", None) == "modal")
        transport.legacy_worker = bool(pinned_worker[0] and current_worker_sha256
                                       and pinned_worker[0] != current_worker_sha256)
        if pinned_worker[0]:
            WORKER_HINTS[(profile.workspace, cfg.modal_app, cfg.modal_environment)] = pinned_worker[0]
        transport.worker_sha256 = pinned_worker[0]
        if pinned_worker[0] and current_worker_sha256:
            transport.worker_bundle_sha256 = (LEGACY_WORKER_BUNDLE_SHA256.get(pinned_worker[0])
                                              if transport.legacy_worker else worker_bundle_sha256())
        if getattr(sdk, "__name__", None) == "modal" and (expected_worker_sha256 is not None or reconcile_only):
            from .modal_backend import BACKGROUND_FUNCTION

            worker = sdk.Function.from_name(cfg.modal_app, BACKGROUND_FUNCTION,
                                            environment_name=cfg.modal_environment, client=client)
            try:
                worker.hydrate()
            except Exception:
                if not reconcile_only:
                    raise ConnectionError("WORKER_VERSION_MISMATCH") from None
                worker = None
            if worker is not None:
                transport.binding["background_function_id"] = worker.object_id
            if deployment_lookup(client, cfg.modal_app, cfg.modal_environment) != identity:
                raise ConnectionError("DEPLOYMENT_CHANGED")
            transport.authorization_expires_at = profile.expires_at.timestamp()
        transport.reconcile_only = bool(reconcile_only)
        transport.observe_expired = bool(observe_expired)
        return transport
    except BaseException:
        if client is not None:
            close_client(client)
        raise


def close_client(client):
    try:
        client.close()
    except Exception:
        pass  # A discarded client is never cached or reused.
