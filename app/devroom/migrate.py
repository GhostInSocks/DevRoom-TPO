"""Apply migrations/NNN_*.sql in order, each exactly once.

Run:  python3 -m devroom.migrate
Safe to run on every deploy/boot: already-applied files are skipped, and an
advisory lock stops two instances from migrating at the same time.
"""
import logging
import os
import sys
from pathlib import Path

import psycopg

MIGRATIONS_DIR = Path(__file__).resolve().parent.parent / "migrations"
LOCK_ID = 7_301_955  # arbitrary constant, identifies "devroom migrations" lock

log = logging.getLogger("devroom.migrate")


def migrate(database_url: str) -> list[str]:
    applied_now = []
    with psycopg.connect(database_url, autocommit=True) as conn:
        conn.execute("SELECT pg_advisory_lock(%s)", (LOCK_ID,))
        try:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS schema_migrations ("
                " version TEXT PRIMARY KEY, applied_at TIMESTAMPTZ NOT NULL DEFAULT now())"
            )
            done = {r[0] for r in conn.execute("SELECT version FROM schema_migrations")}
            for path in sorted(MIGRATIONS_DIR.glob("*.sql")):
                if path.name in done:
                    continue
                with conn.transaction():  # the whole file, or nothing
                    conn.execute(path.read_text())
                    conn.execute("INSERT INTO schema_migrations (version) VALUES (%s)", (path.name,))
                log.info("applied %s", path.name)
                applied_now.append(path.name)
        finally:
            conn.execute("SELECT pg_advisory_unlock(%s)", (LOCK_ID,))
    return applied_now


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    url = os.environ.get("DEVROOM_DATABASE_URL")
    if not url:
        sys.exit("DEVROOM_DATABASE_URL is not set")
    applied = migrate(url)
    log.info("up to date" if not applied else f"{len(applied)} migration(s) applied")
