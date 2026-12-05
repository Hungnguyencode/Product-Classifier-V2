"""Opt-in performance layer for the frozen V2 engine.

Nothing here is imported by the RC.25 worker bundle (``production.WORKER_MODULES``), so the deployed worker
fingerprint is unchanged and the original ``ClassificationEngine`` stays the default. See PERFORMANCE_OPTIMIZATION.md.
"""

from .engine import FastConfig, FastClassificationEngine, make_engine
from .router import RouterConfig, RouterError

__all__ = ["FastConfig", "FastClassificationEngine", "RouterConfig", "RouterError", "make_engine"]
