"""Reason-aware Recovery accounting and the opt-in ``adaptive`` retry policy (fast engine only).

Evidence (PERFORMANCE_OPTIMIZATION.md section 15, MEASURED on the same 816 failed rows in four production runs,
Original V2 / v13 / v14 / v15): rows whose first failure was BYTE_LIMIT were recovered 145/168 and 20/24 every
time; FETCH_TIMEOUT 0/80, HTTP_SERVER_ERROR 0/31 and http->https rewrites answered 403 0/83 were never recovered,
yet in v15 the timeouts alone held the L4 container for ~1,000 s after the last successful Recovery.

``full`` (default): attempts, delays and order are exactly those of ``RecoveryMedia``; the ledger only records.
``adaptive`` (opt-in, ``PC_RECOVERY_POLICY=adaptive``, unvalidated until measured on Modal):
* order: proven strategies first (oversized stream, then same-host rewrite, then other transient causes,
  timeouts last);
* per-cause attempt budgets: oversized streams and 429 keep the full 4 attempts; 5xx / connection errors get 2;
  a source that timed out gets 1 more attempt;
* a per-pass host circuit: after ``circuit`` timeouts on one host with no success there, further timeout-cause
  sources on that host are deferred without a network attempt. Any success on that host closes it. It is never
  persisted or shared between jobs (no blacklist);
* attempt budgets accumulate across Pause/Resume (the ledger is checkpointed), so a resumed pass does not
  restart exhausted transient sources.
Every source of every eligible row is still tried at least once per job unless its host circuit is open, and
deferred rows stay FAILED with an explicit reason (a new job or ``PC_RECOVERY_POLICY=full`` retries them).
Labels are never produced here: only media fetch scheduling and accounting.
"""

import threading
from collections import Counter
from urllib.parse import urlsplit

VERSION = 1
POLICIES = ("full", "adaptive")
FULL_DELAYS = (2, 8, 20)  # Must equal production_recovery.RECOVERY_DELAYS (asserted in tests).

# Initial-pass failure code -> class. Anything else is "unknown" and keeps the full budget.
CLASSES = {
    "BYTE_LIMIT": "size",
    "FETCH_TIMEOUT": "timeout",
    "HTTP_SERVER_ERROR": "server", "EMPTY_MEDIA": "server",
    "HTTP_RATE_LIMIT": "rate_limit",
    "FETCH_ERROR": "connection", "DNS_ERROR": "connection", "TLS_ERROR": "connection",
    "MEDIA_SCOPE_BLOCKED": "rewrite",  # Eligible only through a same-host http->https / Dropbox rewrite.
}
# Recovery-time failure code -> kind, used for the per-row outcome.
PERMANENT = frozenset({"HTTP_ACCESS_DENIED", "HTTP_UNAVAILABLE", "HTTP_ERROR", "DECODE_ERROR", "DECODE_NOT_MEDIA",
                       "IMAGE_SOURCE_PIXEL_LIMIT", "IMAGE_DECODE_PIXEL_LIMIT", "PDF_SOURCE_PIXEL_LIMIT",
                       "PDF_RENDER_PIXEL_LIMIT", "DECODE_PDF_PROTECTED", "DECODE_PDF_EMPTY", "DECODE_PDF_GEOMETRY",
                       "BYTE_LIMIT"})
SECURITY = frozenset({"MEDIA_SCOPE_BLOCKED", "HTTP_REDIRECT"})
ATTEMPTS = {"full": {}, "adaptive": {"size": 4, "rate_limit": 4, "server": 2, "connection": 2, "timeout": 1,
                                     "rewrite": 1, "unknown": 4}}
PRIORITY = {"size": 0, "rewrite": 1, "rate_limit": 2, "server": 2, "connection": 2, "unknown": 2, "timeout": 3}
CIRCUIT = 6


def classify(code):
    return CLASSES.get(code, "unknown")


def policy_from_env(env):
    value = env.get("PC_RECOVERY_POLICY", "full").strip() or "full"
    return value if value in POLICIES else "full"


def row_class(causes):
    """The most promising class among a row's sources (a row is tried in the slot of its best source)."""
    classes = [classify(code) for code in (causes or {}).values()] or ["unknown"]
    return min(classes, key=lambda name: PRIORITY[name])


def recovery_order(indices, base_key, causes, policy):
    """``full``: the frozen V2 order (``base_key``). ``adaptive``: class priority first, then the same key."""
    if policy == "full":
        return sorted(indices, key=base_key)
    return sorted(indices, key=lambda i: (PRIORITY[row_class(causes.get(str(i)))], base_key(i)))


class RecoveryDeferred(Exception):
    """Raised instead of a network attempt; never retryable. ``reason`` is recorded in the ledger."""

    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


class RecoveryLedger:
    """Per-row, per-source attempt accounting for one job's Recovery pass, restorable from ``snapshot()``.

    Rows are original row indices; sources are the sha256 references already stored in the background state
    (never URLs). ``attempts`` counts fetch attempts issued by Recovery (one per retry-loop iteration);
    ``shared`` counts attempts answered by an identical in-flight or reused fetch inside this job.
    """

    def __init__(self, policy, causes, snapshot=None, *, circuit=CIRCUIT):
        if policy not in POLICIES:
            raise ValueError("Unknown Recovery policy")
        if snapshot is not None and (snapshot.get("version") != VERSION or snapshot.get("policy") != policy):
            snapshot = None  # A ledger from another policy/version only loses accounting, never correctness.
        self.policy, self.causes, self.circuit = policy, causes or {}, circuit
        self._lock = threading.Lock()
        self.rows = {key: dict(value) for key, value in (snapshot or {}).get("rows", {}).items()}
        self._hosts = {}  # Per pass only: host -> {"timeouts": n, "ok": n}.

    # -- planning -----------------------------------------------------------------------------------------
    def cause(self, index, ref):
        return (self.causes.get(str(index)) or {}).get(ref, "UNKNOWN")

    def delays(self, index, ref):
        """Retry delays for one source (the first attempt has none). ``full`` keeps the frozen schedule."""
        budget = ATTEMPTS[self.policy].get(classify(self.cause(index, ref)))
        if budget is None:
            return FULL_DELAYS
        return FULL_DELAYS[:max(0, budget - 1)]

    def check(self, index, ref, url):
        """Raise ``RecoveryDeferred`` when ``adaptive`` would spend a network attempt it has evidence against."""
        if self.policy != "adaptive":
            return
        kind = classify(self.cause(index, ref))
        with self._lock:
            source = self._source(index, ref)
            budget = ATTEMPTS["adaptive"][kind]
            reason = None
            if not source["ok"] and source["attempts"] >= budget:
                reason = "ATTEMPTS_EXHAUSTED"
            host = self._hosts.get(urlsplit(url).hostname or "")
            if reason is None and kind in ("timeout", "server") and host and not host["ok"]                     and host["timeouts"] >= self.circuit:
                reason = "HOST_CIRCUIT"
            if reason is not None:
                source["last"] = reason
                source["deferred"] = source.get("deferred", 0) + 1
                raise RecoveryDeferred(reason)

    # -- recording ----------------------------------------------------------------------------------------
    def _row(self, index):
        return self.rows.setdefault(str(index), {"cause": None, "strategy": None, "sources": {},
                                                 "outcome": None, "reason": None, "executions": 0})

    def _source(self, index, ref):
        return self._row(index)["sources"].setdefault(ref[:16], {"cause": self.cause(index, ref), "attempts": 0,
                                                                 "shared": 0, "ok": 0, "last": None})

    def attempt(self, index, ref, url, *, strategy, code=None, shared=False):
        """One Recovery fetch attempt: ``code`` None means success."""
        with self._lock:
            row, source = self._row(index), self._source(index, ref)
            row["strategy"] = strategy
            source["attempts"] += 1
            source["shared"] += bool(shared)
            source["last"] = code
            if code is None:
                source["ok"] += 1
            host = self._hosts.setdefault(urlsplit(url).hostname or "", {"timeouts": 0, "ok": 0})
            if code is None:
                host["ok"] += 1
            elif code == "FETCH_TIMEOUT" and not shared:
                host["timeouts"] += 1

    def finish(self, index, *, decoded, codes):
        """Row-level media outcome of this execution. Classification success is applied by ``resolve``."""
        with self._lock:
            row = self._row(index)
            row["executions"] += 1
            causes = (self.causes.get(str(index)) or {}).values()
            row["cause"] = "+".join(sorted(set(causes))) or "UNKNOWN"
            if decoded:
                row["outcome"], row["reason"] = "media_ok", None
                return dict(row)
            lasts = {source["last"] for source in row["sources"].values()} | set(codes)
            if lasts & {"HOST_CIRCUIT", "ATTEMPTS_EXHAUSTED"}:
                reason = "HOST_CIRCUIT" if "HOST_CIRCUIT" in lasts else "ATTEMPTS_EXHAUSTED"
                row["outcome"], row["reason"] = "deferred", reason
            elif "RECOVERY_BUDGET" in lasts:
                row["outcome"], row["reason"] = "deferred", "TIME_BUDGET"
            elif lasts and lasts <= (PERMANENT | SECURITY | {None}) and lasts & SECURITY:
                row["outcome"], row["reason"] = "blocked", sorted(lasts & SECURITY)[0]
            elif lasts and lasts <= (PERMANENT | {None}):
                row["outcome"], row["reason"] = "failed", sorted(lasts - {None})[0] if lasts - {None} else None
            else:
                row["outcome"], row["reason"] = "deferred", "TRANSIENT_EXHAUSTED"
            return dict(row)

    def resolve(self, indices):
        """Rows whose Recovery classification is durable in the retry checkpoint."""
        with self._lock:
            for index in indices:
                row = self._row(index)
                row["outcome"], row["reason"] = "resolved", None

    # -- reporting ----------------------------------------------------------------------------------------
    def snapshot(self):
        with self._lock:
            return {"version": VERSION, "policy": self.policy,
                    "rows": {key: {**value, "sources": {ref: dict(item) for ref, item in value["sources"].items()}}
                             for key, value in self.rows.items()}}

    def summary(self):
        with self._lock:
            by_cause, reasons = {}, Counter()
            for row in self.rows.values():
                entry = by_cause.setdefault(row["cause"] or "UNKNOWN", Counter())
                entry["rows"] += 1
                entry[row["outcome"] or "pending"] += 1
                entry["attempts"] += sum(source["attempts"] for source in row["sources"].values())
                entry["shared"] += sum(source["shared"] for source in row["sources"].values())
                if row["outcome"] in ("deferred", "failed", "blocked"):
                    reasons[f"{row['outcome']}:{row['reason']}"] += 1
            return {"version": VERSION, "policy": self.policy, "rows": len(self.rows),
                    "by_cause": {key: dict(value) for key, value in sorted(by_cause.items())},
                    "not_recovered": dict(sorted(reasons.items())),
                    "manual_retry": sorted(int(key) for key, row in self.rows.items() if row["outcome"] == "deferred")}
