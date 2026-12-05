"""Intelligent Recovery (PERFORMANCE_OPTIMIZATION.md section 15): accounting, opt-in adaptive policy, reuse.

The ``full`` policy must reproduce the frozen RecoveryMedia schedule exactly; ``adaptive`` only spends fewer
network attempts on causes that never recovered in production, never changes a label and never hides an
alternative source.
"""

import io
import threading
import time

import pytest
from PIL import Image

from product_classifier.fast_v2 import recovery as policy
from product_classifier.fast_v2.media import DecodedReuse
from product_classifier.fast_v2.recovery import RecoveryLedger, recovery_order
from product_classifier.production_media import MediaResponseError
from product_classifier.production_recovery import RECOVERY_DELAYS, RecoveryMedia

HOSTS = ("a.example", "b.example", "c.example")


def png():
    out = io.BytesIO()
    Image.new("RGB", (8, 8), (200, 10, 10)).save(out, "PNG")
    return out.getvalue()


class Net:
    """Scripted transport: ``plan[name]`` is a list of outcomes per call (last one repeats)."""

    def __init__(self, plan):
        self.plan, self.calls, self.lock = plan, [], threading.Lock()

    def __call__(self, url):
        name = url.rsplit("/", 1)[-1]
        with self.lock:
            self.calls.append(name)
            outcomes = self.plan[name]
            outcome = outcomes[min(len([c for c in self.calls if c == name]) - 1, len(outcomes) - 1)]
        if outcome == "timeout":
            raise TimeoutError()
        if outcome in ("server_unavailable", "access_denied", "not_found"):
            raise MediaResponseError(outcome, "BODY_NOT_LOGGED")
        return png(), "image/png"


def row(url, thumbnail=""):
    return {"designs": url, "thumbnail": thumbnail, "title": "t"}


def initial(rows, net):
    media = RecoveryMedia(HOSTS, sleep=lambda s: None)
    media.transport.fetch = net
    for index, item in enumerate(rows):
        media.load_row(index, dict(item))
    return media


def retry(first, net, name, *, snapshot=None, circuit=policy.CIRCUIT, sleeps=None):
    order = sorted(first.eligible)
    media = RecoveryMedia(HOSTS, retry_sources=[first.eligible[i] for i in order],
                          large_sources=[first.oversized.get(i, ()) for i in order], source_indices=order,
                          sleep=(sleeps.append if sleeps is not None else lambda s: None), jitter=lambda: 0.0)
    media.transport.fetch = net
    media.ledger = RecoveryLedger(name, {str(i): first.causes[i] for i in order}, snapshot, circuit=circuit)
    return media, order


def run(media, rows, order):
    return {order[k]: media.load_row(k, dict(rows[order[k]])) for k in range(len(order))}


def test_full_policy_keeps_the_frozen_schedule_and_counts_every_attempt(capsys):
    assert policy.FULL_DELAYS == RECOVERY_DELAYS
    rows = [row("https://a.example/t0")]
    net = Net({"t0": ["timeout"]})
    first = initial(rows, net)
    assert first.causes == {0: {next(iter(first.eligible[0])): "FETCH_TIMEOUT"}}
    sleeps = []
    media, order = retry(first, net, "full", sleeps=sleeps)
    run(media, rows, order)
    assert net.calls.count("t0") == 1 + 4 and sleeps == list(RECOVERY_DELAYS)  # Exactly the V2 schedule.
    entry = media.ledger.snapshot()["rows"]["0"]
    assert sum(s["attempts"] for s in entry["sources"].values()) == 4
    assert entry["outcome"] == "deferred" and entry["reason"] == "TRANSIENT_EXHAUSTED"
    log = capsys.readouterr().out.splitlines()[-1]
    assert '"attempts": 4' in log and '"cause": "FETCH_TIMEOUT"' in log and "https://" not in log


def test_without_a_ledger_recovery_is_byte_for_byte_the_v2_path(capsys):
    rows = [row("https://a.example/t0")]
    net = Net({"t0": ["timeout"]})
    first = initial(rows, net)
    order = sorted(first.eligible)
    media = RecoveryMedia(HOSTS, retry_sources=[first.eligible[i] for i in order], large_sources=[()],
                          source_indices=order, sleep=lambda s: None)
    media.transport.fetch = net
    run(media, rows, order)
    assert net.calls.count("t0") == 5
    assert capsys.readouterr().out.splitlines()[-1] == (
        'RECOVERY_MEDIA {"row_index": 0, "phase": "recovery", "decoded": false, "streamed": false, '
        '"codes": ["FETCH_TIMEOUT"]}')


def test_adaptive_budgets_follow_the_cause_and_never_touch_labels():
    rows = [row("https://a.example/t0"), row("https://b.example/s0"), row("https://c.example/d0")]
    net = Net({"t0": ["timeout"], "s0": ["server_unavailable"], "d0": ["timeout", "access_denied"]})
    first = initial(rows, net)
    sleeps = []
    media, order = retry(first, net, "adaptive", sleeps=sleeps)
    loaded = run(media, rows, order)
    assert net.calls.count("t0") == 1 + 1  # Timeout cause: one more attempt, no back-off.
    assert net.calls.count("s0") == 1 + 2 and sleeps == [2]  # 5xx: two attempts, one short back-off.
    rows_ledger = media.ledger.snapshot()["rows"]
    assert rows_ledger["2"]["outcome"] == "failed" and rows_ledger["2"]["reason"] == "HTTP_ACCESS_DENIED"
    assert all(not item["artworks"] for item in loaded.values())  # Only media scheduling, no classification.


def test_host_circuit_defers_only_timeout_causes_on_that_host_and_keeps_alternative_media():
    rows = [row(f"https://a.example/t{i}") for i in range(8)]
    rows.append(row("https://a.example/t8", thumbnail="https://b.example/ok8"))  # Alternative source.
    net = Net({**{f"t{i}": ["timeout"] for i in range(9)}, "ok8": ["timeout", "ok"]})
    first = initial(rows, net)
    media, order = retry(first, net, "adaptive", circuit=3)
    loaded = run(media, rows, order)
    attempted = [f"t{i}" for i in range(9) if net.calls.count(f"t{i}") == 2]
    assert len(attempted) == 3  # Circuit opens after 3 timeouts on a.example with no success there.
    snapshot = media.ledger.snapshot()["rows"]
    assert [snapshot[str(i)]["reason"] for i in range(3, 8)] == ["HOST_CIRCUIT"] * 5
    assert loaded[8]["artworks"] and snapshot["8"]["outcome"] == "media_ok"  # The thumbnail was still tried.
    summary = media.ledger.summary()
    assert summary["manual_retry"] == list(range(8))  # Exhausted (0-2) and circuit-deferred (3-7) rows.
    assert summary["not_recovered"] == {"deferred:HOST_CIRCUIT": 5, "deferred:TRANSIENT_EXHAUSTED": 3}


def test_a_success_closes_the_circuit_and_oversized_streams_are_never_deferred():
    rows = [row(f"https://a.example/t{i}") for i in range(5)]
    net = Net({f"t{i}": ["timeout"] for i in range(5)})
    first = initial(rows, net)
    media, order = retry(first, net, "adaptive", circuit=1)
    run(media, rows, order)
    reasons = {k: v["reason"] for k, v in media.ledger.snapshot()["rows"].items()}
    assert reasons["0"] == "TRANSIENT_EXHAUSTED" and {reasons[str(i)] for i in range(1, 5)} == {"HOST_CIRCUIT"}
    ledger = RecoveryLedger("adaptive", {"9": {"r" * 64: "BYTE_LIMIT"}, "3": {"z" * 64: "FETCH_TIMEOUT"}},
                            circuit=1)
    ledger.attempt(1, "x" * 64, "https://a.example/x", strategy="fetch", code="FETCH_TIMEOUT")
    ledger.check(9, "r" * 64, "https://a.example/big")  # Oversized stream: never deferred by the circuit.
    with pytest.raises(policy.RecoveryDeferred):
        ledger.check(3, "z" * 64, "https://a.example/z")
    ledger.attempt(2, "y" * 64, "https://a.example/y", strategy="fetch")  # One success on the host...
    ledger.check(3, "z" * 64, "https://a.example/z")  # ...closes the circuit for later timeout causes.


def test_budget_exhaustion_is_reported_as_its_own_cause_only_with_accounting(capsys):
    rows = [row("https://a.example/t0")]
    net = Net({"t0": ["timeout"]})
    first = initial(rows, net)
    for name in (None, "full"):
        order = sorted(first.eligible)
        media = RecoveryMedia(HOSTS, retry_sources=[first.eligible[0]], large_sources=[()], source_indices=order,
                              sleep=lambda s: None, seconds=0)
        media.transport.fetch = net
        if name:
            media.ledger = RecoveryLedger(name, {"0": first.causes[0]})
        run(media, rows, order)
        last = capsys.readouterr().out.splitlines()[-1]
        assert ('"RECOVERY_BUDGET"' in last) == bool(name) and ('"MEDIA_SCOPE_BLOCKED"' in last) != bool(name)
    assert media.ledger.snapshot()["rows"]["0"]["reason"] == "TIME_BUDGET"


def test_attempts_accumulate_across_pause_and_resume():
    rows = [row("https://a.example/t0"), row("https://b.example/ok1")]
    net = Net({"t0": ["timeout"], "ok1": ["timeout", "ok"]})
    first = initial(rows, net)
    media, order = retry(first, net, "adaptive")
    run(media, rows, order)
    snapshot = media.ledger.snapshot()
    snapshot = __import__("json").loads(__import__("json").dumps(snapshot))  # Through state.json.
    resumed, _ = retry(first, net, "adaptive", snapshot=snapshot)
    before = list(net.calls)
    run(resumed, rows, order)  # The rows in flight at Pause are loaded again after Resume.
    new = net.calls[len(before):]
    assert new.count("t0") == 0  # Exhausted timeout budget is not restarted by a Resume...
    assert new.count("ok1") == 1  # ...a source that succeeded is always fetched again (media is not persisted).
    rows_ledger = resumed.ledger.snapshot()["rows"]
    assert rows_ledger["0"]["reason"] == "ATTEMPTS_EXHAUSTED" and rows_ledger["0"]["executions"] == 2
    full, _ = retry(first, net, "full", snapshot=snapshot)  # Another policy never inherits budgets.
    assert full.ledger.rows == {}


def test_resolved_rows_are_recorded_from_durable_results():
    ledger = RecoveryLedger("full", {})
    ledger.resolve([5, 7])
    assert {k: v["outcome"] for k, v in ledger.snapshot()["rows"].items()} == {"5": "resolved", "7": "resolved"}


def test_order_full_is_the_frozen_order_and_adaptive_puts_proven_strategies_first():
    causes = {"1": {"a": "FETCH_TIMEOUT"}, "2": {"b": "BYTE_LIMIT"}, "3": {"c": "HTTP_SERVER_ERROR"},
              "4": {"d": "MEDIA_SCOPE_BLOCKED"}, "5": {"e": "FETCH_TIMEOUT", "f": "BYTE_LIMIT"}}

    def base(i):
        return -i

    assert recovery_order([1, 2, 3, 4, 5, 6], base, causes, "full") == [6, 5, 4, 3, 2, 1]
    assert recovery_order([1, 2, 3, 4, 5, 6], base, causes, "adaptive") == [5, 2, 4, 6, 3, 1]
    assert policy.policy_from_env({}) == "full" and policy.policy_from_env({"PC_RECOVERY_POLICY": "x"}) == "full"
    assert policy.policy_from_env({"PC_RECOVERY_POLICY": "adaptive"}) == "adaptive"
    with pytest.raises(ValueError):
        RecoveryLedger("aggressive", {})


def pages(tag):
    return [(Image.new("RGB", (4, 4), tag), 1)], False, 1


def test_decoded_reuse_is_single_flight_with_private_copies():
    reuse, loads, gate = DecodedReuse(1 << 20), [], threading.Event()

    def load(url):
        loads.append(url)
        gate.wait(2)
        return pages((1, 2, 3))

    out = []
    threads = [threading.Thread(target=lambda: out.append(reuse("https://a.example/x", load))) for _ in range(3)]
    for thread in threads:
        thread.start()
    time.sleep(0.1)
    gate.set()
    for thread in threads:
        thread.join()
    assert loads == ["https://a.example/x"] and sorted(shared for _, shared in out) == [False, True, True]
    images = [value[0][0][0] for value, _ in out]
    images[0].putpixel((0, 0), (9, 9, 9))
    assert images[1].getpixel((0, 0)) == (1, 2, 3)  # Distinct rows never share a mutable image.
    assert reuse("https://a.example/x", load)[1] is True and len(loads) == 1
    assert reuse("https://a.example/y", load)[1] is False and len(loads) == 2  # Different URL, own transfer.


def test_decoded_reuse_never_shares_a_failure_and_respects_its_budget():
    reuse, calls = DecodedReuse(4 * 4 * 3), []

    def flaky(url):
        calls.append(url)
        if len(calls) == 1:
            raise TimeoutError()
        return pages((0, 0, 0))

    with pytest.raises(TimeoutError):
        reuse("https://a.example/x", flaky)
    assert reuse("https://a.example/x", flaky)[1] is False and len(calls) == 2  # Own attempt after a failure.
    reuse("https://a.example/z", lambda url: pages((5, 5, 5)))
    assert reuse.stats()["bytes"] <= 4 * 4 * 3  # Oldest entry evicted.
    with pytest.raises(ValueError):
        DecodedReuse(0)


def test_recovery_uses_reuse_for_oversized_streams_and_counts_it_as_shared():
    media = RecoveryMedia(HOSTS)
    media.large_reuse = DecodedReuse(1 << 20)
    streamed = []
    media._stream_decode_once = lambda url: streamed.append(url) or pages((1, 1, 1))
    media._local.shared = None
    assert media._stream_decode("https://a.example/big")[0][0][0].size == (4, 4) and media._local.shared is False
    media._stream_decode("https://a.example/big")
    assert streamed == ["https://a.example/big"] and media._local.shared is True
