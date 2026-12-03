"""Bounded media recovery over the existing guarded V2 input path.

Methods inherited from the V1 notebook media loader: repeated attempts with growing back-off for transient
transport failures, design URLs first then the thumbnail, PDF/truncated-image tolerance (MediaLoader), Dropbox
dl=1 and http sources. All of them stay inside the approved hosts and the HTTPS/public-address guard.
"""

import http.client
import random
import re
import socket
import ssl
import threading
import time
from threading import local

from .config import V1Config
from .media import MediaLoader
from urllib.parse import urlsplit, urlunsplit

from .production_media import ApprovedMedia, MediaAccessError, MediaResponseError
from .remote_artifacts import sha256

RECOVERY_DELAYS = (2, 8, 20)  # Seconds before attempts 2..4 (each attempt already follows V1 HTTPS rules).
RECOVERY_SECONDS = 1800       # Time budget for one Recovery pass in one container.
_TRANSIENT_REASONS = frozenset({"server_unavailable", "rate_limited", "empty"})


def _retryable(exc):
    if isinstance(exc, MediaAccessError):
        return False
    if isinstance(exc, MediaResponseError):
        return exc.reason in _TRANSIENT_REASONS
    if isinstance(exc, socket.gaierror):
        return exc.errno == socket.EAI_AGAIN
    return isinstance(exc, (TimeoutError, ConnectionError, http.client.HTTPException, ssl.SSLError))


def rewrite_url(url, hosts):
    """Same-host, same-approval rewrites of a source URL that the strict HTTPS transport cannot use as written.

    * http:// -> https:// for a host that is already approved (V1 accepted http; the host scope is unchanged).
    * Dropbox shared links without a dl flag -> dl=1, so the file is returned instead of the preview page.
    Returns None when no rewrite applies. The result is still validated by approved_target() on every fetch.
    Lives here (not in production_media) because production_media is part of the pinned job bundle fingerprint.
    """
    try:
        parts = urlsplit(url)
        host = parts.hostname
        if (not host or host not in hosts or parts.port not in (None, 80, 443) or parts.username is not None
                or parts.password is not None or parts.fragment or "\\" in url
                or any(ord(char) <= 32 or ord(char) == 127 for char in url)):
            return None
        rewritten = parts
        if parts.scheme == "http":
            rewritten = parts._replace(scheme="https", netloc=host)
        elif parts.scheme != "https":
            return None
        if host == "www.dropbox.com" and not re.search(r"(^|&)(dl|raw)=", rewritten.query):
            rewritten = rewritten._replace(query=(rewritten.query + "&" if rewritten.query else "") + "dl=1")
        result = urlunsplit(rewritten)
        return result if result != url else None
    except ValueError:
        return None


class RecoveryMedia:
    """Record only row eligibility, without raw errors, URLs or response bodies."""

    def __init__(self, hosts, *, retry_sources=None, sleep=time.sleep, jitter=random.random,
                 seconds=RECOVERY_SECONDS, clock=time.monotonic):
        config = V1Config()
        transport = ApprovedMedia(hosts, config.max_download_bytes)
        self.transport = transport
        self.media = MediaLoader(config)
        self.media.fetch_bytes = self._fetch
        self._local = local()
        self.eligible = {}
        self.retry_sources = retry_sources
        self._sleep, self._jitter, self._clock = sleep, jitter, clock
        self._deadline = None
        self._lock = threading.Lock()
        self._seconds = seconds

    def _fetch(self, url):
        ref = sha256(url.encode("utf-8"))
        if self.retry_sources is None:
            if rewrite_url(url, self.transport.hosts):
                self._local.transient.add(ref)  # Eligible only if the row ends without any decodable media.
            try:
                return self.transport.fetch(url)
            except Exception as exc:
                if _retryable(exc):
                    self._local.transient.add(ref)
                raise
        if ref not in self._local.approved:
            raise MediaAccessError("Media reference was not selected for Recovery")
        return self._recover(rewrite_url(url, self.transport.hosts) or url)

    def _recover(self, url):
        with self._lock:
            if self._deadline is None:
                self._deadline = self._clock() + self._seconds
        for delay in (0, *RECOVERY_DELAYS):
            if self._clock() >= self._deadline:
                raise MediaAccessError("Recovery time budget is exhausted")
            if delay:
                self._sleep(delay + self._jitter() * 0.5)
            try:
                return self.transport.fetch(url)
            except Exception as exc:
                if not _retryable(exc) or delay == RECOVERY_DELAYS[-1]:
                    raise

    def load_row(self, index, row):
        self._local.transient = set()
        if self.retry_sources is not None:
            self._local.approved = self.retry_sources[index]
        loaded = self.media.load_row(index, row)
        if self._local.transient and not loaded["artworks"]:
            self.eligible[index] = sorted(self._local.transient)
        return loaded


def needs_media_recovery(row):
    return (row["status"] == "failed" and row["classification"] is None
            and {"MEDIA_ERROR", "NO_DECODABLE_MEDIA"} <= set(row["errors"]))
