import ipaddress
import socket
from urllib.parse import urlsplit


def public_addresses(host, port):
    """Resolve once and return the addresses, only if all of them are public."""
    found = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    addresses = [item[4][0] for item in found]
    for address in addresses:
        ip = ipaddress.ip_address(address)
        if not ip.is_global or ip.is_multicast:
            raise OSError(f"{host} resolves to a non-public address")
    return addresses


def origin_of(url):
    """scheme://host:port, so every path on one server shares one secret."""
    parts = urlsplit(url)
    port = parts.port or (443 if parts.scheme == "https" else 80)
    return f"{parts.scheme}://{parts.hostname.rstrip('.')}:{port}"


def is_public_url(url):
    """True only for http(s) URLs whose host resolves to public addresses."""
    try:
        parts = urlsplit(url)
        if parts.scheme not in ("http", "https") or not parts.hostname:
            return False
        if parts.username or parts.password:
            return False
        public_addresses(parts.hostname, parts.port or 443)
    except (OSError, ValueError):
        return False
    return True
