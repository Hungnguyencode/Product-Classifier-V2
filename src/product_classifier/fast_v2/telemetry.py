"""Per-call setup telemetry (RC.28): one ``PC_SETUP_STEPS`` line per background call.

Observation only. Nothing here changes what runs, its order or its checks; every probe is wrapped so a failure is
reported as ``None``/a status and never reaches the job. Values are durations (``<step>``, seconds), moments
(``<step>_at``, seconds since the call entered the worker) and counts. No customer content, ids or secrets.

Steps: container (process start, import, call start), Volume reload and attempt acceptance, input read and
validation, approval/scope check, checksum per model (with bytes and throughput), imports and CUDA initialization,
model loads (Qwen, CLIP, RapidOCR, YuNet), Triton cache restore, native launcher builds, first batch (warmup), and
the moment the first customer row entered the engine compared with the moment every weight hash had passed.
"""

import os
import threading
import time
from contextlib import contextmanager

_LOCK = threading.Lock()
STEPS = {}
_ORIGIN = [time.perf_counter()]


_PROBE = [None]


def begin_call():
    """Start a fresh record for one background call (the origin of every ``*_at``). Returns this call's launcher
    probe, installed later by ``watch_launchers`` (once Triton's cache directory is set and Qwen is usable)."""
    with _LOCK:
        STEPS.clear()
        _ORIGIN[0] = time.perf_counter()
        _PROBE[0] = LauncherProbe()
        return _PROBE[0]


def watch_launchers():
    probe = _PROBE[0]
    if probe is not None and probe.status != "installed":
        try:
            probe.install()
        except Exception:  # noqa: BLE001  Telemetry never fails a call.
            probe.status = "error"


def now():
    return round(time.perf_counter() - _ORIGIN[0], 3)


def record(**values):
    with _LOCK:
        STEPS.update(values)


def mark(name):
    """The first moment ``name`` happened in this call."""
    with _LOCK:
        STEPS.setdefault(f"{name}_at", now())


@contextmanager
def step(name):
    """Duration of ``name`` (accumulated) and the moment it first started."""
    began = time.perf_counter()
    mark(name)
    try:
        yield
    finally:
        with _LOCK:
            STEPS[name] = round(STEPS.get(name, 0.0) + time.perf_counter() - began, 3)


def snapshot():
    with _LOCK:
        return dict(STEPS)


@contextmanager
def timed_attribute(owner, attribute, name):
    """Time every call of ``owner.attribute`` while the block runs (e.g. a model's ``from_pretrained``), then put
    the original back. The wrapped callable gets the same arguments and returns the same object."""
    try:
        # The raw descriptor defined on ``owner`` itself (None when inherited), to put back exactly as it was.
        original = vars(owner)[attribute] if attribute in vars(owner) else None
        current = getattr(owner, attribute)
    except Exception:  # noqa: BLE001  Diagnostics only.
        yield
        return

    def wrapper(*args, **kwargs):
        with step(name):
            return current(*args, **kwargs)

    try:
        setattr(owner, attribute, staticmethod(wrapper) if isinstance(owner, type) else wrapper)
    except Exception:  # noqa: BLE001
        yield
        return
    try:
        yield
    finally:
        if original is not None:
            setattr(owner, attribute, original)
        else:
            try:
                delattr(owner, attribute)
            except AttributeError:
                setattr(owner, attribute, current)


def snapshot_bytes(path):
    """Total size of the files in a model snapshot directory (stat only, no read)."""
    try:
        total = 0
        for folder, _, files in os.walk(path):
            for name in files:
                total += os.stat(os.path.join(folder, name)).st_size
        return total
    except OSError:
        return None


def cpu_profile(torch=None, cv2=None):
    """What the container can actually use, next to the thread counts the libraries chose."""
    out = {"os_cpu_count": os.cpu_count()}
    try:
        out["affinity_cpus"] = len(os.sched_getaffinity(0))
    except (AttributeError, OSError):
        out["affinity_cpus"] = None
    out["cgroup_cpu_quota"] = _cgroup_quota()
    usable = [value for value in (out["affinity_cpus"], out["cgroup_cpu_quota"]) if value]
    out["effective_cpus"] = min(usable) if usable else out["os_cpu_count"]
    try:
        if torch is not None:
            out["torch_threads"], out["torch_interop_threads"] = torch.get_num_threads(), torch.get_num_interop_threads()
    except Exception:  # noqa: BLE001
        pass
    try:
        if cv2 is not None:
            out["cv2_threads"] = cv2.getNumThreads()
    except Exception:  # noqa: BLE001
        pass
    for name in ("OMP_NUM_THREADS", "MKL_NUM_THREADS"):
        if os.environ.get(name):
            out[name.lower()] = os.environ[name]
    return out


def _cgroup_quota():
    """CPUs allowed by the cgroup (v2 ``cpu.max`` or v1 quota/period), or None when unlimited/unknown."""
    try:
        with open("/sys/fs/cgroup/cpu.max", encoding="ascii") as stream:
            quota, period = stream.read().split()[:2]
        return None if quota == "max" else round(int(quota) / int(period), 2)
    except (OSError, ValueError):
        pass
    try:
        with open("/sys/fs/cgroup/cpu/cpu.cfs_quota_us", encoding="ascii") as stream:
            quota = int(stream.read())
        with open("/sys/fs/cgroup/cpu/cpu.cfs_period_us", encoding="ascii") as stream:
            period = int(stream.read())
        return None if quota <= 0 else round(quota / period, 2)
    except (OSError, ValueError):
        return None


class LauncherProbe:
    """Counts and times Triton's native launcher builds (the C compiler run Triton does in each new process for
    every kernel, because the persistent cache never restores host code). Observation only; ``status`` says
    whether the hook point exists in the installed Triton."""

    TARGETS = (("triton.backends.nvidia.driver", "compile_module_from_src"),
               ("triton.runtime.build", "compile_module_from_src"))

    def __init__(self):
        self.builds, self.seconds, self.status = 0, 0.0, "unavailable"
        self._lock = threading.Lock()
        self._restore = []

    def install(self):
        import importlib

        for module_name, attribute in self.TARGETS:
            try:
                module = importlib.import_module(module_name)
                original = getattr(module, attribute)
            except Exception:  # noqa: BLE001  Not this Triton layout.
                continue
            if getattr(original, "_pc_launcher_probe", False):
                continue

            def timed(*args, __original=original, **kwargs):
                began = time.perf_counter()
                try:
                    return __original(*args, **kwargs)
                finally:
                    with self._lock:
                        self.builds += 1
                        self.seconds += time.perf_counter() - began

            timed._pc_launcher_probe = True
            setattr(module, attribute, timed)
            self._restore.append((module, attribute, original))
            self.status = "installed"
        return self

    def remove(self):
        while self._restore:
            module, attribute, original = self._restore.pop()
            setattr(module, attribute, original)

    def report(self):
        with self._lock:
            return {"launcher_status": self.status, "launcher_builds": self.builds,
                    "launcher_build_seconds": round(self.seconds, 3)}
