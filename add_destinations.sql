-- Run once on a database created before this table existed.
CREATE TABLE IF NOT EXISTS destinations (
    origin     TEXT        PRIMARY KEY,
    secret     TEXT        NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
