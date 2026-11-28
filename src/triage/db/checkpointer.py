"""LangGraph Postgres checkpointer, kept in its own schema (`langgraph`)."""

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import psycopg
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from psycopg.rows import dict_row

from triage.db.connection import database_url
from triage.graph.state import TicketInput

CHECKPOINT_SCHEMA = "langgraph"

# Only these classes may be rebuilt from a checkpoint (the serializer refuses others).
SERDE = JsonPlusSerializer(allowed_msgpack_modules=[TicketInput])
_SERDE = SERDE


def connect_checkpoint_db(url: str) -> psycopg.Connection[Any]:
    """Connection settings PostgresSaver requires, with its tables in CHECKPOINT_SCHEMA."""
    return psycopg.connect(
        url,
        autocommit=True,
        prepare_threshold=0,
        row_factory=dict_row,
        options=f"-c search_path={CHECKPOINT_SCHEMA}",
    )


def make_checkpointer(conn: psycopg.Connection[Any]) -> PostgresSaver:
    return PostgresSaver(conn, serde=_SERDE)


@contextmanager
def open_checkpointer(url: str | None = None) -> Iterator[PostgresSaver]:
    """Checkpointer on its own connection (defaults to DATABASE_URL, the app role)."""
    with connect_checkpoint_db(url or database_url()) as conn:
        yield make_checkpointer(conn)


def setup_checkpointer(owner_url: str) -> None:
    """Create/upgrade the checkpointer tables. Run as the schema owner (from migrate)."""
    with connect_checkpoint_db(owner_url) as conn:
        make_checkpointer(conn).setup()
