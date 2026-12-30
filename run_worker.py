import logging
import os
import time

import psycopg

from worker import run_once

log = logging.getLogger("worker")


def main():
    os.environ["WEBHOOK_SECRET"]  # fail at startup if it is missing
    lease = int(os.environ.get("LEASE_SECONDS", "30"))
    dsn = os.environ["DATABASE_URL"]
    delay = 1
    while True:
        try:
            with psycopg.connect(dsn, autocommit=True, connect_timeout=5) as conn:
                log.info("connected to the database")
                while True:
                    busy = run_once(conn, lease_seconds=lease)
                    delay = 1
                    if not busy:
                        time.sleep(1)
        except psycopg.OperationalError as error:
            log.warning("database error, retrying in %ss: %s", delay, error)
            time.sleep(delay)
            delay = min(delay * 2, 30)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    try:
        main()
    except KeyboardInterrupt:
        pass
