# reliable-webhooks

Webhook delivery worker on PostgreSQL that recovers when a worker process dies.

## How it works
- Workers claim jobs with FOR UPDATE SKIP LOCKED.
- Each claim has a lease and a new token. Expired leases are reclaimed,
  and a stale worker cannot overwrite the result.
- Failed sends retry with exponential backoff, then become "dead".

## Delivery guarantee
At-least-once. A receiver can get the same event twice and should use the
Idempotency-Key header to ignore duplicates. test_crash.py shows this.

## Run the tests
Needs PostgreSQL. Set TEST_DATABASE_URL to an empty test database
(the tests drop the deliveries table), then:

    pip install -r requirements.txt
    python -m pytest -v

## Limits
- No HTTP API yet: jobs are inserted with SQL.
- run_worker.py handles one job and exits.
- Destination URLs are not restricted (SSRF risk). Do not accept untrusted URLs.
- Requests are not signed.
- Not load tested, not used in production.
