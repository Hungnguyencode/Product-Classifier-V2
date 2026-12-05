"""The media benchmark body, offline: fake transport, fake Qwen. Proves the arms apply identical policies."""

from pathlib import Path

from product_classifier import production_recovery as pr
from product_classifier.production_media import MediaResponseError
from verification.perf.media_bench import media_arm, token_arm

from .fakes import FakeQwen, art, row, runtime
from .test_media import png


def test_arms_share_recovery_semantics_and_report_recovery_success(tmp_path, monkeypatch):
    monkeypatch.setattr(pr, "RECOVERY_DELAYS", (0.01, 0.01, 0.01))
    seen = {}

    def fake_fetch(self, url):
        seen[url] = seen.get(url, 0) + 1
        if "dead" in url:
            raise MediaResponseError("not_found", "x")
        if "flaky" in url and seen[url] < 2:
            raise MediaResponseError("server_unavailable", "x")
        return png(), "image/png"

    monkeypatch.setattr(pr.ApprovedMedia, "fetch", fake_fetch)
    rows = [dict(row(f"t{i}"), designs=f"https://a.example/{kind}{i}.png")
            for i, kind in enumerate(["ok", "flaky", "dead", "ok", "flaky", "dead"])]
    reports = {}
    for name, workers, adaptive in (("v13", 4, False), ("new", 24, True)):
        seen.clear()
        reports[name] = media_arm(name, rows, {"a.example"}, runtime(FakeQwen(batched=True)), "sha", tmp_path,
                                  media_workers=workers, adaptive=adaptive, first_pass=0, batch_size=4)
    for report in reports.values():
        assert report["eligible"] == 2 and report["recovered"] == 2  # Flaky rows recover; dead rows stay failed.
        assert report["failure_reasons"]["NO_DECODABLE_MEDIA"] == 1 or report["failure_reasons"]
        assert [r["status"] for r in report["final"]].count("failed") == 2
    assert reports["v13"]["final"] == reports["new"]["final"]  # Same labels, statuses, errors.


def test_token_arm_runs_on_prefetched_media(tmp_path):
    rows = [row(f"t{i}") for i in range(5)]
    loaded = {i: {"artworks": [art(bytes([i]))], "errors": []} for i in range(5)}
    for fp in (0, 96):
        report = token_arm(f"fp{fp}", rows, loaded, runtime(FakeQwen(batched=True)), "sha", tmp_path, first_pass=fp)
        assert report["state"] == "COMPLETED" and len(report["final"]) == 5


def test_fixed_gate_never_shrinks_on_timeouts_and_pauses_only_on_rate_limits():
    from product_classifier.fast_v2.media import HostGate

    now = [100.0]
    gate = HostGate(4, mode="fixed", clock=lambda: now[0])
    timeout = gate.gate(lambda url: (_ for _ in ()).throw(TimeoutError("slow host")))
    for _ in range(5):
        try:
            timeout("https://slow.example/x")
        except TimeoutError:
            pass
    assert gate.limits()["slow.example"] == 4 and gate.stats["throttles"] == 0  # The rejected collapse is gone.
    limited = MediaResponseError("rate_limited", "x", retry_after=30)
    try:
        gate.gate(lambda url: (_ for _ in ()).throw(limited))("https://busy.example/x")
    except MediaResponseError:
        pass
    assert gate.stats["throttles"] == 1 and gate._hosts["busy.example"]["paused_until"] == 130.0
    assert gate.limits()["busy.example"] == 4


def test_media_plan_runs_offline_with_emulated_inference(tmp_path, monkeypatch):
    from verification.perf import final_media

    monkeypatch.setattr(pr, "RECOVERY_DELAYS", (0.01, 0.01, 0.01))
    monkeypatch.setattr(pr.ApprovedMedia, "fetch", lambda self, url: (png(), "image/png"))
    monkeypatch.setattr(final_media.EmulatedQwen, "__init__", lambda self, base=0.0, per_sample=0.0: (
        setattr(self, "base", 0.0), setattr(self, "per_sample", 0.0)) and None)
    rows = [dict(row(f"t{i}"), designs=f"https://a.example/{i}.png") for i in range(5)]
    report = final_media.run_media_plan({"rows": rows, "hosts": ["a.example"]},
                                        {"arms": [{"name": "A", "loaders": 4}, {"name": "B", "loaders": 12, "gate": "fixed"}]})
    assert [r["status"] for r in report["arms"]["A"]["final"]] == ["completed"] * 5
    assert report["arms"]["A"]["final"] == report["arms"]["B"]["final"]


def test_production_hook_uses_the_measured_fixed_gate(monkeypatch):
    from product_classifier import modal_background
    from product_classifier.fast_v2 import media as fast_media

    seen = {}
    monkeypatch.setattr(fast_media, "accelerate", lambda media, **kw: seen.update(kw) or "accel")
    target = type("Media", (), {"transport": object(), "media": object()})()
    monkeypatch.setenv("PC_ENGINE", "fast")
    monkeypatch.delenv("PC_FAST_HOST_LIMIT", raising=False)
    assert modal_background._accelerated(target) is target and not seen  # Off unless requested.
    monkeypatch.setenv("PC_FAST_HOST_LIMIT", "4")
    modal_background._accelerated(target)
    # Reuse of identical URLs stays off unless PC_FAST_REUSE_MB is set (section 15).
    assert seen == {"host_limit": 4, "mode": "fixed", "dedup_bytes": 0, "reuse_bytes": 0, "large_downloads": 4}
    for value, expected in (("0", 0), ("2", 2), ("99", 4), ("x", 4)):  # 0 = frozen serial large-stream path.
        monkeypatch.setenv("PC_FAST_LARGE_DOWNLOADS", value)
        modal_background._accelerated(target)
        assert seen["large_downloads"] == expected
    for value, expected in (("256", 256 << 20), ("0", 0), ("2048", 0), ("x", 0)):
        monkeypatch.setenv("PC_FAST_REUSE_MB", value)
        modal_background._accelerated(target)
        assert seen["reuse_bytes"] == seen["dedup_bytes"] == expected
