import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from claims import claim
from test_claims import db
from worker import run_once


class Receiver(BaseHTTPRequestHandler):
    def do_POST(self):
        self.rfile.read(int(self.headers["Content-Length"]))
        self.server.keys.append(self.headers["Idempotency-Key"])
        self.send_response(self.server.status)
        if self.server.status == 302:
            self.send_header("Location", "/elsewhere")
        self.end_headers()

    def log_message(self, *args):
        pass


@pytest.fixture
def receiver():
    server = ThreadingHTTPServer(("127.0.0.1", 0), Receiver)
    server.keys, server.status = [], 200
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.shutdown()
    server.server_close()


def add_job(conn, server):
    conn.execute(
        "INSERT INTO deliveries (idempotency_key, endpoint_url, payload) "
        "VALUES ('order-1', %s, '{}')",
        (f"http://127.0.0.1:{server.server_port}/hook",),
    )


def state(conn):
    return conn.execute(
        "SELECT status, attempts, next_attempt_at > now() FROM deliveries"
    ).fetchone()


def test_success_is_delivered(db, receiver):
    add_job(db, receiver)
    assert run_once(db) is True
    assert receiver.keys == ["order-1"]
    assert state(db)[:2] == ("delivered", 1)


@pytest.mark.parametrize("code", [500, 302])
def test_failure_is_retried_later(db, receiver, code):
    receiver.status = code
    add_job(db, receiver)
    run_once(db, base_delay=60)
    assert state(db) == ("pending", 1, True)
    assert run_once(db) is False


def test_gives_up_after_max_attempts(db, receiver):
    receiver.status = 500
    add_job(db, receiver)
    run_once(db, max_attempts=1)
    assert state(db)[:2] == ("dead", 1)


def test_crashing_job_is_not_retried_forever(db, receiver):
    add_job(db, receiver)
    claim(db, lease_seconds=0)   # the only allowed attempt, then the worker dies
    assert run_once(db, max_attempts=1) is False
    assert state(db)[:2] == ("dead", 1)
    assert receiver.keys == []
