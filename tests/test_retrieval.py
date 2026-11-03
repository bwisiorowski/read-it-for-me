import numpy as np
import pytest

from evaluation.search import evaluate_db, score
from rag import llm
from rag.retrieval import retrieve
from rag.store import load

MODEL = llm.EMBED_MODEL
SETTINGS = {"index": "chunks2000", "size": 2000, "overlap": 0, "prefix": False}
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
    questions = [{"book": "a_novel", "type": "fact", "question": "?", "answer": "", "pages": [5], "evidence": ["same as"]},
                 {"book": "a_novel", "type": "fact", "question": "?", "answer": "", "pages": [1], "evidence": ["far"]},
                 {"book": "b_novel", "type": "who", "question": "?", "answer": "", "pages": [3], "evidence": ["nope"]}]
    from_numpy = [score(q, numpy_ranking(q["book"])[:10]) for q in questions]
    from_db = evaluate_db(questions, loaded)
    assert [(r["page"], r["evidence"]) for r in from_db] == [(r["page"], r["evidence"]) for r in from_numpy] == [
        (2, 2), (4, 4), (1, None)]
