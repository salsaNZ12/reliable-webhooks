import os
from pathlib import Path

import psycopg
import pytest

from claims import claim, complete

DSN = os.environ["TEST_DATABASE_URL"]


@pytest.fixture
def db():
    with psycopg.connect(DSN, autocommit=True) as conn:
        conn.execute("DROP TABLE IF EXISTS deliveries, destinations")
        conn.execute(Path("schema.sql").read_text())
        yield conn


def add_jobs(conn, count):
    for n in range(count):
        conn.execute(
            "INSERT INTO deliveries (idempotency_key, endpoint_url, payload) "
            "VALUES (%s, 'http://example.test', '{}')",
            (f"key-{n}",),
        )


def test_two_workers_get_different_jobs(db):
    add_jobs(db, 2)
    with psycopg.connect(DSN) as a, psycopg.connect(DSN) as b:
        b.execute("SET lock_timeout = '2s'")
        first = claim(a)   # a has not committed yet
        second = claim(b)
        assert first[0] != second[0]


def test_locked_job_is_skipped(db):
    add_jobs(db, 1)
    with psycopg.connect(DSN) as a, psycopg.connect(DSN) as b:
        b.execute("SET lock_timeout = '2s'")
        assert claim(a) is not None
        assert claim(b) is None


def test_expired_lease_is_reclaimed(db):
    add_jobs(db, 1)
    first = claim(db, lease_seconds=0)   # worker dies right after claiming
    second = claim(db)
    assert second[0] == first[0]
    assert second[1] != first[1]


def test_stale_worker_cannot_complete(db):
    add_jobs(db, 1)
    stale = claim(db, lease_seconds=0)
    fresh = claim(db)
    assert complete(db, *stale) is False
    assert complete(db, *fresh) is True
