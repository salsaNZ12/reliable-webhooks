import os
import subprocess
import sys
import threading
import time
from http.server import ThreadingHTTPServer

import pytest

from test_claims import DSN, db
from test_worker import Receiver, add_job, state
from worker import run_once


class HangFirst(Receiver):
    """Never answers the first request, so the worker is stuck while sending."""

    def do_POST(self):
        if self.server.arrived.is_set():
            return super().do_POST()
        self.rfile.read(int(self.headers["Content-Length"]))
        self.server.keys.append(self.headers["Idempotency-Key"])
        self.server.arrived.set()
        self.server.release.wait(20)


@pytest.fixture
def slow_receiver():
    server = ThreadingHTTPServer(("127.0.0.1", 0), HangFirst)
    server.keys, server.status = [], 200
    server.arrived, server.release = threading.Event(), threading.Event()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.release.set()
    server.shutdown()
    server.server_close()


def test_killed_worker_job_is_finished_by_another(db, slow_receiver):
    add_job(db, slow_receiver)
    env = {**os.environ, "DATABASE_URL": DSN, "LEASE_SECONDS": "1", "WEBHOOK_SECRET": "test-secret"}
    process = subprocess.Popen([sys.executable, "run_worker.py"], env=env)
    try:
        assert slow_receiver.arrived.wait(10)
    finally:
        process.kill()
        process.wait()

    assert state(db)[:2] == ("processing", 1)
    time.sleep(1.5)   # let the lease expire
    assert run_once(db) is True
    assert state(db)[:2] == ("delivered", 2)
    assert slow_receiver.keys == ["order-1", "order-1"]
