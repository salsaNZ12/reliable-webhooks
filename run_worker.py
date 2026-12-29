import os

import psycopg

from worker import run_once

with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as conn:
    run_once(conn, lease_seconds=int(os.environ.get("LEASE_SECONDS", "30")))
