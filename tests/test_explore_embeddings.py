import json

import numpy as np

from explore_embeddings import label, load_book, matrix_table, on_pages, top_matches


def test_load_book_keeps_paragraphs_on_body_pages(tmp_path):
    path = tmp_path / "book.json"
    path.write_text(json.dumps({"pages": [
        {"page_index": 0, "kind": "front_matter", "blocks": [{"type": "paragraph", "text": "A Novel"}]},
        {"page_index": 4, "kind": "body", "blocks": [{"type": "heading", "text": "FIRST NIGHT"},
                                                     {"type": "paragraph", "text": "One"},
                                                     {"type": "paragraph", "text": "Two"}]},
        {"page_index": 5, "kind": "back_matter", "blocks": [{"type": "paragraph", "text": "License"}]},
    ]}), encoding="utf-8")
    assert load_book(path) == [{"page": 4, "n": 0, "text": "One"}, {"page": 4, "n": 1, "text": "Two"}]


def test_on_pages_keeps_the_listed_pages():
    paragraphs = [{"page": 4, "n": 0, "text": "a"}, {"page": 5, "n": 0, "text": "b"}, {"page": 6, "n": 0, "text": "c"}]
    assert on_pages(paragraphs, [4, 6]) == [paragraphs[0], paragraphs[2]]


def test_top_matches_returns_the_best_first():
    vectors = np.array([[1.0, 0.0], [0.0, 1.0], [0.6, 0.8]], dtype=np.float32)
    matches = top_matches(np.array([0.0, 1.0], dtype=np.float32), vectors, k=2)
    assert [i for i, _ in matches] == [1, 2]
    assert np.allclose([score for _, score in matches], [1.0, 0.8])


def test_top_matches_with_fewer_paragraphs_than_k():
    vectors = np.array([[1.0, 0.0]], dtype=np.float32)
    assert top_matches(np.array([1.0, 0.0], dtype=np.float32), vectors, k=3) == [(0, 1.0)]


def test_label_shows_page_and_paragraph():
    assert label({"page": 259, "n": 4, "text": "a"}) == "259.4"


def test_matrix_table_has_a_row_and_column_per_paragraph():
    lines = matrix_table(["4.0", "27.1"], np.array([[1.0, 0.25], [0.25, 1.0]])).splitlines()
    assert lines[0].split() == ["4.0", "27.1"]
    assert lines[1].split() == ["4.0", "1.00", "0.25"]
    assert lines[2].split() == ["27.1", "0.25", "1.00"]
