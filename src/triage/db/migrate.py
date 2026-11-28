"""Apply sql/NNN_*.sql migrations in order, once each, recording a checksum.

Runs as the schema owner (MIGRATION_DATABASE_URL). Roles and databases must already
exist; create them once with `python -m triage.db.bootstrap`.

Usage:
    python -m uv run python -m triage.db.migrate [--database-url URL]
"""

import argparse
import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

from triage.db.connection import connect, migration_database_url

MIGRATIONS_DIR = Path(__file__).resolve().parents[3] / "sql"
_MIGRATION_NAME = re.compile(r"^\d{3}_[a-z0-9_]+\.sql$")

_BOOTSTRAP = """
CREATE SCHEMA IF NOT EXISTS triage;
CREATE TABLE IF NOT EXISTS triage.schema_migrations (
    filename   text        PRIMARY KEY,
    checksum   text        NOT NULL,
    applied_at timestamptz NOT NULL DEFAULT now()
);
"""


class MigrationError(RuntimeError):
    """Raised when an applied migration file has been modified."""


@dataclass(frozen=True)
class Migration:
    filename: str
    sql_text: str

    @property
    def checksum(self) -> str:
        return hashlib.sha256(self.sql_text.encode("utf-8")).hexdigest()


def discover(directory: Path = MIGRATIONS_DIR) -> list[Migration]:
    """Return migrations in `directory`, sorted by filename."""
    files = sorted(p for p in directory.iterdir() if _MIGRATION_NAME.match(p.name))
    return [Migration(p.name, p.read_text(encoding="utf-8")) for p in files]


def apply_migrations(url: str, directory: Path = MIGRATIONS_DIR) -> list[str]:
    """Apply pending migrations, each in its own transaction. Returns filenames applied."""
    applied_now: list[str] = []
    # autocommit: each conn.transaction() below is a real, independent transaction.
    with connect(url, autocommit=True) as conn:
        with conn.transaction():
            conn.execute(_BOOTSTRAP)
        done = {
            row["filename"]: row["checksum"]
            for row in conn.execute("SELECT filename, checksum FROM triage.schema_migrations")
        }
        for migration in discover(directory):
            if migration.filename in done:
                if done[migration.filename] != migration.checksum:
                    raise MigrationError(
                        f"{migration.filename} changed after it was applied; "
                        "add a new migration instead of editing it."
                    )
                continue
            with conn.transaction():
                conn.execute(migration.sql_text)
                conn.execute(
                    "INSERT INTO triage.schema_migrations (filename, checksum) VALUES (%s, %s)",
                    (migration.filename, migration.checksum),
                )
            applied_now.append(migration.filename)
    _setup_checkpointer_if_ready(url)
    return applied_now


def _setup_checkpointer_if_ready(url: str) -> None:
    """Create the LangGraph checkpointer tables once migration 006 has made their schema."""
    from triage.db.checkpointer import CHECKPOINT_SCHEMA, setup_checkpointer

    with connect(url, autocommit=True) as conn:
        exists = conn.execute(
            "SELECT 1 FROM pg_namespace WHERE nspname = %s", (CHECKPOINT_SCHEMA,)
        ).fetchone()
    if exists:
        setup_checkpointer(url)  # idempotent: it tracks its own migrations


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Apply triage schema migrations.")
    parser.add_argument("--database-url", help="defaults to MIGRATION_DATABASE_URL from .env")
    args = parser.parse_args(argv)

    applied = apply_migrations(args.database_url or migration_database_url())
    print("applied: " + (", ".join(applied) if applied else "nothing (up to date)"))


if __name__ == "__main__":
    main()
