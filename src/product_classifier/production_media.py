"""HTTPS media transport for the authorized remote worker."""

import http.client
import ipaddress
import socket
from urllib.parse import urljoin, urlsplit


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
        for _ in range(4):
            parts = approved_target(url, self.hosts)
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
                              410: "not_found", 429: "rate_limited"}.get(response.status, "http_error")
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
