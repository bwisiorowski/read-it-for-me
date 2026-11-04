import psycopg

from rag import db, keyword, llm
from rag.keyword import BM25

MODES = ("vector", "keyword", "hybrid", "weighted", "union")
FUSION_DEPTH = 50  # how far down each ranking hybrid and weighted look
RRF_K = 60  # reciprocal rank fusion's usual constant
W_VECTOR, W_KEYWORD = 1.0, 0.5  # weighted: a keyword-only chunk can't outrank a vector hit in the top 61
UNION_KEYWORD = 2  # union: M, the keyword chunks that take the bottom places of the vector list
BOOK = "SELECT id, embed_model FROM books WHERE name = %s"
NEAREST = """
SELECT chunk_index, text, pages, chapter, -(embedding <#> %(query)s) AS score
FROM chunks WHERE book_id = %(book_id)s
ORDER BY embedding <#> %(query)s, chunk_index
LIMIT %(k)s
"""  # <#> is the negative inner product; a tie keeps chunk order, as the numpy search does
CHUNK_COUNT = "SELECT count(*) FROM chunks WHERE book_id = %s"
CHUNK_TEXTS = "SELECT chunk_index, text, pages, chapter FROM chunks WHERE book_id = %s ORDER BY chunk_index"
# shortcut: a book re-ingested with the same number of chunks keeps its old index in a running process, key on the
# texts' hash if books get re-ingested while a server runs
KEYWORD_INDEXES = {}  # (book id, chunk count, stemming) -> (the book's chunk rows, BM25 over their texts)


def fuse(rankings: list[list[int]], weights: tuple[float, ...] | None = None) -> list[tuple[int, float]]:
    """Reciprocal rank fusion of chunk_index rankings: sum of weight / (60 + rank) over the lists a chunk is in.

    Every weight is 1 unless given. Best first; ties keep chunk order.
    """
    scores = {}
    for ranking, weight in zip(rankings, weights or [1.0] * len(rankings)):
        for rank, chunk in enumerate(ranking, 1):
            scores[chunk] = scores.get(chunk, 0.0) + weight / (RRF_K + rank)
    return sorted(scores.items(), key=lambda item: (-item[1], item[0]))


def union(vector: list[int], keywords: list[int], k: int) -> tuple[list[int], list[int]]:
    """The vector part and the keyword part of k chunks: the vector top k - M in order, then up to M keyword chunks
    not among them. If keyword brings fewer than M new ones, the next vector chunks fill the vector part.
    """
    m = min(UNION_KEYWORD, k)
    head = vector[:k - m]
    added = [chunk for chunk in keywords if chunk not in head][:m]
    fill = [chunk for chunk in vector[k - m:] if chunk not in added][:m - len(added)]
    return head + fill, added


def keyword_index(conn: psycopg.Connection, book_id: int) -> tuple[list[tuple], BM25]:
    """The book's chunk rows and a BM25 index over their texts, built once per book, chunk count and stemming."""
    key = (book_id, conn.execute(CHUNK_COUNT, (book_id,)).fetchone()[0], keyword.STEM)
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


def retrieve(question: str, book: str, k: int, conn: psycopg.Connection | None = None,
             mode: str = "vector") -> list[dict]:
    """The k chunks of a book that best match the question, best first.

    vector: highest inner product with the question's embedding, exact search, no ANN index. keyword: highest BM25
    score over the chunk texts. hybrid: reciprocal rank fusion of the vector and keyword top 50. weighted: the same,
    with keyword ranks counting half. union: the vector top k - 2, then new keyword chunks. Each chunk is
    {"text", "pages", "chapter", "score"}, with the mode's own score; union keeps each part's. Opens a connection
    unless given one.
    """
    if mode not in MODES:
        raise ValueError(f"mode {mode!r}: use one of {', '.join(MODES)}")
    if conn is None:
        with db.connect() as conn:
            return retrieve(question, book, k, conn, mode)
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
    depth = k if mode in ("vector", "union") else FUSION_DEPTH
    nearest = conn.execute(NEAREST, {"query": query, "book_id": book_id, "k": depth}).fetchall()
    if mode == "vector":
        return [as_result(chunk, chunk[4]) for chunk in nearest]
    found = keyword_ranking(conn, book_id, question, depth)
    if mode == "union":
        by_vector = {chunk[0]: (chunk, chunk[4]) for chunk in nearest}
        by_keyword = {chunk[0]: (chunk, score) for chunk, score in found}
        vector_part, keyword_part = union(list(by_vector), list(by_keyword), k)
        return [as_result(*by_vector[i]) for i in vector_part] + [as_result(*by_keyword[i]) for i in keyword_part]
    chunks = {chunk[0]: chunk for chunk in [*nearest, *(chunk for chunk, _ in found)]}
    weights = (W_VECTOR, W_KEYWORD) if mode == "weighted" else None
    fused = fuse([[chunk[0] for chunk in nearest], [chunk[0] for chunk, _ in found]], weights)
    return [as_result(chunks[index], score) for index, score in fused[:k]]
