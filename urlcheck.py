import ipaddress
import socket
from urllib.parse import urlsplit


def is_public_url(url):
    """True only for http(s) URLs whose host resolves to public addresses."""
    try:
        parts = urlsplit(url)
        if parts.scheme not in ("http", "https") or not parts.hostname:
            return False
        if parts.username or parts.password:
            return False
        found = socket.getaddrinfo(parts.hostname, parts.port or 443)
        addresses = [ipaddress.ip_address(item[4][0]) for item in found]
    except (OSError, ValueError):
        return False
    return all(a.is_global and not a.is_multicast for a in addresses)
