import os
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from signing import sign, verify
from test_claims import DSN, db
from worker import run_once


class Recorder(BaseHTTPRequestHandler):
    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"]))
        self.server.requests.append((self.headers, body))
        self.send_response(200)
        self.end_headers()

    def log_message(self, *args):
        pass


@pytest.fixture
def recorder():
    server = ThreadingHTTPServer(("127.0.0.1", 0), Recorder)
    server.requests = []
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.shutdown()
    server.server_close()


def add_job(conn, server, key):
    conn.execute(
        "INSERT INTO deliveries (idempotency_key, endpoint_url, payload) "
        "VALUES (%s, %s, '{\"order\": 1}')",
        (key, f"http://127.0.0.1:{server.server_port}/hook"),
    )


def test_receiver_can_verify_the_signature(db, recorder, monkeypatch):
    monkeypatch.setenv("WEBHOOK_SECRET", "test-secret")
    add_job(db, recorder, "order-1")
    run_once(db)
    headers, body = recorder.requests[0]
    timestamp, signature = headers["Webhook-Timestamp"], headers["Webhook-Signature"]
    assert verify("test-secret", timestamp, body, signature)
    assert not verify("wrong-secret", timestamp, body, signature)
    assert not verify("test-secret", timestamp, body + b" ", signature)


def test_old_signature_is_rejected():
    old = str(int(time.time()) - 600)
    assert not verify("s", old, b"{}", sign("s", old, b"{}"))


def test_worker_keeps_running_and_takes_new_jobs(db, recorder):
    env = {**os.environ, "DATABASE_URL": DSN, "WEBHOOK_SECRET": "test-secret"}
    process = subprocess.Popen([sys.executable, "run_worker.py"], env=env)
    try:
        for count, key in enumerate(["order-1", "order-2"], start=1):
            add_job(db, recorder, key)
            deadline = time.time() + 10
            while len(recorder.requests) < count and time.time() < deadline:
                time.sleep(0.1)
            assert len(recorder.requests) == count
        assert process.poll() is None
    finally:
        process.kill()
        process.wait()
