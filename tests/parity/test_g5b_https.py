import json

import pytest

from product_classifier import production_media
from verification.r03 import g5b_https


HOST = "source.example.invalid"
DEST = "destination.example.invalid"
BLOCKED = "outside.example.invalid"


def test_g5b_matrix_uses_production_guard_and_redacts(monkeypatch):
    hits = []
    endpoints = {name: f"https://{HOST}/{name}?sig=TEST-SIGNED-VALUE" for name in g5b_https.EXPECTED}

    class Response:
        def __init__(self, status=200, destination=None):
            self.status = status
            self.destination = destination

        def getheader(self, name, default=None):
            return {"Location": self.destination, "Content-Type": "image/png"}.get(name, default)

        def read(self, size):
            return g5b_https.FIXTURE.read_bytes()[:size]

    class Connection:
        def __init__(self, host, timeout):
            self.host = host
            assert timeout == 35

        def request(self, method, target, headers):
            assert method == "GET"
            self.route = target.partition("?")[0]
            hits.append((self.host, self.route))

        def close(self):
            pass

        def getresponse(self):
            if self.route == "/timeout":
                raise TimeoutError("TEST-SIGNED-VALUE")
            if self.route == "/network_failure":
                raise OSError("TEST-SIGNED-VALUE")
            return {
                "/redirect_allowed": Response(302, f"https://{DEST}/image"),
                "/redirect_blocked": Response(302, f"https://{BLOCKED}/image"),
                "/http_403": Response(403), "/http_404": Response(404),
            }.get(self.route, Response())

    monkeypatch.setattr(production_media, "_PublicHTTPS", Connection)
    report = g5b_https.run([HOST, DEST], endpoints)
    assert len(report["cases"]) == 9 and all(row["passed"] for row in report["cases"])
    assert (DEST, "/image") in hits and not any(host == BLOCKED for host, _ in hits)
    assert "TEST-SIGNED-VALUE" not in json.dumps(report)
    assert sum(bool(row["failure"]) for row in report["cases"]) == 5
    assert hits.count((HOST, "/http_403")) == 1  # The valid design never fetches its thumbnail.


def test_g5b_manifest_fails_closed_for_missing_approval_expiry_and_wrong_host(tmp_path):
    path = tmp_path / "scope.json"
    data = {"approval_reference": "fixture-approval", "endpoint_owner": "fixture-owner",
            "expires_at": "2099-12-07T23:59:59+07:00", "probe_hosts": [HOST],
            "endpoints": {name: f"https://{HOST}/{name}" for name in g5b_https.EXPECTED}}
    path.write_text(json.dumps(data))
    assert g5b_https.approved_manifest(path)[1] == data["endpoints"]
    for override in ({"approval_reference": ""}, {"expires_at": "2000-01-01T00:00:00Z"}, {"probe_hosts": [DEST]}):
        path.write_text(json.dumps(dict(data, **override)))
        with pytest.raises(ValueError):
            g5b_https.approved_manifest(path)
