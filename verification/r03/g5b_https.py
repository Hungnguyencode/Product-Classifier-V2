"""CPU-only G5-B probe for a private, explicitly approved HTTPS fixture manifest."""

import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

from product_classifier.classifier_v2 import ClassifierV2
from product_classifier.config import SOURCE_FIELDS, V1Config
from product_classifier.media import MediaLoader
from product_classifier.production_media import ApprovedMedia, MediaAccessError, MediaResponseError, approved_target


EXPECTED = {
    "valid": "ok", "redirect_allowed": "ok", "redirect_blocked": "blocked",
    "http_403": "access_denied", "http_404": "not_found", "timeout": "timeout",
    "network_failure": "network_failure",
}
FIXTURE = Path(__file__).resolve().parents[1] / "c07/fixtures/media/c06-smoke-1-1.png"


def approved_manifest(path):
    data = json.loads(path.read_bytes())
    if not data["approval_reference"].strip() or not data["endpoint_owner"].strip():
        raise ValueError("Missing explicit endpoint approval")
    until = datetime.fromisoformat(data["expires_at"])
    if until.tzinfo is None or until <= datetime.now(timezone.utc):
        raise ValueError("Missing or expired testing window")
    hosts, endpoints = data["probe_hosts"], data["endpoints"]
    if (not isinstance(hosts, list) or not hosts or not all(isinstance(host, str) for host in hosts)
            or endpoints.keys() != EXPECTED.keys() or len(set(endpoints.values())) != len(EXPECTED)):
        raise ValueError("Invalid G5-B fixture scope")
    for url in endpoints.values():
        approved_target(url, hosts)
        if "|" in url:
            raise ValueError("Expected one URL per fixture")
    return hosts, endpoints


def run(hosts, endpoints):
    config = V1Config()
    transport = ApprovedMedia(hosts, config.max_download_bytes)
    loader = MediaLoader(config)
    fixture_hash = hashlib.sha256(FIXTURE.read_bytes()).digest()
    fetches = []

    def fetch(url):
        outcome = "ok"
        try:
            data, mime = transport.fetch(url)
            if hashlib.sha256(data).digest() != fixture_hash:
                outcome = "unexpected_body"
                raise ValueError("Fixture content mismatch")
            return data, mime
        except MediaAccessError:
            outcome = "blocked"
            raise
        except MediaResponseError as exc:
            outcome = exc.reason
            raise
        except TimeoutError:
            outcome = "timeout"
            raise
        except OSError:
            outcome = "network_failure"
            raise
        finally:
            fetches.append(outcome)

    loader.fetch_bytes = fetch
    cases = [(name, [name], None, [expect], "design" if expect == "ok" else None)
             for name, expect in EXPECTED.items()]
    cases.extend((
        ("fallback", ["http_404"], "valid", ["not_found", "ok"], "thumbnail"),
        ("design_priority", ["valid", "redirect_allowed"], "http_403", ["ok", "ok"], "design"),
    ))
    classifier = ClassifierV2((None, None, None))
    records = []
    for index, (name, designs, thumbnail, expected_fetches, source) in enumerate(cases):
        fetches.clear()
        row = dict.fromkeys(SOURCE_FIELDS, "")
        row.update(designs="|".join(endpoints[key] for key in designs), thumbnail=endpoints.get(thumbnail, ""))
        loaded = loader.load_row(index, row)
        sources = [item["source"] for item in loaded["artworks"]]
        failure = None
        if not sources:
            # Actual empty-media branch of V2. No helpers or Qwen can be called.
            failure, _ = classifier.classify(index, row, loaded, None)
        expected_sources = [source] * expected_fetches.count("ok") if source else []
        passed = fetches == expected_fetches and sources == expected_sources
        if source is None:
            passed &= (failure is not None and failure["status"] == "failed" and failure["classification"] is None
                       and failure["errors"] == ["MEDIA_ERROR", "NO_DECODABLE_MEDIA"])
        records.append({"case": name, "fetch_outcomes": list(fetches), "decoded_sources": sources,
                        "failure": failure, "passed": passed})
    return {"mode": "local_cpu_media_only", "source_destination_logs_verified": False, "cases": records}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", required=True, type=Path)
    args = parser.parse_args()
    try:
        report = run(*approved_manifest(args.manifest))
    except (OSError, TypeError, ValueError, KeyError, AttributeError) as exc:
        parser.exit(1, f"G5-B probe stopped ({type(exc).__name__}). Inspect the private scope locally.\n")
    print(json.dumps(report, indent=2))
    return 0 if all(row["passed"] for row in report["cases"]) else 1


if __name__ == "__main__":
    raise SystemExit(main())
