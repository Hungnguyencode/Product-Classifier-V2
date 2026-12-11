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
from contextlib import contextmanager, nullcontext
from threading import local

from .config import V1Config
from pathlib import Path
from .media import MediaLoader, image_formats
from urllib.parse import urljoin, urlsplit, urlunsplit

from .production_media import (ApprovedMedia, MediaAccessError, MediaResponseError, _normalize_verified_url,
                               _PublicHTTPS, _retry_after)
from .remote_artifacts import sha256

# RC.29 media policy (PO 2026-12-11). A scope whose media_hosts is exactly this one name lets the worker fetch from
# every public HTTPS host (port 443) instead of an exact host list. Every request, redirects included (at most 4
# requests), is still checked again: https only, port 443, no userinfo or fragment, and every address the name
# resolves to must be global (no localhost, private, loopback, link-local or metadata address); the connection goes
# to the checked address, so a second DNS answer cannot redirect it (no DNS rebinding). The name is part of the
# scope, so the scope hash says which policy a worker ran under. A list scope behaves exactly as in v22.
# Kept here, not in production_media: production_media is part of the job bundle, which stays as in v22.
PUBLIC_HTTPS = "policy.public-https.internal"
# Per-row reasons added to a FAILED row when its media was refused by the transport guard (no URL is recorded).
MEDIA_ADDRESS_BLOCKED = "MEDIA_ADDRESS_BLOCKED"  # The host resolves to a non-public address.
MEDIA_URL_BLOCKED = "MEDIA_URL_BLOCKED"  # Not https on port 443, userinfo, fragment, malformed, or a bad redirect.
MEDIA_HOST_NOT_APPROVED = "MEDIA_HOST_NOT_APPROVED"  # List scope only: the host is not on the list.
BLOCK_CODES = (MEDIA_ADDRESS_BLOCKED, MEDIA_URL_BLOCKED, MEDIA_HOST_NOT_APPROVED)


def is_public_https(hosts):
    hosts = frozenset(hosts)
    if PUBLIC_HTTPS in hosts and len(hosts) != 1:
        raise ValueError("The public HTTPS media policy cannot be combined with a host list")
    return PUBLIC_HTTPS in hosts


def public_target(url):
    """The checks of ``approved_target`` without the host list: any host, https, port 443."""
    if not isinstance(url, str) or "\\" in url or any(ord(char) <= 32 or ord(char) == 127 for char in url):
        raise MediaAccessError("Invalid media URL")
    try:
        parts = urlsplit(url)
        host, port = parts.hostname, parts.port
    except ValueError:
        raise MediaAccessError("Invalid media URL") from None
    if (parts.scheme != "https" or not host or host == PUBLIC_HTTPS or port not in (None, 443)
            or parts.username is not None or parts.password is not None or parts.fragment):
        raise MediaAccessError("Media URL is not a public HTTPS URL")
    return parts


class PublicMedia(ApprovedMedia):
    """``ApprovedMedia`` for the public HTTPS policy: the same request, limits and address guard on every hop."""

    def __init__(self, byte_limit):
        super().__init__((PUBLIC_HTTPS,), byte_limit)

    @contextmanager
    def open_response(self, url):
        for hop in range(4):
            parts = public_target(url)
            if hop == 0:
                url = _normalize_verified_url(url, parts)
                parts = public_target(url)
            connection = _PublicHTTPS(parts.hostname, timeout=35)  # Resolves, checks and pins a global address.
            try:
                target = parts.path or "/"
                if parts.query:
                    target += "?" + parts.query
                connection.request("GET", target, headers={"Accept": "image/*,application/pdf"})
                response = connection.getresponse()
                if response.status in (301, 302, 303, 307, 308):
                    redirect = response.getheader("Location")
                    if not redirect:
                        raise MediaResponseError("invalid_redirect", "Media redirect has no destination")
                    url = urljoin(url, redirect)
                    continue
                if response.status != 200:
                    reason = {401: "access_denied", 403: "access_denied", 404: "not_found",
                              410: "not_found", 429: "rate_limited"}.get(
                        response.status, "server_unavailable" if response.status in (500, 502, 503, 504) else "http_error")
                    raise MediaResponseError(reason, "Media server returned a non-success status",
                                             retry_after=_retry_after(response) if response.status in (429, 503) else None)
                yield response
                return
            finally:
                connection.close()
        raise MediaResponseError("invalid_redirect", "Media redirect limit exceeded")


def media_transport(hosts, byte_limit):
    return PublicMedia(byte_limit) if is_public_https(hosts) else ApprovedMedia(hosts, byte_limit)


def block_code(exc, url, hosts):
    """Why the transport guard refused a URL, or None for any other failure (network, HTTP, decode, budget)."""
    if type(exc) is not MediaAccessError:  # Budget/selection subclasses and every non-guard error.
        return None
    message = str(exc)
    if message == "Media host has a non-public address":
        return MEDIA_ADDRESS_BLOCKED
    if message not in ("Invalid media URL", "Media URL is outside the approved HTTPS hosts",
                       "Media URL is not a public HTTPS URL"):
        return None
    if PUBLIC_HTTPS not in hosts:
        try:
            parts = urlsplit(url)
            host = parts.hostname
        except ValueError:
            return MEDIA_URL_BLOCKED
        if host and host not in hosts and parts.scheme in ("http", "https"):
            return MEDIA_HOST_NOT_APPROVED
    return MEDIA_URL_BLOCKED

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


class RecoveryBudgetExhausted(MediaAccessError):
    """The Recovery pass time budget is spent (same handling as before; named so accounting can tell it apart)."""


class RecoveryBudgetTimeout(TimeoutError):
    """The Recovery pass time budget ran out during a back-off or a stream (handled exactly like a timeout)."""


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


def _tracked_code(exc):
    """``_error_code`` plus the two causes accounting must not confuse with network or scope failures."""
    from .fast_v2.recovery import RecoveryDeferred

    if isinstance(exc, RecoveryDeferred):
        return "RECOVERY_DEFERRED"
    if isinstance(exc, (RecoveryBudgetExhausted, RecoveryBudgetTimeout)):
        return "RECOVERY_BUDGET"
    return _error_code(exc)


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
        if (not host or (host not in hosts and PUBLIC_HTTPS not in hosts) or host == PUBLIC_HTTPS
                or parts.port not in (None, 80, 443) or parts.username is not None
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
        transport = media_transport(hosts, config.max_download_bytes)
        self.transport = transport
        self.blocked = {}  # Original row index -> guard codes, for rows that end without any decodable media.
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
        self.large_download_slot = None  # None: download + decode under one lock (V2). Callable(url) -> context.
        # Opt-in fast-engine hooks (None keeps the frozen V2 behaviour): per-row/per-source accounting and policy
        # (fast_v2/recovery.py) and job-scoped reuse of decoded oversized media (fast_v2/media.py).
        self.ledger = None
        self.large_reuse = None
        self.causes = {}  # Row -> {source ref: initial failure code}, for eligible rows only. No URLs.

    def _fetch(self, url):
        ref = sha256(url.encode("utf-8"))
        if self.retry_sources is None:
            rewritable = rewrite_url(url, self.transport.hosts)
            if rewritable:
                self._local.transient.add(ref)  # Eligible only if the row ends without any decodable media.
            try:
                return self.transport.fetch(url)
            except Exception as exc:
                code = None if rewritable else block_code(exc, url, self.transport.hosts)
                if code is not None:
                    self._local.blocked.add(code)
                if _retryable(exc):
                    self._local.transient.add(ref)
                if isinstance(exc, MediaResponseError) and exc.reason == "too_large":
                    self._local.large.add(ref)
                    self._local.transient.add(ref)
                self._local.codes.add(_error_code(exc))
                self._local.causes[ref] = _error_code(exc)
                raise
        if ref not in self._local.approved:
            raise MediaAccessError("Media reference was not selected for Recovery")
        url = rewrite_url(url, self.transport.hosts) or url
        try:
            if ref in getattr(self._local, "approved_large", ()):
                self._local.used_large = True
                return self._recover(url, fetch=self._stream_decode, ref=ref), ""
            return self._recover(url, ref=ref)
        except Exception as exc:
            code = block_code(exc, url, self.transport.hosts)
            if code is not None and hasattr(self._local, "blocked"):
                self._local.blocked.add(code)
            if hasattr(self._local, "codes"):
                self._local.codes.add(_error_code(exc) if self.ledger is None else _tracked_code(exc))
            raise

    def _recover(self, url, *, fetch=None, ref=None):
        with self._lock:
            if self._deadline is None:
                self._deadline = self._clock() + self._seconds
        ledger, index = self.ledger, getattr(self._local, "index", None)
        tracked = ledger is not None and ref is not None and index is not None
        delays = RECOVERY_DELAYS
        if tracked:
            ledger.check(index, ref, url)  # May raise RecoveryDeferred (adaptive policy only); never retried.
            delays = ledger.delays(index, ref)
        for attempt, delay in enumerate((0, *delays)):
            if self._clock() >= self._deadline:
                raise RecoveryBudgetExhausted("Recovery time budget is exhausted")
            if delay:
                self._sleep(delay + self._jitter() * 0.5)
                if self._clock() >= self._deadline:
                    raise RecoveryBudgetTimeout("Recovery time budget is exhausted")
            self._local.shared = False
            try:
                value = (fetch or self.transport.fetch)(url)
            except Exception as exc:
                if tracked:
                    ledger.attempt(index, ref, url, strategy="stream" if fetch else "fetch",
                                   code=_tracked_code(exc), shared=self._local.shared)
                if not _retryable(exc) or attempt == len(delays):
                    raise
            else:
                if tracked:
                    ledger.attempt(index, ref, url, strategy="stream" if fetch else "fetch", shared=self._local.shared)
                return value

    def _decode_bytes(self, data, ctype):
        if isinstance(data, tuple):  # The streamed path already decoded the local file.
            return data
        try:
            return self._decode(data, ctype)
        except Exception as exc:
            self._local.codes.add(_error_code(exc, decode=True))
            raise

    def _stream_decode(self, url):
        if self.large_reuse is not None:  # Fast engine, opt-in: identical approved URL inside this job only.
            value, self._local.shared = self.large_reuse(url, self._stream_decode_once)
            return value
        return self._stream_decode_once(url)

    def _stream_decode_once(self, url):
        # Bound disk and full-size decode to one file at a time per worker. ``large_download_slot`` (opt-in, set
        # only by the fast engine) bounds concurrent downloads instead; the full-size decode then still runs one
        # file at a time under the same process-wide lock, so peak decode memory is unchanged.
        if self.large_download_slot is None:
            with _LARGE_MEDIA_SLOT:
                return self._stream_then_decode(url, nullcontext(), nullcontext())
        return self._stream_then_decode(url, self.large_download_slot(url), _LARGE_MEDIA_SLOT)

    def _stream_then_decode(self, url, download_slot, decode_slot):
        with tempfile.TemporaryDirectory(prefix="c05-large-media-") as folder:
            path = Path(folder) / "media.bin"
            with download_slot:
                deadline = min(self._deadline, self._clock() + STREAM_SECONDS)
                expired = RecoveryBudgetTimeout if deadline == self._deadline else TimeoutError
                if self._clock() >= deadline:
                    raise expired("Recovery stream time budget exhausted")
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
                            raise expired("Recovery stream time budget exhausted")
                        chunk = response.read1(min(STREAM_CHUNK, LARGE_BYTE_LIMIT - size + 1))
                        if self._clock() >= deadline:
                            raise expired("Recovery stream time budget exhausted")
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
            with decode_slot:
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
            with Image.open(path, formats=image_formats()) as image:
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
        self._local.causes = {}
        self._local.blocked = set()
        self._local.used_large = False
        self._local.index = index if self.source_indices is None else self.source_indices[index]
        if self.retry_sources is not None:
            self._local.approved = self.retry_sources[index]
            self._local.approved_large = self.large_sources[index] if self.large_sources is not None else ()
        loaded = self.media.load_row(index, row)
        if self._local.blocked and not loaded["artworks"]:
            self.blocked[self._local.index] = sorted(self._local.blocked)
        if self._local.transient and not loaded["artworks"]:
            self.eligible[index] = sorted(self._local.transient)
            self.causes[index] = {ref: self._local.causes.get(ref, "UNKNOWN") for ref in self.eligible[index]}
            if self._local.large:
                self.oversized[index] = sorted(self._local.large)
        record = None
        if self.ledger is not None and self.retry_sources is not None:
            entry = self.ledger.finish(self._local.index, decoded=bool(loaded["artworks"]), codes=self._local.codes)
            record = {"cause": entry["cause"], "strategy": entry["strategy"], "outcome": entry["outcome"],
                      "reason": entry["reason"],
                      "attempts": sum(source["attempts"] for source in entry["sources"].values()),
                      "shared": sum(source["shared"] for source in entry["sources"].values())}
        if self._local.codes or self._local.used_large or record is not None:
            print("RECOVERY_MEDIA " + json.dumps({"row_index": self._local.index,
                  "phase": "initial" if self.retry_sources is None else "recovery",
                  "decoded": bool(loaded["artworks"]), "streamed": self._local.used_large,
                  "codes": sorted(self._local.codes), **(record or {})}), flush=True)
        return loaded


def annotate_blocked(row, codes):
    """A FAILED row without decodable media gains the guard codes that explain it; any other row is unchanged."""
    if (row.get("status") != "failed" or row.get("classification") is not None
            or "NO_DECODABLE_MEDIA" not in row.get("errors", ())):
        return row
    extra = [code for code in BLOCK_CODES if code in codes and code not in row["errors"]]
    return dict(row, errors=[*row["errors"], *extra]) if extra else row


def needs_media_recovery(row):
    return (row["status"] == "failed" and row["classification"] is None
            and {"MEDIA_ERROR", "NO_DECODABLE_MEDIA"} <= set(row["errors"]))
