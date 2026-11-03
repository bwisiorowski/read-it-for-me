import uuid

import psycopg
import pytest
from pgvector.psycopg import register_vector

from rag import db


@pytest.fixture
def conn():
    """A connection to the real database, working in a throwaway schema; skips if the database isn't reachable."""
    try:
        connection = psycopg.connect(**db.settings(), autocommit=True, connect_timeout=3)
    except (psycopg.OperationalError, RuntimeError) as e:
        pytest.skip(f"database isn't reachable: {e}")
    schema = f"test_{uuid.uuid4().hex[:8]}"
    connection.execute("CREATE EXTENSION IF NOT EXISTS vector")  # in public, so dropping the test schema keeps it
    connection.execute(f"CREATE SCHEMA {schema}")
    connection.execute(f"SET search_path TO {schema}, public")
    try:
        db.create_schema(connection)
        register_vector(connection)
        yield connection
    finally:
        connection.execute(f"DROP SCHEMA {schema} CASCADE")
        connection.close()
