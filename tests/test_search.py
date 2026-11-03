import json

import numpy as np
import pytest

from evaluation.search import evaluate, evidence_match, first_hit, hit_counts, normalize, top_rows
from rag.store import load_index


def unit(book, text, *pages):
    return {"book": book, "text": text, "pages": list(pages), "chapter": None}


def question(book, pages, evidence, kind="fact"):
    return {"book": book, "type": kind, "question": "?", "answer": "", "pages": pages, "evidence": evidence}


@pytest.mark.parametrize("text, expected", [
    ("“Preparing your double.”", '"preparing your double."'),
    ("Graham’s  first\nname", "graham's first name"),
    ("CHAPTER I.  INSOMNIA", "chapter i. insomnia"),
])
def test_normalize(text, expected):
    assert normalize(text) == expected


def test_evidence_match_ignores_quote_style_whitespace_and_case():
    q = question("b", [1], ["“Preparing your double.”"])
    assert evidence_match(unit("b", 'He smiled.\n"PREPARING   your double." he said', 1), q)
    assert not evidence_match(unit("b", "Preparing his double.", 1), q)


def test_evidence_match_needs_one_quote_of_several():
    q = question("b", [1, 2], ["the organiser of the revolt", "the head of the Wind Vanes Control"])
    assert evidence_match(unit("b", "He pushed his way to the head of the Wind Vanes Control.", 2), q)


def test_top_rows_by_dot_product():
    vectors = np.array([[1.0, 0.0], [0.0, 1.0], [0.6, 0.8]], dtype=np.float32)
    assert top_rows(np.array([0.0, 1.0], dtype=np.float32), vectors, 2) == [1, 2]
    assert top_rows(np.array([0.0, 1.0], dtype=np.float32), vectors, 10) == [1, 2, 0]


def test_first_hit_is_a_rank_from_one_or_none():
    assert first_hit([1, 5, 7], lambda n: n > 4) == 2
    assert first_hit([1, 2], lambda n: n > 4) is None


def test_evaluate_searches_only_the_question_book():
    units = [unit("a", "the answer is here", 7), unit("b", "a closer match in another book", 7),
             unit("a", "nothing", 8), unit("a", "same page, wrong text", 7)]
    vectors = np.array([[0.6, 0.8], [0.0, 1.0], [1.0, 0.0], [0.8, 0.6]], dtype=np.float32)
    query = np.array([0.0, 1.0], dtype=np.float32)
    [result] = evaluate([question("a", [7], ["The answer is here"])], units, vectors, [query])
    assert (result["page"], result["evidence"]) == (1, 1)
    assert result["top"]["text"] == "the answer is here"

    [result] = evaluate([question("a", [7], ["nowhere at all"])], units, vectors, [query])
    assert (result["page"], result["evidence"]) == (1, None)


def test_hit_counts_by_page_and_evidence():
    results = [{"page": 1, "evidence": 1}, {"page": 2, "evidence": None}, {"page": None, "evidence": None},
               {"page": 5, "evidence": 10}, {"page": None, "evidence": 5}, {"page": 3, "evidence": 8}]
    counts = hit_counts(results)
    assert [counts["page", k] for k in (1, 3, 10)] == [1, 3, 4]
    assert [counts["evidence", k] for k in (1, 3, 5, 8, 10)] == [1, 1, 2, 3, 4]


def write_index(tmp_path, model, rows=2):
    path = tmp_path / "paragraphs.json"
    path.write_text(json.dumps({"model": model, "units": [unit("a", "x", 1), unit("a", "y", 2)]}), encoding="utf-8")
    np.save(tmp_path / "paragraphs.npy", np.zeros((rows, 4), dtype=np.float32))
    return path


def test_load_index_returns_units_and_vectors(tmp_path):
    units, vectors = load_index(write_index(tmp_path, "bge-m3-8k"), "bge-m3-8k")
    assert len(units) == 2 and vectors.shape == (2, 4)


def test_load_index_refuses_another_embedding_model(tmp_path):
    with pytest.raises(ValueError, match="built with bge-m3, not bge-m3-8k"):
        load_index(write_index(tmp_path, "bge-m3"), "bge-m3-8k")


def test_load_index_refuses_vectors_that_do_not_match_the_units(tmp_path):
    with pytest.raises(ValueError, match="3 vectors for 2 units"):
        load_index(write_index(tmp_path, "bge-m3-8k", rows=3), "bge-m3-8k")
