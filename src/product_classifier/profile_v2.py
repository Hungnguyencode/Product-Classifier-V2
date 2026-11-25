"""Opt-in wall and calling-thread CPU timings for an engine run."""

import time
import traceback
from collections import defaultdict
from contextlib import contextmanager, nullcontext
from threading import Lock


def trace_span(profile, stage, **fields):
    return profile.span(stage, **fields) if profile is not None else nullcontext()


class ExecutionProfile:
    def __init__(self):
        self.origin = time.perf_counter_ns()
        self._events = []
        self._lock = Lock()

    def mark(self, stage, start, end, *, cpu_ns=0, **fields):
        with self._lock:
            self._events.append(dict(stage=stage, start_ns=start - self.origin,
                                     end_ns=end - self.origin, cpu_ns=cpu_ns, **fields))

    @contextmanager
    def span(self, stage, **fields):
        start, cpu = time.perf_counter_ns(), time.thread_time_ns()
        try:
            yield
        except Exception as exc:
            fields.update(error_type=type(exc).__name__, error_message=str(exc),
                          traceback=traceback.format_exc())
            raise
        finally:
            self.mark(stage, start, time.perf_counter_ns(), cpu_ns=time.thread_time_ns() - cpu, **fields)

    def events(self):
        with self._lock:
            return sorted(self._events, key=lambda event: event["start_ns"])

    def record_engine_error(self, exc):
        instant = time.perf_counter_ns()
        self.mark("engine_error", instant, instant, error_type=type(exc).__name__,
                  error_message=str(exc), traceback=traceback.format_exc())


def summarize(events, devices):
    grouped = defaultdict(list)
    for event in events:
        grouped[event["stage"]].append(event)
    processing = grouped["processing"][0]
    start, end = processing["start_ns"], processing["end_ns"]
    stages = {}
    for name, spans in grouped.items():
        durations = sorted((event["end_ns"] - event["start_ns"]) / 1e9 for event in spans)
        stages[name] = {
            "calls": len(spans), "wall_sum_seconds": sum(durations),
            "calling_thread_cpu_sum_seconds": sum(event["cpu_ns"] for event in spans) / 1e9,
            "p50_seconds": durations[(len(spans) * 50 + 99) // 100 - 1],
            "p95_seconds": durations[(len(spans) * 95 + 99) // 100 - 1],
        }

    activity = {}
    for device in devices:
        activity[device] = {}
        for stage in ("worker_row", "qwen_generate"):
            intervals = [(event["start_ns"], event["end_ns"]) for event in grouped[stage]
                         if event["cuda_index"] == device]
            cursor, busy, longest_gap = start, 0, 0
            for left, right in intervals:
                longest_gap = max(longest_gap, left - cursor)
                busy += max(0, right - max(cursor, left))
                cursor = max(right, cursor)
            activity[device][stage] = {
                "busy_seconds": busy / 1e9, "idle_seconds": (end - start - busy) / 1e9,
                "longest_idle_seconds": max(longest_gap, end - cursor) / 1e9,
            }

    def concurrency(stage):
        edges = sorted((event[key], change) for event in grouped[stage]
                       for key, change in (("start_ns", 1), ("end_ns", -1)))
        concurrent, overlap, peak, last = 0, 0, 0, start
        for instant, change in edges:
            if concurrent > 1:
                overlap += instant - last
            concurrent += change
            peak = max(peak, concurrent)
            last = instant
        return peak, overlap / 1e9

    peak, overlap = concurrency("qwen_generate")
    model_peak, model_overlap = concurrency("qwen_model")
    return {"stages": stages, "qwen_worker_activity": activity,
            "max_concurrent_qwen_calls": peak, "qwen_overlap_seconds": overlap,
            "max_concurrent_model_calls": model_peak, "qwen_model_overlap_seconds": model_overlap}
