"""HTTPS media transport for the authorized remote worker."""

import http.client
import ipaddress
import re
import socket
from urllib.parse import urljoin, urlsplit, urlunsplit


_REDIRECT_LABEL = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")
# Strictly bounded HTTPS redirect destinations permitted ONLY as a redirect hop
# from the matching approved source, with same-host continuation only.
# Every hop still enforces https://, port 443, no userinfo/fragment, and global public IP via _PublicHTTPS.
_VERIFIED_REDIRECT_TARGETS = {
    "www.dropbox.com": (".dl.dropboxusercontent.com",),
    "drive.google.com": ("drive.usercontent.google.com",),
    "api.gearlaunch.com": ("render.gearint.com",),
}


def _verified_redirect_allowed(origin_host, target_host):
    rules = _VERIFIED_REDIRECT_TARGETS.get(origin_host)
    if not rules or not isinstance(target_host, str):
        return False
    for rule in rules:
        if rule.startswith("."):
            if target_host.endswith(rule):
                label = target_host[:-len(rule)]
                if _REDIRECT_LABEL.fullmatch(label):
                    return True
        elif target_host == rule:
            return True
    return False


def _normalize_verified_url(url, parts):
    if parts.hostname == "www.dropbox.com" and "dl=0" in parts.query:
        query = re.sub(r"(^|&)dl=0(?=&|$)", r"\1dl=1", parts.query)
        return urlunsplit((parts.scheme, parts.netloc, parts.path, query, parts.fragment))
    return url


def rewrite_url(url, hosts):
    """Same-host, same-approval rewrites of a source URL that the strict HTTPS transport cannot use as written.

    * http:// -> https:// for a host that is already approved (V1 accepted http; the host scope is unchanged).
    * Dropbox shared links without a dl flag -> dl=1, so the file is returned instead of the preview page.
    Returns None when no rewrite applies. The result is still validated by approved_target() on every fetch.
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


class MediaAccessError(ValueError):
    """A URL or resolved address failed the approved transport boundary."""


class MediaResponseError(OSError):
    def __init__(self, reason, message):
        super().__init__(message)
        self.reason = reason


def approved_target(url, hosts):
    if not isinstance(url, str) or "\\" in url or any(ord(char) <= 32 or ord(char) == 127 for char in url):
        raise MediaAccessError("Invalid media URL")
    try:
        parts = urlsplit(url)
        host, port = parts.hostname, parts.port
    except ValueError:
        raise MediaAccessError("Invalid media URL") from None
    if (parts.scheme != "https" or host not in hosts or port not in (None, 443)
            or parts.username is not None or parts.password is not None or parts.fragment):
        raise MediaAccessError("Media URL is outside the approved HTTPS hosts")
    return parts


def public_address(host):
    addresses = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    if not addresses:
        raise OSError("Media host has no address")
    for _, _, _, _, address in addresses:
        ip = ipaddress.ip_address(address[0])
        if ip.version == 6 and ip.ipv4_mapped is not None:
            ip = ip.ipv4_mapped
        if not ip.is_global or ip.is_multicast or ip.is_reserved:
            raise MediaAccessError("Media host has a non-public address")
    return addresses[0][4][0]


class _PublicHTTPS(http.client.HTTPSConnection):
    def connect(self):
        # Connect to the validated address, with TLS identity and Host bound to the approved name.
        address = public_address(self.host)
        raw = socket.create_connection((address, 443), timeout=10)
        try:
            raw.settimeout(self.timeout)
            self.sock = self._context.wrap_socket(raw, server_hostname=self.host)
        except BaseException:
            raw.close()
            raise


class ApprovedMedia:
    def __init__(self, hosts, byte_limit):
        self.hosts = frozenset(hosts)
        self.byte_limit = byte_limit

    def fetch(self, url):
        previous_host = None
        for hop in range(4):
            if hop == 0:
                parts = approved_target(url, self.hosts)
                url = _normalize_verified_url(url, parts)
                parts = approved_target(url, self.hosts)
            else:
                try:
                    parts = approved_target(url, self.hosts)
                except MediaAccessError:
                    try:
                        candidate = urlsplit(url)
                    except ValueError:
                        raise MediaAccessError("Invalid media URL") from None
                    if not (candidate.hostname and (candidate.hostname == previous_host
                            or previous_host in self.hosts and _verified_redirect_allowed(previous_host, candidate.hostname))):
                        raise
                    parts = approved_target(url, (candidate.hostname,))
            previous_host = parts.hostname
            connection = _PublicHTTPS(parts.hostname, timeout=35)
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
                              410: "not_found", 429: "rate_limited"}.get(response.status, "server_unavailable" if response.status >= 500 or response.status in (408, 425) else "http_error")
                    raise MediaResponseError(reason, "Media server returned a non-success status")
                data = response.read(self.byte_limit + 1)
                if not data:
                    raise MediaResponseError("empty", "Media response is empty")
                if len(data) > self.byte_limit:
                    raise MediaResponseError("too_large", "Media byte limit exceeded")
                return data, response.getheader("Content-Type", "")
            finally:
                connection.close()
        raise MediaResponseError("invalid_redirect", "Media redirect limit exceeded")
