import uuid
from contextlib import nullcontext

import psycopg
import pytest
import requests
from pgvector.psycopg import register_vector

from rag import db, llm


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


@pytest.fixture
def opened(monkeypatch):
    """db.connect() faked: this list holds every connection it opened, each a bare object."""
    connections = []

    def connect():
        connections.append(object())
        return nullcontext(connections[-1])

    monkeypatch.setattr(db, "connect", connect)
    return connections


@pytest.fixture
def ollama():
    """Skips the test if Ollama isn't reachable."""
    try:
        llm.SESSION.get(f"{llm.BASE_URL}/models", timeout=5)
    except requests.RequestException:
        pytest.skip("Ollama isn't reachable")
