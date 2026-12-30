# reliable-webhooks

A webhook delivery service on PostgreSQL that keeps working when a worker
process dies, the receiver fails, or the database connection drops.
Python, FastAPI, PostgreSQL. A portfolio project, not used in production.

```mermaid
flowchart LR
    client[Client] -->|API key, Idempotency-Key| api[FastAPI]
    api --> db[(PostgreSQL)]
    worker[Workers] -->|claim with a lease| db
    worker -->|signed POST| receiver[Receiver]
    worker -->|delivered, retry or dead| db
```

## Try it
Needs Python 3.11 or newer and PostgreSQL. With the database in Docker:

    docker run -d --name webhooks-db -e POSTGRES_PASSWORD=localdev -p 5433:5432 postgres:17
    pip install -r requirements.txt
    python demo.py

The demo shows authentication, a signed delivery, retries, and a worker being
killed in the middle of a send. It uses its own database, webhooks_demo.
Set DEMO_ADMIN_URL if your PostgreSQL is somewhere else.

## Delivery guarantee
At-least-once. A receiver can get the same event twice and should use the
Idempotency-Key header to ignore repeats. test_crash.py and demo.py show this.

## Design decisions
| Decision | Why | Cost |
|---|---|---|
| PostgreSQL is the queue, using FOR UPDATE SKIP LOCKED | One system to run, and workers do not wait for each other | Every job costs several database round trips |
| Each claim has a lease (30s) and a new token | A dead worker's job is taken over, and a stale worker cannot overwrite the result | A crashed job waits for its lease, and can be sent twice |
| Up to 5 attempts, waiting 2, 4, 8, 16s, then "dead" | A short outage is survived, a broken receiver is not retried forever | A longer outage ends in "dead", with no replay endpoint |
| The address is checked when accepted and again when connecting | A domain can change to an internal address later (DNS rebinding) | Uses a private detail of http.client, and ignores proxies |
| HMAC-SHA256 over "timestamp.body", one secret per destination | Receivers can reject forged and old requests | Secrets are stored as plain text |

## API
Every request needs an X-API-Key header, otherwise the answer is 401.
The /docs and /openapi.json pages are public.

| Request | Result |
|---|---|
| POST /deliveries with an Idempotency-Key header, endpoint_url, payload | 201, or 200 when repeated, 409 if the key had a different body, 422 for a non-public URL |
| GET /deliveries/{id} | Status and number of attempts |
| POST /destinations with endpoint_url | A secret for that scheme, host and port. 409 if one exists, unless rotate is true |

## Run it
Apply schema.sql to an empty database, then set DATABASE_URL.

    uvicorn api:app          # also needs API_KEY
    python run_worker.py     # also needs WEBHOOK_SECRET

Receivers can check signatures with verify() in signing.py, which also rejects
timestamps older than 5 minutes. If the database connection drops, the worker
reconnects, waiting 1, 2, 4... up to 30 seconds. For local testing only,
ALLOW_PRIVATE_DESTINATIONS=1 turns the address check off.

For a database created by an earlier version, run add_destinations.sql and
add_claim_index.sql once.

## Tests
Set TEST_DATABASE_URL to an empty test database (the tests drop its tables),
then run `python -m pytest -v`. The reconnect test also needs a user that can
run ALTER DATABASE, and access to the postgres database.

## Load test
`python loadtest.py` fills a throwaway database (webhooks_load) with jobs and
measures deliveries per second. On one Windows laptop with PostgreSQL 17 in
Docker, 10,000 queued jobs, a local receiver with no delay, two runs each:

| Workers | Before the claim index | After |
|---|---|---|
| 4 | 206-227 per second | 271-298 per second |
| 8 | 297-397 per second | 404-495 per second |

The claim query was reading and sorting the whole queue for every job. An index
on (next_attempt_at, id) lets it read from the front instead. Numbers vary a lot
between runs.

## Limits
- One shared API key: no per-client keys, ownership, or rate limiting.
- Destinations without their own secret use the shared WEBHOOK_SECRET.
- Rotating a secret takes effect at once, with no overlap period.
- The 10s send timeout is per network operation, not for the whole request.
- If the database is lost right after the last attempt succeeds, the job can be
  marked "dead" although it arrived.
- A network that goes silent without closing the connection is not handled or tested.
- Delivered rows are never cleaned up.
- Load tested on one laptop only, not deployed.
