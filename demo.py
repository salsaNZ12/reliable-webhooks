"""A one minute tour on a throwaway database (webhooks_demo).

    docker start webhooks-db
    python demo.py
"""
import json
import os
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import psycopg
from psycopg.conninfo import make_conninfo

from signing import verify

ADMIN = os.environ.get("DEMO_ADMIN_URL", "postgresql://postgres:localdev@127.0.0.1:5433/postgres")
NAME = "webhooks_demo"   # dropped and created again on every run
http = urllib.request.build_opener(urllib.request.ProxyHandler({}))


class Receiver(BaseHTTPRequestHandler):
    """Plays the customer's server. The path decides how it behaves."""

    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"]))
        key = self.headers["Idempotency-Key"]
        seen = self.server.seen.setdefault(key, [])
        seen.append((self.headers, body))
        status = 200
        if self.path == "/flaky" and len(seen) < 3:
            status = 500
        hang = self.path == "/hang" and len(seen) == 1
        answer = "nothing yet" if hang else status
        print(f"      receiver got '{key}' (time {len(seen)}), answers {answer}", flush=True)
        if hang:
            self.server.hanging.set()
            self.server.release.wait(20)
            return
        self.send_response(status)
        self.end_headers()

    def log_message(self, *args):
        pass


def check(condition, message):
    if not condition:
        sys.exit(f"DEMO FAILED: {message}")
    print(f"   ok: {message}", flush=True)


def call(port, path, body, headers):
    request = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json", **headers},
    )
    try:
        with http.open(request, timeout=10) as response:
            return response.status, json.load(response)
    except urllib.error.HTTPError as error:
        return error.code, None


def wait_for(condition, what, seconds=30):
    deadline = time.time() + seconds
    while not condition():
        if time.time() > deadline:
            sys.exit(f"DEMO FAILED: timed out waiting for {what}")
        time.sleep(0.2)


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def main():
    with psycopg.connect(ADMIN, autocommit=True) as admin:
        admin.execute(f"DROP DATABASE IF EXISTS {NAME} WITH (FORCE)")
        admin.execute(f"CREATE DATABASE {NAME}")
    dsn = make_conninfo(ADMIN, dbname=NAME)
    env = {**os.environ, "DATABASE_URL": dsn, "API_KEY": "demo-key",
           "WEBHOOK_SECRET": "shared-demo-secret", "LEASE_SECONDS": "3"}
    env.pop("ALLOW_PRIVATE_DESTINATIONS", None)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Receiver)
    server.seen, server.hanging, server.release = {}, threading.Event(), threading.Event()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    processes = []

    def start(*command, **extra):
        process = subprocess.Popen([sys.executable, *command], env={**env, **extra},
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        processes.append(process)
        return process

    try:
        with psycopg.connect(dsn, autocommit=True) as db:
            db.execute(Path("schema.sql").read_text(encoding="utf-8"))

            print("\n1. The API protects itself", flush=True)
            port = free_port()
            api = start("-m", "uvicorn", "api:app", "--port", str(port))

            def api_is_up():
                check_alive = api.poll() is None
                if not check_alive:
                    sys.exit("DEMO FAILED: the API did not start")
                with socket.socket() as s:
                    return s.connect_ex(("127.0.0.1", port)) == 0

            wait_for(api_is_up, "the API")
            public = {"endpoint_url": "http://93.184.216.34/hook", "payload": {"order": 1}}
            private = {"endpoint_url": "http://127.0.0.1/hook", "payload": {}}
            key = {"X-API-Key": "demo-key"}
            status, _ = call(port, "/deliveries", public, {"Idempotency-Key": "a"})
            check(status == 401, "no API key -> 401")
            status, _ = call(port, "/deliveries", private, {**key, "Idempotency-Key": "a"})
            check(status == 422, "private address -> 422")
            first = call(port, "/deliveries", public, {**key, "Idempotency-Key": "a"})
            again = call(port, "/deliveries", public, {**key, "Idempotency-Key": "a"})
            check(first[0] == 201 and again[0] == 200 and first[1] == again[1],
                  "the same request twice creates one delivery")
            # No worker is running yet, so nothing was sent. Remove the example.
            db.execute("DELETE FROM deliveries")

            # The API rejects local addresses, so the local jobs go straight to the
            # database, and only the demo workers may send to 127.0.0.1.
            url = f"http://127.0.0.1:{server.server_port}"
            db.execute("INSERT INTO destinations (origin, secret) VALUES (%s, 'own-secret')",
                       (url,))

            def add(key, path):
                db.execute("INSERT INTO deliveries (idempotency_key, endpoint_url, payload) "
                           "VALUES (%s, %s, '{\"order\": 1}')", (key, url + path))

            def state(key):
                return db.execute("SELECT status, attempts FROM deliveries "
                                  "WHERE idempotency_key = %s", (key,)).fetchone()

            def delivered(key):
                wait_for(lambda: state(key)[0] == "delivered", key)
                return state(key)[1]

            print("\n2. A signed delivery", flush=True)
            worker = start("run_worker.py", ALLOW_PRIVATE_DESTINATIONS="1")
            add("signed", "/hook")
            delivered("signed")
            headers, body = server.seen["signed"][0]
            check(verify("own-secret", headers["Webhook-Timestamp"], body,
                         headers["Webhook-Signature"]),
                  "signature matches this destination's own secret")

            print("\n3. The receiver fails twice (waits 2s, then 4s)", flush=True)
            add("flaky", "/flaky")
            check(delivered("flaky") == 3, "delivered on attempt 3")

            print("\n4. The worker is killed while sending", flush=True)
            add("crash", "/hang")
            check(server.hanging.wait(15), "the worker is in the middle of sending")
            worker.kill()
            worker.wait()
            check(state("crash")[0] == "processing", "the job is stuck in 'processing'")
            start("run_worker.py", ALLOW_PRIVATE_DESTINATIONS="1")
            check(delivered("crash") == 2, "a new worker finished it after the lease expired")
            check(len(server.seen["crash"]) == 2,
                  "the receiver got it twice: use Idempotency-Key to ignore repeats")
        print("\nDemo finished.")
    finally:
        server.release.set()
        for process in processes:
            process.kill()
            process.wait()
        server.shutdown()
        server.server_close()


if __name__ == "__main__":
    main()
