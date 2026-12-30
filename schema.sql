CREATE TABLE deliveries (
    id               BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    idempotency_key  TEXT        NOT NULL UNIQUE,
    endpoint_url     TEXT        NOT NULL,
    payload          JSONB       NOT NULL,
    status           TEXT        NOT NULL DEFAULT 'pending'
                     CHECK (status IN ('pending', 'processing', 'delivered', 'dead')),
    attempts         INTEGER     NOT NULL DEFAULT 0,
    next_attempt_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    lease_token      UUID,
    lease_expires_at TIMESTAMPTZ,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX deliveries_claim_idx
    ON deliveries (next_attempt_at, id)
    WHERE status IN ('pending', 'processing');

CREATE INDEX deliveries_lease_idx ON deliveries (lease_expires_at) WHERE status = 'processing';

CREATE TABLE IF NOT EXISTS destinations (
    origin     TEXT        PRIMARY KEY,
    secret     TEXT        NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
