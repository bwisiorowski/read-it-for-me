import numpy as np
import pytest

from evaluation.search import evaluate_db, score
from rag import llm, retrieval
from rag.retrieval import fuse, retrieve
from rag.store import load

MODEL = llm.EMBED_MODEL
SETTINGS = {"size": 2000}
QUERY = np.zeros(1024, dtype=np.float32)
QUERY[:2] = [0.6, 0.8]


def vector(*head):
    """A 1024-dimension unit vector that starts with head."""
    row = np.zeros(1024, dtype=np.float32)
    row[:len(head)] = head
    return row / np.linalg.norm(row)


def unit(book, text, page):
    return {"book": book, "text": text, "pages": [page], "chapter": "One", "blocks": [[page, 0]]}


UNITS = [unit("a_novel", "far away", 1), unit("a_novel", "close match", 2), unit("b_novel", "other book, exact", 3),
         unit("a_novel", "closest", 4), unit("a_novel", "same as closest", 5)]
VECTORS = np.array([vector(0, 0, 1), vector(0.6, 0.7), vector(0.6, 0.8), vector(0.6, 0.79), vector(0.6, 0.79)])


def numpy_ranking(book: str) -> list[dict]:
    """The reference: a book's units by dot product with QUERY, best first, a tie in row order (stable sort)."""
    rows = [i for i, u in enumerate(UNITS) if u["book"] == book]
    return [UNITS[rows[j]] for j in np.argsort(-(VECTORS[rows] @ QUERY), kind="stable")]


@pytest.fixture(autouse=True)
def no_cached_keyword_indexes(monkeypatch):
    """Each test schema numbers its books from 1, so a cache kept across tests could serve another test's book."""
    monkeypatch.setattr(retrieval, "KEYWORD_INDEXES", {})


@pytest.fixture
def loaded(conn, monkeypatch):
    load(conn, UNITS, VECTORS, MODEL, SETTINGS)
    monkeypatch.setattr(llm, "embed", lambda texts: np.array([QUERY for _ in texts]))
    return conn


@pytest.mark.db
def test_retrieve_ranks_one_book_by_inner_product(loaded):
    results = retrieve("any question", "a_novel", 3, loaded)
    assert [r["text"] for r in results] == ["closest", "same as closest", "close match"]  # a tie keeps chunk order
    assert set(results[0]) == {"text", "pages", "chapter", "score"}
    assert (results[0]["pages"], results[0]["chapter"]) == ([4], "One")
    assert np.allclose([r["score"] for r in results], [VECTORS[3] @ QUERY, VECTORS[4] @ QUERY, VECTORS[1] @ QUERY])


@pytest.mark.db
def test_retrieve_order_matches_numpy(loaded):
    expected = [u["text"] for u in numpy_ranking("a_novel")]
    assert [r["text"] for r in retrieve("any question", "a_novel", 10, loaded)] == expected


@pytest.mark.db
def test_retrieve_refuses_a_missing_book(loaded):
    with pytest.raises(ValueError, match="c_novel isn't in the database"):
        retrieve("any question", "c_novel", 3, loaded)


@pytest.mark.db
def test_retrieve_refuses_a_book_embedded_with_another_model(conn, monkeypatch):
    load(conn, UNITS[:2], VECTORS[:2], "bge-m3", SETTINGS)
    monkeypatch.setattr(llm, "embed", lambda texts: np.array([QUERY for _ in texts]))
    with pytest.raises(ValueError, match=f"embedded with bge-m3, not {MODEL}"):
        retrieve("any question", "a_novel", 3, conn)


@pytest.mark.db
def test_evaluate_db_gives_the_same_hits_as_numpy(loaded):
    questions = [
        {"book": "a_novel", "type": "fact", "question": "?", "answer": "", "pages": [5], "evidence": ["same as"]},
        {"book": "a_novel", "type": "fact", "question": "?", "answer": "", "pages": [1], "evidence": ["far"]},
        {"book": "b_novel", "type": "who", "question": "?", "answer": "", "pages": [3], "evidence": ["nope"]}]
    from_numpy = [score(q, numpy_ranking(q["book"])[:10]) for q in questions]
    from_db = evaluate_db(questions, loaded)
    assert [(r["page"], r["evidence"]) for r in from_db] == [(r["page"], r["evidence"]) for r in from_numpy] == [
        (2, 2), (4, 4), (1, None)]


def test_fuse_adds_one_over_60_plus_rank_from_each_list():
    fused = fuse([[10, 11, 12, 13], [20, 13]])
    assert [i for i, _ in fused] == [13, 10, 20, 11, 12]  # 13 is in both lists, 10 and 20 tie: chunk order
    assert dict(fused)[13] == pytest.approx(1 / 64 + 1 / 62)
    assert dict(fused)[20] == pytest.approx(1 / 61)  # first in one list beats second in the other


def test_an_unknown_mode_is_refused_before_any_query():
    with pytest.raises(ValueError, match="mode 'fuzzy'"):
        retrieve("any question", "a_novel", 3, object(), mode="fuzzy")


@pytest.mark.db
def test_keyword_ranks_by_bm25_and_leaves_out_chunks_without_a_query_word(loaded):
    results = retrieve("Which is the closest?", "a_novel", 3, loaded, mode="keyword")
    assert [r["text"] for r in results] == ["closest", "same as closest"]  # the shorter chunk first
    assert set(results[0]) == {"text", "pages", "chapter", "score"}
    assert results[0]["score"] > results[1]["score"] > 0


@pytest.mark.db
def test_keyword_ties_keep_chunk_order_and_stay_in_the_book(loaded):
    assert [r["text"] for r in retrieve("match far", "a_novel", 3, loaded, mode="keyword")] == ["far away",
                                                                                               "close match"]
    assert retrieve("other exact", "a_novel", 3, loaded, mode="keyword") == []  # those words are in b_novel


@pytest.mark.db
def test_hybrid_fuses_the_vector_and_keyword_rankings(loaded):
    # vector: closest, same as closest, close match, far away; keyword: far away
    results = retrieve("far", "a_novel", 3, loaded, mode="hybrid")
    assert [r["text"] for r in results] == ["far away", "closest", "same as closest"]
    assert [r["score"] for r in results] == pytest.approx([1 / 64 + 1 / 61, 1 / 61, 1 / 62])


@pytest.mark.db
def test_the_keyword_index_is_built_once_until_the_book_is_ingested_again(loaded, monkeypatch):
    built = []
    real = retrieval.BM25
    monkeypatch.setattr(retrieval, "BM25", lambda texts: built.append(len(texts)) or real(texts))
    retrieve("closest", "a_novel", 3, loaded, mode="keyword")
    retrieve("far", "a_novel", 3, loaded, mode="hybrid")
    assert built == [4]
    second = [{**u, "text": "second edition"} for u in UNITS if u["book"] == "a_novel"]  # as many chunks as before
    load(loaded, second, VECTORS[:4], MODEL, SETTINGS)
    assert len(retrieve("edition", "a_novel", 3, loaded, mode="keyword")) == 3
    assert built == [4, 4]


def add_summary(conn, book, level, chapter, first, last, text, embedding):
    book_id = conn.execute("SELECT id FROM books WHERE name = %s", (book,)).fetchone()[0]
    conn.execute("INSERT INTO summaries (book_id, level, chapter, first_page, last_page, text, embedding, chat_model) "
                 "VALUES (%s, %s, %s, %s, %s, %s, %s, 'test-model')",
                 (book_id, level, chapter, first, last, text, embedding))


@pytest.mark.db
@pytest.mark.parametrize("k", [3, 10])
def test_use_summaries_keeps_the_k_chunks_and_adds_the_2_best_summaries_after_them(loaded, k):
    add_summary(loaded, "a_novel", "chapter", "One", 1, 2, "a chapter summary", vector(0.6, 0.8))  # the query itself
    add_summary(loaded, "a_novel", "chapter", "Two", 3, 4, "another chapter summary", vector(0.6, 0.7))
    add_summary(loaded, "a_novel", "book", None, 1, 5, "the book summary", vector(0, 0, 1))  # third best: left out
    add_summary(loaded, "a_novel", "chunk", "One", 4, 4, "a chunk summary, never searched", None)
    add_summary(loaded, "b_novel", "chapter", "One", 3, 3, "another book's summary", vector(0.6, 0.8))
    chunks = retrieve("any question", "a_novel", k, loaded)
    with_summaries = retrieve("any question", "a_novel", k, loaded, use_summaries=True)
    assert with_summaries[:len(chunks)] == chunks  # exactly what vector search returns without summaries
    added = with_summaries[len(chunks):]
    assert len(added) == retrieval.MAX_SUMMARIES == 2
    assert added[0] == {"text": "a chapter summary", "pages": [1, 2], "chapter": "One", "score": pytest.approx(1.0),
                        "summary": "chapter"}
    assert (added[1]["text"], added[1]["pages"], added[1]["summary"]) == ("another chapter summary", [3, 4], "chapter")
    assert all("summary" not in r for r in chunks)


@pytest.mark.db
def test_use_summaries_adds_none_when_the_book_has_none(loaded):
    assert retrieve("any question", "a_novel", 3, loaded, use_summaries=True) == retrieve("any question", "a_novel", 3,
                                                                                         loaded)


def test_use_summaries_needs_the_vector_mode():
    with pytest.raises(ValueError, match="use_summaries"):
        retrieve("any question", "a_novel", 3, object(), mode="keyword", use_summaries=True)
