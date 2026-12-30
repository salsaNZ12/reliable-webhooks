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
(the tests drop the deliveries table). The reconnect test also needs a user
that can run ALTER DATABASE, and access to the postgres database. Then:

    pip install -r requirements.txt
    python -m pytest -v

## Load test
loadtest.py fills a throwaway database (webhooks_load) with jobs and measures
deliveries per second. On one Windows laptop with PostgreSQL 17 in Docker,
10,000 queued jobs, a local receiver with no delay, two runs each:

| Workers | Before the claim index | After |
|---|---|---|
| 4 | 206-227 per second | 271-298 per second |
| 8 | 297-397 per second | 404-495 per second |

The claim query was reading and sorting the whole queue for every job. An index
on (next_attempt_at, id) lets it read from the front instead. Numbers vary a lot
between runs. For a database created earlier, run add_claim_index.sql once.

## Limits
- One shared API key: no per-client keys, ownership, or rate limiting.
- A network that goes silent without closing the connection is not handled or tested.
- The worker ignores HTTP proxy settings, so it needs direct network access.
- Destination secrets are stored as plain text in the database.
- Destinations without their own secret use the shared WEBHOOK_SECRET.
- Rotating a secret takes effect at once, with no overlap period.
- Load tested on one laptop only, not used in production.

## API
Send the key in an X-API-Key header on every request, otherwise the API
returns 401. The /docs and /openapi.json pages stay public.

- POST /deliveries with an Idempotency-Key header and a JSON body with
  endpoint_url and payload. Returns 201, or 200 for a repeated request,
  409 if the key was used with a different body, and 422 for a URL that
  does not resolve to a public address.
- GET /deliveries/{id} returns the status and number of attempts.

Run it with API_KEY set, and DATABASE_URL set to a database that has
schema.sql applied:

    uvicorn api:app

## Secrets per destination
POST /destinations with endpoint_url returns a secret for that scheme, host
and port. It returns 409 if one exists, unless the body has rotate set to true.
For a database created earlier, run add_destinations.sql once.

## Worker and signatures
The worker checks the destination address again when it connects, and connects
to the address it checked. For local testing only, set
ALLOW_PRIVATE_DESTINATIONS=1 to turn this check off.

If the database connection drops, the worker logs it and reconnects, waiting
1, 2, 4... up to 30 seconds. A job in progress is picked up again when its
lease expires, so it can be sent twice.

Set DATABASE_URL and WEBHOOK_SECRET, then run:

    python run_worker.py

Each request has Webhook-Timestamp and Webhook-Signature headers. The
signature is HMAC-SHA256 of "timestamp.body". Receivers can check it with
verify() in signing.py, which also rejects timestamps older than 5 minutes.
