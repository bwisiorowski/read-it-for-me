import re
import sys
import time

import numpy as np
import psycopg
from psycopg.types.json import Jsonb

import db
import llm
from chunk_book import book_title
from eval_search import EMB_DIR, load_index

CHUNK_INDEX = re.compile(r"chunks(\d+)(?:-o(\d+))?(-prefix)?")  # the names chunk_book.py gives its files
UPSERT_BOOK = """
INSERT INTO books (name, title, embed_model, chunk_settings) VALUES (%s, %s, %s, %s)
ON CONFLICT (name) DO UPDATE SET title = EXCLUDED.title, embed_model = EXCLUDED.embed_model,
    chunk_settings = EXCLUDED.chunk_settings
RETURNING id
"""
INSERT_CHUNK = """
INSERT INTO chunks (book_id, chunk_index, chapter, text, embed_text, pages, blocks, embedding)
VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
"""


def chunk_settings(index: str) -> dict:
    """The index name, plus size, overlap and prefix read back from a chunk_book.py name like chunks2000-o1-prefix."""
    match = CHUNK_INDEX.fullmatch(index)
    if not match:
        return {"index": index}
    return {"index": index, "size": int(match[1]), "overlap": int(match[2] or 0), "prefix": bool(match[3])}


def load(conn: psycopg.Connection, index: str, units: list[dict], vectors: np.ndarray, model: str) -> dict[str, int]:
    """Replace each book's rows with its units and vectors, one transaction per book. Returns chunks per book."""
    if len(vectors) != len(units):
        raise ValueError(f"{len(vectors)} vectors for {len(units)} units")
    loaded = {}
    for book in dict.fromkeys(unit["book"] for unit in units):
        rows = [(unit, vector) for unit, vector in zip(units, vectors) if unit["book"] == book]
        with conn.transaction():
            settings = Jsonb(chunk_settings(index))
            book_id = conn.execute(UPSERT_BOOK, (book, book_title(book), model, settings)).fetchone()[0]
            conn.execute("DELETE FROM chunks WHERE book_id = %s", (book_id,))
            with conn.cursor() as cur:
                cur.executemany(INSERT_CHUNK, [
                    (book_id, n, unit["chapter"], unit["text"], unit.get("embed_text"), unit["pages"],
                     Jsonb(unit.get("blocks", [])), vector) for n, (unit, vector) in enumerate(rows)])
        loaded[book] = len(rows)
    return loaded


def main(index: str) -> None:
    # the units stored with the vectors, so they can't drift from them if data/units is rebuilt
    units, vectors = load_index(EMB_DIR / f"{index}.json", llm.EMBED_MODEL)
    start = time.perf_counter()
    with db.connect() as conn:
        loaded = load(conn, index, units, vectors, llm.EMBED_MODEL)
        books, chunks = conn.execute("SELECT (SELECT count(*) FROM books), (SELECT count(*) FROM chunks)").fetchone()
    for book, n in loaded.items():
        print(f"{book}: {n} chunks")
    print(f"loaded {index} in {time.perf_counter() - start:.1f} s; the database holds {books} books, {chunks} chunks")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python scripts/load_book.py chunks2000")
    try:
        main(sys.argv[1])
    except psycopg.OperationalError as e:
        sys.exit(f"database not reachable: {e}\nStart it with: docker compose up -d")
    except (ValueError, OSError, RuntimeError) as e:  # another embedding model, a missing index, or .env incomplete
        sys.exit(str(e))
