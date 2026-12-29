CLAIM_SQL = """
UPDATE deliveries
SET status = 'processing',
    attempts = attempts + 1,
    lease_token = gen_random_uuid(),
    lease_expires_at = now() + make_interval(secs => %(lease_seconds)s)
WHERE id = (
    SELECT id FROM deliveries
    WHERE (status = 'pending' AND next_attempt_at <= now())
       OR (status = 'processing' AND lease_expires_at <= now())
    ORDER BY next_attempt_at, id
    FOR UPDATE SKIP LOCKED
    LIMIT 1
)
RETURNING id, lease_token
"""


def claim(conn, lease_seconds=30):
    return conn.execute(CLAIM_SQL, {"lease_seconds": lease_seconds}).fetchone()


COMPLETE_SQL = """
UPDATE deliveries
SET status = 'delivered', lease_token = NULL, lease_expires_at = NULL
WHERE id = %s AND lease_token = %s AND status = 'processing'
"""


def complete(conn, job_id, lease_token):
    return conn.execute(COMPLETE_SQL, (job_id, lease_token)).rowcount == 1
