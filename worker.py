import http.client
import json
import logging
import os
import socket
import time
import urllib.request

from claims import claim, complete
from signing import sign
from urlcheck import origin_of, public_addresses

log = logging.getLogger("worker")

FAIL_SQL = """
UPDATE deliveries
SET status = %s, next_attempt_at = now() + make_interval(secs => %s),
    lease_token = NULL, lease_expires_at = NULL
WHERE id = %s AND lease_token = %s AND status = 'processing'
"""


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def connect_checked(address, timeout, source_address=None):
    """Check the address at send time, then connect to that exact IP."""
    host, port = address
    if os.environ.get("ALLOW_PRIVATE_DESTINATIONS") == "1":
        return socket.create_connection(address, timeout, source_address)
    try:
        addresses = public_addresses(host, port)
    except OSError as error:
        log.warning("not sending: %s", error)
        raise
    for ip in addresses[:-1]:
        try:
            return socket.create_connection((ip, port), timeout, source_address)
        except OSError:
            pass
    return socket.create_connection((addresses[-1], port), timeout, source_address)


class CheckedHTTPConnection(http.client.HTTPConnection):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._create_connection = connect_checked


class CheckedHTTPSConnection(http.client.HTTPSConnection):
    # TLS still verifies the certificate against the host name, not the IP.
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._create_connection = connect_checked


class CheckedHTTPHandler(urllib.request.HTTPHandler):
    def http_open(self, request):
        return self.do_open(CheckedHTTPConnection, request)


class CheckedHTTPSHandler(urllib.request.HTTPSHandler):
    def https_open(self, request):
        return self.do_open(CheckedHTTPSConnection, request)


# No proxy: through a proxy, the address check would not see the real destination.
opener = urllib.request.build_opener(
    urllib.request.ProxyHandler({}), NoRedirect, CheckedHTTPHandler, CheckedHTTPSHandler
)


def send(url, key, payload, secret=None):
    body = json.dumps(payload).encode()
    headers = {"Content-Type": "application/json", "Idempotency-Key": key}
    secret = secret or os.environ.get("WEBHOOK_SECRET")
    if secret:
        timestamp = str(int(time.time()))
        headers["Webhook-Timestamp"] = timestamp
        headers["Webhook-Signature"] = sign(secret, timestamp, body)
    request = urllib.request.Request(
        url,
        data=body,
        headers=headers,
        method="POST",
    )
    try:
        with opener.open(request, timeout=10):
            return True
    except (OSError, ValueError, http.client.HTTPException):
        return False


def run_once(conn, max_attempts=5, base_delay=2, lease_seconds=30):
    """conn must be in autocommit mode, so the claim is saved before sending."""
    bury(conn, max_attempts)
    job = claim(conn, lease_seconds)
    if job is None:
        return False
    job_id, token = job
    url, key, payload, attempts = conn.execute(
        "SELECT endpoint_url, idempotency_key, payload, attempts "
        "FROM deliveries WHERE id = %s",
        (job_id,),
    ).fetchone()
    own = conn.execute(
        "SELECT secret FROM destinations WHERE origin = %s", (origin_of(url),)
    ).fetchone()
    if send(url, key, payload, own[0] if own else None):
        complete(conn, job_id, token)
    else:
        status = "dead" if attempts >= max_attempts else "pending"
        delay = base_delay * 2 ** (attempts - 1)
        conn.execute(FAIL_SQL, (status, delay, job_id, token))
    return True


BURY_SQL = """
UPDATE deliveries
SET status = 'dead', lease_token = NULL, lease_expires_at = NULL
WHERE status = 'processing' AND lease_expires_at <= now() AND attempts >= %s
"""


def bury(conn, max_attempts):
    conn.execute(BURY_SQL, (max_attempts,))
