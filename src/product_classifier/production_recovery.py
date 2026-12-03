"""Bounded media recovery over the existing guarded V2 input path."""

import http.client
import socket
from threading import local

from .config import V1Config
from .media import MediaLoader
from .production_media import ApprovedMedia, MediaAccessError, MediaResponseError
from .remote_artifacts import sha256


def _retryable(exc):
    if isinstance(exc, MediaResponseError):
        return exc.reason == "server_unavailable"
    if isinstance(exc, socket.gaierror):
        return exc.errno == socket.EAI_AGAIN
    return isinstance(exc, (TimeoutError, ConnectionResetError, ConnectionAbortedError,
                            http.client.IncompleteRead, http.client.RemoteDisconnected))


class RecoveryMedia:
    """Record only row eligibility, without raw errors, URLs or response bodies."""

    def __init__(self, hosts, *, retry_sources=None):
        config = V1Config()
        transport = ApprovedMedia(hosts, config.max_download_bytes)
        self.transport = transport
        self.media = MediaLoader(config)
        self.media.fetch_bytes = self._fetch
        self._local = local()
        self.eligible = {}
        self.retry_sources = retry_sources

    def _fetch(self, url):
        ref = sha256(url.encode("utf-8"))
        if self.retry_sources is not None and ref not in self._local.approved:
            raise MediaAccessError("Media reference was not selected for Recovery")
        try:
            return self.transport.fetch(url)
        except Exception as exc:
            if _retryable(exc):
                self._local.transient.add(ref)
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
