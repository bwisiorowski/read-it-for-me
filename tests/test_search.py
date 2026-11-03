import pytest

from evaluation.search import evidence_match, first_hit, hit_counts, normalize


def unit(book, text, *pages):
    return {"book": book, "text": text, "pages": list(pages), "chapter": None}


def question(book, pages, evidence, kind="fact"):
    return {"book": book, "type": kind, "question": "?", "answer": "", "pages": pages, "evidence": evidence}


@pytest.mark.parametrize("text, expected", [
    ("“Preparing your double.”", '"preparing your double."'),
    ("Graham’s  first\nname", "graham's first name"),
    ("CHAPTER I.  INSOMNIA", "chapter i. insomnia"),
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


def test_first_hit_is_a_rank_from_one_or_none():
    assert first_hit([1, 5, 7], lambda n: n > 4) == 2
    assert first_hit([1, 2], lambda n: n > 4) is None


def test_hit_counts_by_page_and_evidence():
    results = [{"page": 1, "evidence": 1}, {"page": 2, "evidence": None}, {"page": None, "evidence": None},
               {"page": 5, "evidence": 10}, {"page": None, "evidence": 5}, {"page": 3, "evidence": 8}]
    counts = hit_counts(results)
    assert [counts["page", k] for k in (1, 3, 10)] == [1, 3, 4]
    assert [counts["evidence", k] for k in (1, 3, 5, 8, 10)] == [1, 1, 2, 3, 4]
