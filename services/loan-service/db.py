"""Database access for loan-service (PostgreSQL via psycopg 3)."""

import os

import psycopg
from psycopg.rows import dict_row

SCHEMA = """
CREATE TABLE IF NOT EXISTS loans (
    "loanId"        UUID PRIMARY KEY,
    "equipmentId"   UUID NOT NULL,
    "equipmentName" TEXT NOT NULL,
    "borrowerName"  TEXT NOT NULL,
    "borrowerId"    TEXT NOT NULL,
    "loanDate"      DATE NOT NULL,
    "dueDate"       DATE NOT NULL,
    "status"        TEXT NOT NULL DEFAULT 'BORROWED',
    "notes"         TEXT NOT NULL DEFAULT '',
    "createdAt"     TIMESTAMPTZ NOT NULL,
    "updatedAt"     TIMESTAMPTZ NOT NULL
)
"""


class DatabaseUnavailable(Exception):
    """Raised when PostgreSQL cannot be reached or the connection drops."""


def _conninfo():
    url = os.environ.get("DATABASE_URL")
    if url:
        return url
    return psycopg.conninfo.make_conninfo(
        host=os.environ.get("DB_HOST", "localhost"),
        port=os.environ.get("DB_PORT", "5432"),
        dbname=os.environ.get("DB_NAME", "lablend"),
        user=os.environ.get("DB_USER", "lablend"),
        password=os.environ.get("DB_PASSWORD", ""),
    )


def get_conn():
    """Open a new connection. One connection per request keeps recovery simple
    after a database restart: nothing stale is left in a pool."""
    try:
        return psycopg.connect(_conninfo(), connect_timeout=3, row_factory=dict_row)
    except psycopg.OperationalError as exc:
        raise DatabaseUnavailable(str(exc)) from exc


def init_schema():
    with get_conn() as conn:
        conn.execute(SCHEMA)
