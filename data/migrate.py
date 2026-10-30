"""Apply data/migrations/*.sql in order, once each. Usage: uv run python data/migrate.py"""
import os
import pathlib

import psycopg

DB = os.environ.get("DATABASE_URL", "postgresql://sahyog:sahyog@localhost:5432/sahyog")
DIR = pathlib.Path(__file__).parent / "migrations"


def migrate(url: str = DB) -> list[str]:
    applied = []
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute("create table if not exists schema_migration (name text primary key, at timestamptz default now())")
        done = {r[0] for r in conn.execute("select name from schema_migration")}
        for f in sorted(DIR.glob("*.sql")):
            if f.name in done:
                continue
            with conn.transaction():
                conn.execute(f.read_text())
                conn.execute("insert into schema_migration (name) values (%s)", (f.name,))
            applied.append(f.name)
    return applied


if __name__ == "__main__":
    print("applied:", migrate() or "nothing new")
