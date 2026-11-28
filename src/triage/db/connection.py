"""PostgreSQL connections (psycopg 3). Callers own transactions: commit or roll back."""

from typing import Any

import psycopg
from psycopg.rows import dict_row
from pydantic import SecretStr

from triage.config import get_settings


class DatabaseConfigError(RuntimeError):
    """Raised when a required database URL is not configured."""


def _require(env_var: str, value: SecretStr | None) -> str:
    if value is None or not value.get_secret_value():
        raise DatabaseConfigError(f"{env_var} is not set.")
    return value.get_secret_value()


def database_url() -> str:
    """Runtime URL (app role) from DATABASE_URL."""
    return _require("DATABASE_URL", get_settings().database_url)


def migration_database_url() -> str:
    """Schema-owner URL from MIGRATION_DATABASE_URL."""
    return _require("MIGRATION_DATABASE_URL", get_settings().migration_database_url)


def admin_database_url() -> str:
    """Superuser URL from ADMIN_DATABASE_URL (bootstrap only)."""
    return _require("ADMIN_DATABASE_URL", get_settings().admin_database_url)


def connect(url: str | None = None, *, autocommit: bool = False) -> psycopg.Connection[Any]:
    """Open a connection (dict rows) to `url`, defaulting to DATABASE_URL."""
    return psycopg.connect(url or database_url(), autocommit=autocommit, row_factory=dict_row)
