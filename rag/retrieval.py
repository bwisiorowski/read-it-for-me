import psycopg

from rag import db, llm
from rag.keyword import BM25

MODES = ("vector", "keyword", "hybrid")
FUSION_DEPTH = 50  # how far down each ranking hybrid looks
RRF_K = 60  # reciprocal rank fusion's usual constant
S_SUMMARIES = 2  # use_summaries: chapter or book summaries added after the k chunks
BOOK = "SELECT id, embed_model FROM books WHERE name = %s"
NEAREST = """
SELECT chunk_index, text, pages, chapter, -(embedding <#> %(query)s) AS score
FROM chunks WHERE book_id = %(book_id)s
ORDER BY embedding <#> %(query)s, chunk_index
LIMIT %(k)s
"""  # <#> is the negative inner product; a tie keeps chunk order, as the numpy search does
NEAREST_SUMMARIES = """
SELECT level, chapter, first_page, last_page, text, -(embedding <#> %(query)s) AS score
FROM summaries WHERE book_id = %(book_id)s AND embedding IS NOT NULL
ORDER BY embedding <#> %(query)s, id
LIMIT %(k)s
"""  # chapter and book summaries: chunk summaries have no embedding
CHUNK_COUNT = "SELECT count(*) FROM chunks WHERE book_id = %s"
CHUNK_TEXTS = "SELECT chunk_index, text, pages, chapter FROM chunks WHERE book_id = %s ORDER BY chunk_index"
# shortcut: a book re-ingested with the same number of chunks keeps its old index in a running process, key on the
# texts' hash if books get re-ingested while a server runs
KEYWORD_INDEXES = {}  # (book id, chunk count) -> (the book's chunk rows, BM25 over their texts)


def fuse(rankings: list[list[int]]) -> list[tuple[int, float]]:
    """Reciprocal rank fusion of chunk_index rankings: sum of 1 / (60 + rank) over the lists a chunk is in, best first.

    Ties keep chunk order.
    """
    scores = {}
    for ranking in rankings:
        for rank, chunk in enumerate(ranking, 1):
            scores[chunk] = scores.get(chunk, 0.0) + 1 / (RRF_K + rank)
    return sorted(scores.items(), key=lambda item: (-item[1], item[0]))


def keyword_index(conn: psycopg.Connection, book_id: int) -> tuple[list[tuple], BM25]:
    """The book's chunk rows and a BM25 index over their texts, built once per book and chunk count."""
    key = (book_id, conn.execute(CHUNK_COUNT, (book_id,)).fetchone()[0])
    if key not in KEYWORD_INDEXES:
        rows = conn.execute(CHUNK_TEXTS, (book_id,)).fetchall()
        KEYWORD_INDEXES[key] = (rows, BM25([text for _, text, _, _ in rows]))
    return KEYWORD_INDEXES[key]


def keyword_ranking(conn: psycopg.Connection, book_id: int, question: str, k: int) -> list[tuple[tuple, float]]:
    """The k chunk rows with the highest BM25 score, best first; ties keep chunk order; chunks scoring 0 left out."""
    rows, bm25 = keyword_index(conn, book_id)
    scores = bm25.scores(question)
    order = sorted((i for i in range(len(rows)) if scores[i] > 0), key=lambda i: (-scores[i], rows[i][0]))
    return [(rows[i], float(scores[i])) for i in order[:k]]


def as_result(row: tuple, score: float) -> dict:
    _, text, pages, chapter = row[:4]
    return {"text": text, "pages": pages, "chapter": chapter, "score": score}


def summary_result(level: str, chapter: str | None, first: int, last: int, text: str, score: float) -> dict:
    """A summary as an excerpt: its whole page range as pages, and its level under "summary"."""
    return {"text": text, "pages": list(range(first, last + 1)), "chapter": chapter, "score": score, "summary": level}


def retrieve(question: str, book: str, k: int, conn: psycopg.Connection | None = None,
             mode: str = "vector", use_summaries: bool = False) -> list[dict]:
    """The k chunks of a book that best match the question, best first.

    vector: highest inner product with the question's embedding, exact search, no ANN index. keyword: highest BM25
    score over the chunk texts. hybrid: reciprocal rank fusion of the vector and keyword top 50. Each chunk is
    {"text", "pages", "chapter", "score"}, with the mode's own score. Opens a connection unless given one.
    use_summaries returns the same k chunks, then up to S_SUMMARIES of the book's chapter and book summaries that
    best match the question by vector score; a summary comes with its level as "summary" and all the pages it covers.
    """
    if mode not in MODES:
        raise ValueError(f"mode {mode!r}: use one of {', '.join(MODES)}")
    if use_summaries and mode != "vector":
        raise ValueError(f"use_summaries finds summaries by vector score, so it needs mode 'vector', not {mode!r}")
    if conn is None:
        with db.connect() as conn:
            return retrieve(question, book, k, conn, mode, use_summaries)
    row = conn.execute(BOOK, (book,)).fetchone()
    if row is None:
        raise ValueError(f"{book} isn't in the database: ingest its PDF with python -m rag ingest")
    book_id, model = row
    if model != llm.EMBED_MODEL:
        raise ValueError(f"{book} was embedded with {model}, not {llm.EMBED_MODEL}: "
                         "ingest its PDF again with python -m rag ingest")
    if mode == "keyword":
        return [as_result(chunk, score) for chunk, score in keyword_ranking(conn, book_id, question, k)]
    query = llm.embed([question])[0]
    depth = k if mode == "vector" else FUSION_DEPTH
    nearest = conn.execute(NEAREST, {"query": query, "book_id": book_id, "k": depth}).fetchall()
    if mode == "vector":
        results = [as_result(chunk, chunk[4]) for chunk in nearest]
        if use_summaries:  # added after the k chunks, never in place of one
            params = {"query": query, "book_id": book_id, "k": S_SUMMARIES}
            results += [summary_result(*row) for row in conn.execute(NEAREST_SUMMARIES, params).fetchall()]
        return results
    keyword = [chunk for chunk, _ in keyword_ranking(conn, book_id, question, FUSION_DEPTH)]
    chunks = {chunk[0]: chunk for chunk in [*nearest, *keyword]}
    fused = fuse([[chunk[0] for chunk in nearest], [chunk[0] for chunk in keyword]])
    return [as_result(chunks[index], score) for index, score in fused[:k]]
