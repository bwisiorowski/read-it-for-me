import psycopg

from rag import db, llm

BOOK = "SELECT id, embed_model FROM books WHERE name = %s"
NEAREST = """
SELECT text, pages, chapter, -(embedding <#> %(query)s) AS score
FROM chunks WHERE book_id = %(book_id)s
ORDER BY embedding <#> %(query)s, chunk_index
LIMIT %(k)s
"""  # <#> is the negative inner product; a tie keeps chunk order, as the numpy search does


def retrieve(question: str, book: str, k: int, conn: psycopg.Connection | None = None) -> list[dict]:
    """The k chunks of a book with the highest inner product with the question, best first.

    Each is {"text", "pages", "chapter", "score"}. Exact search, no ANN index. Opens a connection unless given one.
    """
    if conn is None:
        with db.connect() as conn:
            return retrieve(question, book, k, conn)
    row = conn.execute(BOOK, (book,)).fetchone()
    if row is None:
        raise ValueError(f"{book} isn't in the database: ingest its PDF with python -m rag ingest")
    book_id, model = row
    if model != llm.EMBED_MODEL:
        raise ValueError(f"{book} was embedded with {model}, not {llm.EMBED_MODEL}: "
                         "ingest its PDF again with python -m rag ingest")
    query = llm.embed([question])[0]
    rows = conn.execute(NEAREST, {"query": query, "book_id": book_id, "k": k}).fetchall()
    return [{"text": text, "pages": pages, "chapter": chapter, "score": score} for text, pages, chapter, score in rows]
