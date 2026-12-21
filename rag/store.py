import numpy as np
import psycopg
from psycopg.types.json import Jsonb

from rag.chunk import book_title

UPSERT_BOOK = """
INSERT INTO books (name, title, embed_model, chunk_settings) VALUES (%s, %s, %s, %s)
ON CONFLICT (name) DO UPDATE SET title = EXCLUDED.title, embed_model = EXCLUDED.embed_model,
    chunk_settings = EXCLUDED.chunk_settings
RETURNING id
"""
INSERT_CHUNK = """
INSERT INTO chunks (book_id, chunk_index, chapter, text, pages, blocks, embedding)
VALUES (%s, %s, %s, %s, %s, %s, %s)
"""


def load(conn: psycopg.Connection, units: list[dict], vectors: np.ndarray, model: str,
         settings: dict) -> dict[str, int]:
    """Replace each book's rows with its units and vectors, one transaction per book. Returns chunks per book.

    Its summaries are deleted, as they retell the old chunks. settings, how the units were chunked, is stored with
    each book as given.
    """
    if len(vectors) != len(units):
        raise ValueError(f"{len(vectors)} vectors for {len(units)} units")
    loaded = {}
    for book in dict.fromkeys(unit["book"] for unit in units):
        rows = [(unit, vector) for unit, vector in zip(units, vectors) if unit["book"] == book]
        with conn.transaction():
            book_id = conn.execute(UPSERT_BOOK, (book, book_title(book), model, Jsonb(settings))).fetchone()[0]
            conn.execute("DELETE FROM chunks WHERE book_id = %s", (book_id,))
            conn.execute("DELETE FROM summaries WHERE book_id = %s", (book_id,))
            with conn.cursor() as cur:
                cur.executemany(INSERT_CHUNK, [
                    (book_id, n, unit["chapter"], unit["text"], unit["pages"], Jsonb(unit.get("blocks", [])), vector)
                    for n, (unit, vector) in enumerate(rows)])
        loaded[book] = len(rows)
    return loaded

