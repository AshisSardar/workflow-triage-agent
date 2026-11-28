"""One-time cluster setup, run as a superuser: roles, databases, ownership.

    python -m uv run python -m triage.db.bootstrap

- Creates (or re-syncs the password of) two LOGIN roles, neither superuser:
    triage_owner  owns the databases and every object in schema triage (migrations only)
    triage_app    runtime role; owns nothing, gets grants from sql/004_app_privileges.sql
- Creates the dev and test databases (names from DATABASE_URL / TEST_DATABASE_URL) owned by
  triage_owner, or transfers them, and moves any objects owned by triage_app to triage_owner.
- Restricts CONNECT on those databases to the two roles.
- If MIGRATION_DATABASE_URL / TEST_MIGRATION_DATABASE_URL are not configured (env or .env),
  generates an owner password and writes the missing keys to .env (creating it if needed).
  When they are configured, nothing is written (Docker / CI pass everything as env vars).
  Prints no secrets.

Passwords come from .env: the app role's from DATABASE_URL, the owner's from
MIGRATION_DATABASE_URL. Then run `python -m triage.db.migrate` (and pytest) as usual.
"""

import re
import secrets
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit, urlunsplit

import psycopg
from psycopg import sql

from triage.config import get_settings
from triage.db.connection import admin_database_url, database_url

OWNER_ROLE = "triage_owner"
APP_ROLE = "triage_app"
ENV_FILE = Path(".env")

_ROLE_OPTIONS = "LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS"


def _user_password(url: str) -> tuple[str, str]:
    parts = urlsplit(url)
    if not parts.username or parts.password is None:
        raise ValueError("database URL must include user and password")
    return unquote(parts.username), unquote(parts.password)


def _dbname(url: str) -> str:
    return urlsplit(url).path.lstrip("/")


def _with_credentials(url: str, user: str, password: str) -> str:
    parts = urlsplit(url)
    host = parts.hostname or "localhost"
    netloc = f"{quote(user)}:{quote(password, safe='')}@{host}"
    if parts.port:
        netloc += f":{parts.port}"
    return urlunsplit(parts._replace(netloc=netloc))


def _set_env_key(key: str, value: str, path: Path = ENV_FILE) -> None:
    """Replace `key=...` in .env, or insert it after its non-migration sibling."""
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    line = f"{key}={value}"
    if re.search(rf"(?m)^{key}=", text):
        text = re.sub(rf"(?m)^{key}=.*$", lambda _: line, text)
    else:
        anchor = key.replace("MIGRATION_", "")  # e.g. TEST_DATABASE_URL
        if re.search(rf"(?m)^{anchor}=", text):
            text = re.sub(rf"(?m)^({anchor}=.*)$", lambda m: f"{m.group(1)}\n{line}", text)
        else:
            text = text.rstrip("\n") + f"\n{line}\n"
    path.write_text(text, encoding="utf-8", newline="")


def ensure_role(conn: psycopg.Connection, name: str, password: str) -> str:
    exists = conn.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (name,)).fetchone()
    verb = "ALTER" if exists else "CREATE"
    conn.execute(
        sql.SQL("{} ROLE {} " + _ROLE_OPTIONS + " PASSWORD {}").format(
            sql.SQL(verb), sql.Identifier(name), sql.Literal(password)
        )
    )
    return "updated" if exists else "created"


def ensure_database(conn: psycopg.Connection, dbname: str) -> str:
    exists = conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (dbname,)).fetchone()
    ident = sql.Identifier(dbname)
    if exists:
        conn.execute(
            sql.SQL("ALTER DATABASE {} OWNER TO {}").format(ident, sql.Identifier(OWNER_ROLE))
        )
    else:
        conn.execute(
            sql.SQL("CREATE DATABASE {} OWNER {}").format(ident, sql.Identifier(OWNER_ROLE))
        )
    conn.execute(sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(ident))
    conn.execute(
        sql.SQL("GRANT CONNECT, TEMPORARY ON DATABASE {} TO {}").format(
            ident, sql.Identifier(APP_ROLE)
        )
    )
    return "owner set" if exists else "created"


def reassign_app_objects(admin_url: str, dbname: str) -> None:
    """Move anything triage_app owns in `dbname` to triage_owner."""
    with psycopg.connect(_with_dbname(admin_url, dbname), autocommit=True) as conn:
        conn.execute(
            sql.SQL("REASSIGN OWNED BY {} TO {}").format(
                sql.Identifier(APP_ROLE), sql.Identifier(OWNER_ROLE)
            )
        )


def _with_dbname(url: str, dbname: str) -> str:
    return urlunsplit(urlsplit(url)._replace(path=f"/{dbname}"))


def main() -> None:
    settings = get_settings()
    admin_url = admin_database_url()
    app_urls = {"DATABASE_URL": database_url()}
    if settings.test_database_url is not None:
        app_urls["TEST_DATABASE_URL"] = settings.test_database_url.get_secret_value()

    app_user, app_password = _user_password(app_urls["DATABASE_URL"])
    if app_user != APP_ROLE:
        raise SystemExit(f"DATABASE_URL must use the {APP_ROLE} role (found {app_user!r})")

    existing_owner = settings.migration_database_url
    owner_password = (
        _user_password(existing_owner.get_secret_value())[1]
        if existing_owner is not None
        else secrets.token_urlsafe(24)
    )

    with psycopg.connect(admin_url, autocommit=True) as conn:
        print(f"role {OWNER_ROLE}: {ensure_role(conn, OWNER_ROLE, owner_password)}")
        print(f"role {APP_ROLE}: {ensure_role(conn, APP_ROLE, app_password)}")
        for url in app_urls.values():
            db = _dbname(url)
            print(f"database {db}: {ensure_database(conn, db)}")

    for key, url in app_urls.items():
        db = _dbname(url)
        reassign_app_objects(admin_url, db)
        print(f"database {db}: objects owned by {APP_ROLE} reassigned to {OWNER_ROLE}")
        owner_key = key.replace("DATABASE_URL", "MIGRATION_DATABASE_URL")
        if getattr(settings, owner_key.lower()) is None:
            _set_env_key(owner_key, _with_credentials(url, OWNER_ROLE, owner_password))
            print(f".env {owner_key}: written")


if __name__ == "__main__":
    main()
