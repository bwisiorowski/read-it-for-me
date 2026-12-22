import os
from pathlib import Path

import psycopg
from pgvector.psycopg import register_vector

ENV_PATH = Path(__file__).resolve().parents[1] / ".env"
REQUIRED = ("POSTGRES_USER", "POSTGRES_PASSWORD", "POSTGRES_DB")
SCHEMA = """
SELECT pg_advisory_xact_lock(1);        -- one at a time: two first connections would both create the tables
CREATE EXTENSION IF NOT EXISTS vector;
CREATE TABLE IF NOT EXISTS books (
    id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name text NOT NULL UNIQUE,          -- the clean file's name: white_nights
    title text NOT NULL,
    embed_model text NOT NULL,
    chunk_settings jsonb NOT NULL       -- how the chunks were made: {"size": 2000}
);
CREATE TABLE IF NOT EXISTS chunks (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    book_id integer NOT NULL REFERENCES books (id) ON DELETE CASCADE,
    chunk_index integer NOT NULL,       -- order within the book
    chapter text,
    text text NOT NULL,
    pages integer[] NOT NULL,           -- page_index values
    blocks jsonb NOT NULL,              -- [[page_index, block index], ...]
    embedding vector(1024) NOT NULL,    -- bge-m3
    UNIQUE (book_id, chunk_index)
);
CREATE TABLE IF NOT EXISTS summaries (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,  -- also the order: chunks, then their chapter; the book last
    book_id integer NOT NULL REFERENCES books (id) ON DELETE CASCADE,
    level text NOT NULL CHECK (level IN ('chunk', 'chapter', 'book')),
    chapter text,                       -- the chapter title; null for the book
    first_page integer NOT NULL,        -- page_index values
    last_page integer NOT NULL,
    text text NOT NULL,
    embedding vector(1024),             -- chapter and book summaries; chunk summaries are only a step
    chat_model text NOT NULL
);
"""


def read_env(path: Path) -> dict[str, str]:
    """KEY=VALUE lines of a .env file; comments, blank lines and lines without = are skipped."""
    values = {}
    if path.is_file():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                values[key.strip()] = value.strip().strip("\"'")
    return values


def settings(path: Path = ENV_PATH) -> dict:
    """Connection settings from .env; POSTGRES_* environment variables win."""
    env = read_env(path) | {key: value for key, value in os.environ.items() if key.startswith("POSTGRES_")}
    missing = [name for name in REQUIRED if not env.get(name)]
    if missing:
        raise RuntimeError(f"set {', '.join(missing)} in .env (see .env.example)")
    return {"host": env.get("POSTGRES_HOST", "127.0.0.1"), "port": int(env.get("POSTGRES_PORT", "5432")),
            "user": env["POSTGRES_USER"], "password": env["POSTGRES_PASSWORD"], "dbname": env["POSTGRES_DB"]}


def not_reachable(error: Exception) -> str:
    """The message for a database that refused the connection, with how to start it."""
    return f"database not reachable: {error}\nStart it with: docker compose up -d"


def create_schema(conn: psycopg.Connection) -> None:
    """Create the vector extension and the tables if they don't exist yet."""
    conn.execute(SCHEMA)


def connect() -> psycopg.Connection:
    """An autocommit connection with the schema in place and the vector type registered."""
    conn = psycopg.connect(**settings(), autocommit=True, connect_timeout=5)
    create_schema(conn)
    register_vector(conn)
    return conn
