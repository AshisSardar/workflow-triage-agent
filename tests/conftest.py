"""Shared fixtures.

DB tests need TEST_DATABASE_URL (app role) and TEST_MIGRATION_DATABASE_URL (owner role),
both pointing at a database whose name contains "test". They are skipped if either is unset.
"""

from collections.abc import Iterator
from typing import Any

import psycopg
import pytest
from langgraph.checkpoint.postgres import PostgresSaver
from psycopg.conninfo import conninfo_to_dict
from pydantic import SecretStr

from triage.config import get_settings
from triage.db.checkpointer import open_checkpointer
from triage.db.connection import connect
from triage.db.migrate import apply_migrations

Conn = psycopg.Connection[Any]


def _test_url(env_var: str, secret: SecretStr | None) -> str:
    if secret is None or not secret.get_secret_value():
        pytest.skip(f"{env_var} is not set in .env")
    url = secret.get_secret_value()
    dbname = str(conninfo_to_dict(url).get("dbname", ""))
    if "test" not in dbname.lower():
        pytest.exit(f"Refusing to run DB tests: {env_var} database '{dbname}' is not a test DB")
    return url


@pytest.fixture(scope="session")
def test_db_urls() -> tuple[str, str]:
    """(app_url, owner_url) for the test database."""
    get_settings.cache_clear()
    s = get_settings()
    app_url = _test_url("TEST_DATABASE_URL", s.test_database_url)
    owner_url = _test_url("TEST_MIGRATION_DATABASE_URL", s.test_migration_database_url)
    if conninfo_to_dict(app_url).get("dbname") != conninfo_to_dict(owner_url).get("dbname"):
        pytest.exit("TEST_DATABASE_URL and TEST_MIGRATION_DATABASE_URL use different databases")
    return app_url, owner_url


@pytest.fixture(scope="session")
def migrated_db(test_db_urls: tuple[str, str]) -> tuple[str, str]:
    """Drop and rebuild the triage schema (as owner) once per test session."""
    _, owner_url = test_db_urls
    with connect(owner_url, autocommit=True) as conn:
        conn.execute("DROP SCHEMA IF EXISTS triage CASCADE")
        conn.execute("DROP SCHEMA IF EXISTS langgraph CASCADE")
    apply_migrations(owner_url)
    return test_db_urls


@pytest.fixture
def checkpointer(migrated_db: tuple[str, str]) -> Iterator[PostgresSaver]:
    """LangGraph Postgres checkpointer (app role, autocommit, own connection)."""
    with open_checkpointer(migrated_db[0]) as saver:
        yield saver


def _rolled_back(url: str) -> Iterator[Conn]:
    connection = connect(url)
    try:
        yield connection
    finally:
        connection.rollback()
        connection.close()


@pytest.fixture
def conn(migrated_db: tuple[str, str]) -> Iterator[Conn]:
    """Runtime (triage_app) connection; rolled back after each test."""
    yield from _rolled_back(migrated_db[0])


@pytest.fixture
def owner_conn(migrated_db: tuple[str, str]) -> Iterator[Conn]:
    """Schema-owner connection; rolled back after each test."""
    yield from _rolled_back(migrated_db[1])
