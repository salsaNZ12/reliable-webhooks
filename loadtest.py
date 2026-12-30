"""Measure delivery throughput on a throwaway database.

    python loadtest.py --jobs 1000 --workers 1 4 8 --delay-ms 0
"""
import argparse
import os
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import psycopg
from psycopg.conninfo import make_conninfo

ADMIN = os.environ.get("LOAD_ADMIN_URL", "postgresql://postgres:localdev@127.0.0.1:5433/postgres")
NAME = "webhooks_load"   # dropped and created again on every run


class Receiver(BaseHTTPRequestHandler):
    def do_POST(self):
        self.rfile.read(int(self.headers["Content-Length"]))
        time.sleep(self.server.delay)
        with self.server.lock:
            self.server.arrivals.append((time.perf_counter(), self.headers["Idempotency-Key"]))
        self.send_response(200)
        self.end_headers()

    def log_message(self, *args):
        pass


class Server(ThreadingHTTPServer):
    request_queue_size = 128


def run(jobs, workers, delay):
    with psycopg.connect(ADMIN, autocommit=True) as admin:
        admin.execute(f"DROP DATABASE IF EXISTS {NAME} WITH (FORCE)")
        admin.execute(f"CREATE DATABASE {NAME}")
    dsn = make_conninfo(ADMIN, dbname=NAME)

    server = Server(("127.0.0.1", 0), Receiver)
    server.delay, server.arrivals, server.lock = delay, [], threading.Lock()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    processes = []
    try:
        with psycopg.connect(dsn, autocommit=True) as conn:
            conn.execute(Path("schema.sql").read_text(encoding="utf-8"))
            conn.execute(
                "INSERT INTO deliveries (idempotency_key, endpoint_url, payload) "
                "SELECT 'job-' || n, %s, '{}' FROM generate_series(1, %s) n",
                (f"http://127.0.0.1:{server.server_port}/hook", jobs),
            )
            conn.execute("ANALYZE deliveries")
            env = {**os.environ, "DATABASE_URL": dsn, "WEBHOOK_SECRET": "load-secret",
                   "ALLOW_PRIVATE_DESTINATIONS": "1"}
            processes = [
                subprocess.Popen([sys.executable, "run_worker.py"], env=env,
                                 stderr=subprocess.DEVNULL)
                for _ in range(workers)
            ]
            deadline = time.time() + 600
            count = "SELECT count(*) FROM deliveries WHERE status = 'delivered'"
            while conn.execute(count).fetchone()[0] < jobs:
                if any(p.poll() is not None for p in processes):
                    sys.exit("A worker stopped. Run run_worker.py by hand to see why.")
                if time.time() > deadline:
                    sys.exit("Timed out after 10 minutes.")
                time.sleep(0.5)
    finally:
        for process in processes:
            process.kill()
            process.wait()
        server.shutdown()
        server.server_close()

    times = [t for t, _ in server.arrivals]
    seconds = max(times) - min(times)
    duplicates = len(server.arrivals) - len({key for _, key in server.arrivals})
    return seconds, (jobs - 1) / seconds, duplicates


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--jobs", type=int, default=1000)
    parser.add_argument("--workers", type=int, nargs="+", default=[1, 4, 8])
    parser.add_argument("--delay-ms", type=int, default=0, help="how slow the receiver is")
    args = parser.parse_args()
    print(f"jobs={args.jobs} receiver_delay={args.delay_ms}ms")
    print("workers  seconds  per_second  duplicates")
    for workers in args.workers:
        seconds, rate, duplicates = run(args.jobs, workers, args.delay_ms / 1000)
        print(f"{workers:>7}  {seconds:>7.1f}  {rate:>10.0f}  {duplicates:>10}", flush=True)


if __name__ == "__main__":
    main()