"""RC.28 research telemetry on the Desktop side: one desktop.log line per observed state change of a Cloud job, with
the time since spawn, the artifact download time and the UNKNOWN cause (exception type name only)."""
from __future__ import annotations

import logging
import time
from types import SimpleNamespace

from product_classifier.modal_backend import ModalTransport
from product_classifier.ui_backend import C05ProductionEngineAdapter

JOB = "0044f3b089634cd3"


def test_each_state_change_is_logged_once_with_durations_and_no_content(caplog):
    caplog.set_level(logging.INFO, logger="product_classifier.timeline")
    log = C05ProductionEngineAdapter._log_transition
    spawned = time.time() - 120
    log(JOB, "QUEUED", {"state": "QUEUED", "modal_spawn_started_at": spawned, "attempt": 1}, None)  # Unchanged.
    log(JOB, "QUEUED", {"state": "RUNNING", "modal_spawn_started_at": spawned, "attempt": 1,
                        "background_progress": {"processed": 3}, "media_hosts": ["cdn.example.com"]}, None)
    log(JOB, "RUNNING", {"state": "UNKNOWN", "unknown_reason": "ARTIFACT_FETCH", "attempt": 1,
                         "modal_spawn_started_at": spawned}, 0.84)
    log(JOB, "UNKNOWN", {"state": "COMPLETED", "attempt": 1, "modal_spawn_started_at": spawned}, 1.2)
    log("not-a-job-id", None, {"state": "RUNNING"}, None)
    lines = [record.getMessage() for record in caplog.records]
    assert len(lines) == 3
    assert lines[0].startswith(f"Job {JOB}: QUEUED -> RUNNING") and '"processed": 3' in lines[0]
    assert '"reason": "ARTIFACT_FETCH"' in lines[1] and '"fetch_s": 0.84' in lines[1]
    assert lines[2].startswith(f"Job {JOB}: UNKNOWN -> COMPLETED") and '"since_spawn_s": 12' in lines[2]
    assert not any("cdn.example.com" in line for line in lines)


def test_an_unsafe_reason_is_not_logged(caplog):
    caplog.set_level(logging.INFO, logger="product_classifier.timeline")
    C05ProductionEngineAdapter._log_transition(JOB, "RUNNING", {"state": "UNKNOWN",
                                                                 "unknown_reason": "https://x/secret?token=1"}, None)
    assert "reason" not in caplog.records[0].getMessage()


def test_poll_reports_the_unknown_cause_by_type_only():
    transport = ModalTransport("app", "main", sdk=SimpleNamespace(), client=object(), binding={})

    def boom(*args, **kwargs):
        raise TimeoutError("private provider body https://example.invalid")

    transport.resources = boom
    answer = transport.poll_attempt({"job_id": JOB, "attempt": 1, "modal_background": 1})
    assert answer == {"state": "UNKNOWN", "unknown_reason": "TimeoutError"}
