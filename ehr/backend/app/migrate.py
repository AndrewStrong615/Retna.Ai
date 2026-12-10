"""Apply migrations/*.sql in name order, each once. Run as the owner: python -m app.migrate"""
import pathlib

import psycopg

from . import config

DIR = pathlib.Path(__file__).resolve().parent.parent / "migrations"


def migrate(url=None):
    with psycopg.connect(url or config.OWNER_DATABASE_URL, autocommit=True) as conn:
        conn.execute("CREATE TABLE IF NOT EXISTS schema_migrations (name text PRIMARY KEY, "
                     "applied_at timestamptz NOT NULL DEFAULT now())")
        done = {r[0] for r in conn.execute("SELECT name FROM schema_migrations")}
        for f in sorted(DIR.glob("*.sql")):
            if f.name not in done:
                with conn.transaction():
                    conn.execute(f.read_text())
                    conn.execute("INSERT INTO schema_migrations (name) VALUES (%s)", (f.name,))
                print("applied", f.name)


if __name__ == "__main__":
    migrate()
