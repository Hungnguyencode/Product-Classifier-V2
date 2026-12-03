"""Bounded media recovery over the existing guarded V2 input path.

Methods inherited from the V1 notebook media loader: repeated attempts with growing back-off for transient
transport failures, design URLs first then the thumbnail, PDF/truncated-image tolerance (MediaLoader), Dropbox
dl=1 and http sources. All of them stay inside the approved hosts and the HTTPS/public-address guard.
"""

import http.client
import json
import math
import random
import re
import socket
import ssl
import tempfile
import threading
import time
from threading import local

from .config import V1Config
from pathlib import Path
from .media import MediaLoader
from urllib.parse import urlsplit, urlunsplit

from .production_media import ApprovedMedia, MediaAccessError, MediaResponseError
from .remote_artifacts import sha256

RECOVERY_DELAYS = (2, 8, 20)  # Seconds before attempts 2..4 (each attempt already follows V1 HTTPS rules).
RECOVERY_SECONDS = 1800       # Time budget for one Recovery pass in one container.
_TRANSIENT_REASONS = frozenset({"server_unavailable", "rate_limited", "empty"})
LARGE_BYTE_LIMIT = 140 * 1024 * 1024
STREAM_CHUNK = 256 * 1024
STREAM_SECONDS = 90
SOURCE_PIXELS = 240_000_000
# V1 Final Recovery MAX_NONJPEG_PIXELS. Print-size PNGs above 30 MiB are usually 27-45 million pixels, so the
# earlier 24 million cap rejected exactly the files V1 recovered. Peak memory stays bounded because the image is
# reduced to the V2 side once, before any RGB/alpha copy, and only one large file is decoded at a time.
DECODE_PIXELS = 120_000_000
LARGE_PDF_PAGES = 4
_LARGE_MEDIA_SLOT = threading.Lock()


class DecodeLimit(ValueError):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


def _error_code(exc, *, decode=False):
    if isinstance(exc, DecodeLimit):
        return exc.code
    if decode:
        return "DECODE_ERROR"
    if isinstance(exc, MediaResponseError):
        return {"too_large": "BYTE_LIMIT", "access_denied": "HTTP_ACCESS_DENIED",
                "not_found": "HTTP_UNAVAILABLE", "rate_limited": "HTTP_RATE_LIMIT",
                "invalid_redirect": "HTTP_REDIRECT", "server_unavailable": "HTTP_SERVER_ERROR",
                "empty": "EMPTY_MEDIA"}.get(exc.reason, "HTTP_ERROR")
    if isinstance(exc, MediaAccessError):
        return "MEDIA_SCOPE_BLOCKED"
    if isinstance(exc, TimeoutError):
        return "FETCH_TIMEOUT"
    if isinstance(exc, socket.gaierror):
        return "DNS_ERROR"
    if isinstance(exc, ssl.SSLError):
        return "TLS_ERROR"
    return "FETCH_ERROR"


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
                 seconds=RECOVERY_SECONDS, clock=time.monotonic, large_sources=None, source_indices=None):
        config = V1Config()
        transport = ApprovedMedia(hosts, config.max_download_bytes)
        self.transport = transport
        self.media = MediaLoader(config)
        self.media.fetch_bytes = self._fetch
        self._decode = self.media.bytes_to_images
        self.media.bytes_to_images = self._decode_bytes
        self._local = local()
        self.eligible = {}
        self.oversized = {}
        self.retry_sources = retry_sources
        self.large_sources = large_sources
        self.source_indices = source_indices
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
                if isinstance(exc, MediaResponseError) and exc.reason == "too_large":
                    self._local.large.add(ref)
                    self._local.transient.add(ref)
                self._local.codes.add(_error_code(exc))
                raise
        if ref not in self._local.approved:
            raise MediaAccessError("Media reference was not selected for Recovery")
        url = rewrite_url(url, self.transport.hosts) or url
        try:
            if ref in getattr(self._local, "approved_large", ()):
                self._local.used_large = True
                return self._recover(url, fetch=self._stream_decode), ""
            return self._recover(url)
        except Exception as exc:
            if hasattr(self._local, "codes"):
                self._local.codes.add(_error_code(exc))
            raise

    def _recover(self, url, *, fetch=None):
        with self._lock:
            if self._deadline is None:
                self._deadline = self._clock() + self._seconds
        for delay in (0, *RECOVERY_DELAYS):
            if self._clock() >= self._deadline:
                raise MediaAccessError("Recovery time budget is exhausted")
            if delay:
                self._sleep(delay + self._jitter() * 0.5)
                if self._clock() >= self._deadline:
                    raise TimeoutError("Recovery time budget is exhausted")
            try:
                return (fetch or self.transport.fetch)(url)
            except Exception as exc:
                if not _retryable(exc) or delay == RECOVERY_DELAYS[-1]:
                    raise

    def _decode_bytes(self, data, ctype):
        if isinstance(data, tuple):  # The streamed path already decoded the local file.
            return data
        try:
            return self._decode(data, ctype)
        except Exception as exc:
            self._local.codes.add(_error_code(exc, decode=True))
            raise

    def _stream_decode(self, url):
        # Bound disk and full-size decode to one file at a time per worker.
        with _LARGE_MEDIA_SLOT:
            deadline = min(self._deadline, self._clock() + STREAM_SECONDS)
            if self._clock() >= deadline:
                raise TimeoutError("Recovery stream time budget exhausted")
            with tempfile.TemporaryDirectory(prefix="c05-large-media-") as folder:
                path = Path(folder) / "media.bin"
                with self.transport.open_response(url) as response, path.open("xb") as target:
                    expected = response.getheader("Content-Length", "")
                    if expected.isascii() and expected.isdecimal():
                        if len(expected) > 12 or int(expected) > LARGE_BYTE_LIMIT:
                            raise MediaResponseError("too_large", "Recovery byte limit exceeded")
                        expected = int(expected)
                    else:
                        expected = None
                    mime = (response.getheader("Content-Type", "") or "").split(";", 1)[0].strip().lower()
                    if mime in ("text/html", "application/json"):
                        raise DecodeLimit("DECODE_NOT_MEDIA")
                    size = 0
                    while True:
                        if self._clock() >= deadline:
                            raise TimeoutError("Recovery stream time budget exhausted")
                        chunk = response.read1(min(STREAM_CHUNK, LARGE_BYTE_LIMIT - size + 1))
                        if self._clock() >= deadline:
                            raise TimeoutError("Recovery stream time budget exhausted")
                        if not chunk:
                            break
                        size += len(chunk)
                        if size > LARGE_BYTE_LIMIT:
                            raise MediaResponseError("too_large", "Recovery byte limit exceeded")
                        target.write(chunk)
                    if not size:
                        raise MediaResponseError("empty", "Media response is empty")
                    if expected is not None and expected != size:
                        raise http.client.IncompleteRead(b"")
                try:
                    return self._decode_file(path, mime)
                except DecodeLimit:
                    raise
                except Exception:
                    raise DecodeLimit("DECODE_ERROR") from None

    def _decode_file(self, path, mime):
        from PIL import Image

        with path.open("rb") as stream:
            pdf = stream.read(5) == b"%PDF-" or mime == "application/pdf"
        if pdf:
            return self._decode_pdf(path)
        try:
            with Image.open(path) as image:
                if image.width * image.height > SOURCE_PIXELS:
                    raise DecodeLimit("IMAGE_SOURCE_PIXEL_LIMIT")
                side = self.media.config.max_image_side
                if image.format == "JPEG":
                    image.draft("RGB", (side, side))
                if image.width * image.height > DECODE_PIXELS:
                    raise DecodeLimit("IMAGE_DECODE_PIXEL_LIMIT")
                if max(image.size) > side:
                    if image.mode in ("1", "P"):  # Palette resize is nearest-only; keep V1 RGB(A) resampling.
                        image = image.convert("RGBA" if "transparency" in image.info else "RGB")
                    image.thumbnail((side, side), Image.Resampling.LANCZOS)
                return [(self.media.image_to_rgb(image), 1)], False, 1
        except Image.DecompressionBombError:
            raise DecodeLimit("IMAGE_SOURCE_PIXEL_LIMIT") from None

    def _decode_pdf(self, path):
        import fitz
        from PIL import Image

        with fitz.open(path) as doc:
            if doc.needs_pass:
                raise DecodeLimit("DECODE_PDF_PROTECTED")
            total = len(doc)
            if not total:
                raise DecodeLimit("DECODE_PDF_EMPTY")
            pages = []
            for index in range(min(total, LARGE_PDF_PAGES)):
                page = doc[index]
                source_pixels = sum(item["width"] * item["height"] for item in page.get_image_info())
                if source_pixels > DECODE_PIXELS:
                    raise DecodeLimit("PDF_SOURCE_PIXEL_LIMIT")
                width, height = page.rect.width, page.rect.height
                if not all(math.isfinite(x) and x > 0 for x in (width, height)):
                    raise DecodeLimit("DECODE_PDF_GEOMETRY")
                scale = min(2, self.media.config.max_image_side / max(width, height))
                rect = (page.rect * fitz.Matrix(scale, scale)).irect
                if not 0 < rect.width * rect.height <= DECODE_PIXELS:
                    raise DecodeLimit("PDF_RENDER_PIXEL_LIMIT")
                pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), colorspace=fitz.csRGB, alpha=False)
                pages.append((Image.frombytes("RGB", (pix.width, pix.height), pix.samples), index + 1))
            return pages, total > LARGE_PDF_PAGES, total

    def load_row(self, index, row):
        self._local.transient = set()
        self._local.large = set()
        self._local.codes = set()
        self._local.used_large = False
        if self.retry_sources is not None:
            self._local.approved = self.retry_sources[index]
            self._local.approved_large = self.large_sources[index] if self.large_sources is not None else ()
        loaded = self.media.load_row(index, row)
        if self._local.transient and not loaded["artworks"]:
            self.eligible[index] = sorted(self._local.transient)
            if self._local.large:
                self.oversized[index] = sorted(self._local.large)
        if self._local.codes or self._local.used_large:
            print("RECOVERY_MEDIA " + json.dumps({"row_index": (
                  index if self.source_indices is None else self.source_indices[index]),
                  "phase": "initial" if self.retry_sources is None else "recovery",
                  "decoded": bool(loaded["artworks"]), "streamed": self._local.used_large,
                  "codes": sorted(self._local.codes)}), flush=True)
        return loaded


def needs_media_recovery(row):
    return (row["status"] == "failed" and row["classification"] is None
            and {"MEDIA_ERROR", "NO_DECODABLE_MEDIA"} <= set(row["errors"]))
