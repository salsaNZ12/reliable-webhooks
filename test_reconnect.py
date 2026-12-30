import os
import subprocess
import sys
import time

import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from test_claims import DSN, db
from test_worker import add_job, receiver, state


def wait_until(condition, seconds=40):
    deadline = time.time() + seconds
    while not condition():
        assert time.time() < deadline, "timed out"
        time.sleep(0.1)


def test_worker_reconnects_after_the_database_goes_away(db, receiver):
    name = conninfo_to_dict(DSN)["dbname"]
    allow = sql.SQL("ALTER DATABASE {} ALLOW_CONNECTIONS {}")
    env = {**os.environ, "DATABASE_URL": DSN, "WEBHOOK_SECRET": "test-secret",
           "PGAPPNAME": "worker-under-test"}
    backends = ("SELECT pid FROM pg_stat_activity "
                "WHERE application_name = 'worker-under-test' AND datname = %s")

    # A database cannot block its own connections, so use the "postgres" one.
    with psycopg.connect(make_conninfo(DSN, dbname="postgres"), autocommit=True) as admin:
        process = subprocess.Popen([sys.executable, "run_worker.py"], env=env)
        try:
            wait_until(lambda: admin.execute(backends, (name,)).fetchone())
            admin.execute(allow.format(sql.Identifier(name), sql.SQL("false")))
            admin.execute(f"SELECT pg_terminate_backend(pid) FROM ({backends}) w", (name,))
            time.sleep(2)   # reconnecting fails during this time
            assert process.poll() is None

            admin.execute(allow.format(sql.Identifier(name), sql.SQL("true")))
            add_job(db, receiver)
            wait_until(lambda: state(db)[0] == "delivered")
            assert receiver.keys == ["order-1"]
        finally:
            admin.execute(allow.format(sql.Identifier(name), sql.SQL("true")))
            process.kill()
            process.wait()
