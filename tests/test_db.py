import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import psycopg
import pytest

from rag import db
from rag.store import load

MODEL = "bge-m3-8k"
SETTINGS = {"size": 2000}
SUMMARIZE = """
INSERT INTO summaries (book_id, level, first_page, last_page, text, chat_model)
SELECT id, 'book', 4, 5, name, 'm' FROM books
"""


def write_env(tmp_path, text):
    path = tmp_path / ".env"
    path.write_text(text, encoding="utf-8")
    return path


@pytest.fixture
def no_postgres_env(monkeypatch):
    for name in ("POSTGRES_USER", "POSTGRES_PASSWORD", "POSTGRES_DB", "POSTGRES_HOST", "POSTGRES_PORT"):
        monkeypatch.delenv(name, raising=False)
    return monkeypatch


def test_read_env_skips_comments_blank_and_broken_lines(tmp_path):
    path = write_env(tmp_path, '# comment\nPOSTGRES_USER=rag\n\nPOSTGRES_PASSWORD = "se=cret"\nBROKEN LINE\n')
    assert db.read_env(path) == {"POSTGRES_USER": "rag", "POSTGRES_PASSWORD": "se=cret"}


def test_read_env_of_a_missing_file(tmp_path):
    assert db.read_env(tmp_path / ".env") == {}


def test_settings_come_from_the_env_file_and_environment_variables_win(tmp_path, no_postgres_env):
    path = write_env(tmp_path, "POSTGRES_USER=rag\nPOSTGRES_PASSWORD=pw\nPOSTGRES_DB=books\nPOSTGRES_HOST=db.local\n"
                               "POSTGRES_PORT=5432\n")
    no_postgres_env.setenv("POSTGRES_PORT", "6543")
    assert db.settings(path) == {"host": "db.local", "port": 6543, "user": "rag", "password": "pw", "dbname": "books"}


def test_settings_default_host_and_port(tmp_path, no_postgres_env):
    path = write_env(tmp_path, "POSTGRES_USER=rag\nPOSTGRES_PASSWORD=pw\nPOSTGRES_DB=books\n")
    assert (db.settings(path)["host"], db.settings(path)["port"]) == ("127.0.0.1", 5432)


def test_settings_need_user_password_and_database(tmp_path, no_postgres_env):
    with pytest.raises(RuntimeError, match="POSTGRES_PASSWORD"):
        db.settings(write_env(tmp_path, "POSTGRES_USER=rag\nPOSTGRES_DB=books\n"))


def test_load_refuses_vectors_that_do_not_match_the_units():
    with pytest.raises(ValueError, match="3 vectors for 2 units"):
        load(None, [unit("a", 0, [4]), unit("a", 1, [5])], vectors(3), MODEL, SETTINGS)


def unit(book, n, pages):
    return {"book": book, "text": f"text {n}", "pages": pages, "chapter": "One", "blocks": [[pages[0], n]]}


def vectors(n, dim=1024):
    rows = np.random.default_rng(n).random((n, dim), dtype=np.float32)
    return rows / np.linalg.norm(rows, axis=1, keepdims=True)


def columns(conn, table):
    return dict(conn.execute("SELECT attname, format_type(atttypid, atttypmod) FROM pg_attribute "
                             "WHERE attrelid = %s::regclass AND attnum > 0 AND NOT attisdropped", (table,)))


def chunk_rows(conn):
    return conn.execute("SELECT b.name, c.chunk_index, c.chapter, c.text, c.pages, c.blocks, c.embedding "
                        "FROM chunks c JOIN books b ON b.id = c.book_id ORDER BY b.name, c.chunk_index").fetchall()


@pytest.mark.db
def test_create_schema_twice_and_its_columns(conn):
    db.create_schema(conn)
    assert set(columns(conn, "books")) == {"id", "name", "title", "embed_model", "chunk_settings"}
    chunk_columns = columns(conn, "chunks")
    assert set(chunk_columns) == {"id", "book_id", "chunk_index", "chapter", "text", "pages", "blocks", "embedding"}
    assert (chunk_columns["pages"], chunk_columns["blocks"], chunk_columns["embedding"]) == (
        "integer[]", "jsonb", "vector(1024)")
    summary_columns = columns(conn, "summaries")
    assert set(summary_columns) == {"id", "book_id", "level", "chapter", "first_page", "last_page", "text", "embedding",
                                    "chat_model"}
    assert summary_columns["embedding"] == "vector(1024)"


@pytest.mark.db
def test_two_first_connections_at_once_both_get_the_tables(conn):
    schema = conn.execute("SELECT current_schema()").fetchone()[0]
    conn.execute("DROP TABLE summaries, chunks, books")
    with (psycopg.connect(**db.settings(), autocommit=True, options=f"-c search_path={schema},public") as other,
          ThreadPoolExecutor(1) as pool):
        with conn.transaction():
            db.create_schema(conn)
            second = pool.submit(db.create_schema, other)  # while the first one's tables aren't committed yet
            waiting = "SELECT count(*) FROM pg_locks WHERE pid = %s AND NOT granted"
            while not second.done() and not conn.execute(waiting, (other.info.backend_pid,)).fetchone()[0]:
                time.sleep(0.01)
        second.result(timeout=10)


@pytest.mark.db
def test_summaries_need_a_known_level_and_go_with_their_book(conn):
    book_id = conn.execute("INSERT INTO books (name, title, embed_model, chunk_settings) "
                           "VALUES ('a_novel', 'A Novel', 'm', '{}') RETURNING id").fetchone()[0]
    insert = ("INSERT INTO summaries (book_id, level, chapter, first_page, last_page, text, chat_model) "
              "VALUES (%s, %s, NULL, 1, 2, 'text', 'm')")
    with pytest.raises(psycopg.errors.CheckViolation):
        conn.execute(insert, (book_id, "paragraph"))
    conn.execute(insert, (book_id, "book"))
    conn.execute("DELETE FROM books WHERE id = %s", (book_id,))
    assert conn.execute("SELECT count(*) FROM summaries").fetchone()[0] == 0


@pytest.mark.db
def test_load_writes_books_and_chunks(conn):
    units = [unit("a_novel", 0, [4]), unit("a_novel", 1, [4, 5]), unit("b_novel", 0, [7])]
    rows = vectors(3)
    settings = {"index": "my index", "size": 123, "anything": [1, 2]}  # stored as given
    assert load(conn, units, rows, MODEL, settings) == {"a_novel": 2, "b_novel": 1}
    assert conn.execute("SELECT name, title, embed_model, chunk_settings FROM books ORDER BY name").fetchall() == [
        ("a_novel", "A Novel", MODEL, settings), ("b_novel", "B Novel", MODEL, settings)]
    stored = chunk_rows(conn)
    assert [row[:6] for row in stored] == [
        ("a_novel", 0, "One", "text 0", [4], [[4, 0]]),
        ("a_novel", 1, "One", "text 1", [4, 5], [[4, 1]]),
        ("b_novel", 0, "One", "text 0", [7], [[7, 0]]),
    ]
    assert np.allclose(np.array([row[6].to_numpy() for row in stored]), rows, atol=1e-6)  # pgvector's Vector


@pytest.mark.db
def test_reloading_a_book_replaces_its_rows(conn):
    load(conn, [unit("a_novel", 0, [4]), unit("a_novel", 1, [5]), unit("b_novel", 0, [7])], vectors(3), MODEL,
         SETTINGS)
    ids = dict(conn.execute("SELECT name, id FROM books"))
    load(conn, [unit("a_novel", 0, [9])], vectors(1), MODEL, {"size": 1000})
    assert [row[:2] + row[4:5] for row in chunk_rows(conn)] == [("a_novel", 0, [9]), ("b_novel", 0, [7])]
    assert dict(conn.execute("SELECT name, id FROM books")) == ids
    assert conn.execute("SELECT chunk_settings->>'size' FROM books WHERE name = 'a_novel'").fetchone()[0] == "1000"


@pytest.mark.db
def test_reloading_a_book_deletes_its_summaries_of_the_old_text(conn):
    load(conn, [unit("a_novel", 0, [4]), unit("b_novel", 0, [4])], vectors(2), MODEL, SETTINGS)
    conn.execute(SUMMARIZE)
    load(conn, [unit("a_novel", 0, [9])], vectors(1), MODEL, SETTINGS)
    assert conn.execute("SELECT text FROM summaries").fetchall() == [("b_novel",)]


@pytest.mark.db
def test_a_failed_reload_keeps_the_old_rows(conn):
    load(conn, [unit("a_novel", 0, [4]), unit("a_novel", 1, [5])], vectors(2), MODEL, SETTINGS)
    conn.execute(SUMMARIZE)
    with pytest.raises(psycopg.Error):  # 3 dimensions don't fit vector(1024)
        load(conn, [unit("a_novel", 0, [9]), unit("a_novel", 1, [9])], vectors(2, dim=3), MODEL, {"size": 1000})
    assert [row[4] for row in chunk_rows(conn)] == [[4], [5]]
    assert conn.execute("SELECT chunk_settings->>'size' FROM books").fetchone()[0] == "2000"
    assert conn.execute("SELECT text FROM summaries").fetchall() == [("a_novel",)]
