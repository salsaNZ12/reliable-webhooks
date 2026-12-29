import os
import time

import psycopg

from worker import run_once


def main():
    os.environ["WEBHOOK_SECRET"]  # fail at startup if it is missing
    lease = int(os.environ.get("LEASE_SECONDS", "30"))
    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as conn:
        while True:
            if not run_once(conn, lease_seconds=lease):
                time.sleep(1)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
