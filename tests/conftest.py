import os

# Must happen before any test module imports app.db, so that get_connection()
# never points at the real "nutricion" database used by the running app.
os.environ["POSTGRES_DB"] = "nutricion_test"

import contextlib

import psycopg  # noqa: E402
import pytest  # noqa: E402

from app.db import get_connection  # noqa: E402
from app.migrate import migrate  # noqa: E402


def _admin_dsn() -> str:
    return (
        f"host={os.environ.get('POSTGRES_HOST', 'localhost')} "
        f"dbname=nutricion "
        f"user={os.environ.get('POSTGRES_USER', 'nutricion')} "
        f"password={os.environ.get('POSTGRES_PASSWORD', 'nutricion')} "
        f"port={os.environ.get('POSTGRES_PORT', '5432')}"
    )


def _create_test_database_if_missing() -> None:
    with (
        psycopg.connect(_admin_dsn(), autocommit=True) as conn,
        conn.cursor() as cur,
        contextlib.suppress(psycopg.errors.DuplicateDatabase),
    ):
        cur.execute("CREATE DATABASE nutricion_test")


_create_test_database_if_missing()
migrate()


@pytest.fixture(autouse=True)
def _clean_database():
    """Each test starts from empty tables, so no test depends on what another left behind."""
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT string_agg(quote_ident(tablename), ', ') FROM pg_tables "
            "WHERE schemaname = 'public' AND tablename <> 'schema_version'"
        )
        tables = cur.fetchone()[0]
        if tables:
            cur.execute(f"TRUNCATE {tables} RESTART IDENTITY CASCADE")
    yield
