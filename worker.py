import http.client
import json
import os
import time
import urllib.request

from claims import claim, complete
from signing import sign

FAIL_SQL = """
UPDATE deliveries
SET status = %s, next_attempt_at = now() + make_interval(secs => %s),
    lease_token = NULL, lease_expires_at = NULL
WHERE id = %s AND lease_token = %s AND status = 'processing'
"""


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


opener = urllib.request.build_opener(NoRedirect)


def send(url, key, payload):
    body = json.dumps(payload).encode()
    headers = {"Content-Type": "application/json", "Idempotency-Key": key}
    secret = os.environ.get("WEBHOOK_SECRET")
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
    if send(url, key, payload):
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
