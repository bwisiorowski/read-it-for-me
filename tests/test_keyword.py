import math

import numpy as np
import pytest

from rag import keyword
from rag.keyword import BM25, normalize_for_search, tokenize


@pytest.mark.parametrize("text, expected", [
    ("“Who is it?” he asked. ‘Fekla’s here.’", "\"who is it?\" he asked. 'fekla's here.'"),
    ("I shall come here to-morrow, good-afternoon!", "i shall come here tomorrow, goodafternoon!"),
    ("still more tremulously. . . . I could", "still more tremulously i could"),
    ("Wait... and…then", "wait and then"),
    ("him—and then", "him—and then"),  # a dash between words isn't a hyphen
    ("Książka o tym nie mówi.\nŻółw", "książka o tym nie mówi. żółw"),
])
def test_normalize_for_search(text, expected):
    assert normalize_for_search(text) == expected


def test_tokenize_splits_on_non_letters_and_drops_stop_words():
    assert tokenize("The narrator and the girl, to-morrow at ten o’clock!") == [
        "narrator", "girl", "tomorrow", "ten", "o", "clock"]
    assert tokenize("Graham’s first name") == ["graham", "first", "name"]
    assert tokenize("Dlaczego Graham nie może spać?") == ["dlaczego", "graham", "nie", "może", "spać"]
    assert tokenize("It was the one in 1914") == ["one", "1914"]


DOCS = ["whale ship", "ship sea", "ship sea storm", "ship harbour"]


def test_idf_is_low_for_a_word_in_every_document():
    bm25 = BM25(DOCS)
    assert math.isclose(bm25.idf["ship"], math.log(1 + 0.5 / 4.5))  # ln(1 + (N - df + 0.5) / (df + 0.5)), df = N = 4
    assert math.isclose(bm25.idf["whale"], math.log(1 + 3.5 / 1.5))
    assert bm25.idf["ship"] < 0.2 < bm25.idf["whale"]


def test_a_rare_word_outranks_a_frequent_one():
    scores = BM25(DOCS).scores("whale ship")
    assert int(np.argmax(scores)) == 0 and scores[0] > 2 * scores[1:].max()


def test_scores_follow_the_standard_formula():
    bm25 = BM25(DOCS, k1=1.5, b=0.75)
    avgdl = (2 + 2 + 3 + 2) / 4
    expected = bm25.idf["storm"] * 1 * 2.5 / (1 + 1.5 * (1 - 0.75 + 0.75 * 3 / avgdl))
    assert np.allclose(bm25.scores("storm"), [0, 0, expected, 0])


@pytest.mark.parametrize("query", ["unicorn", "the and of", ""])
def test_no_match_scores_zero(query):
    scores = BM25(DOCS).scores(query)
    assert scores.shape == (4,) and not scores.any()


def test_an_empty_corpus_scores_nothing():
    assert BM25([]).scores("whale").shape == (0,)


@pytest.fixture
def stemming(monkeypatch):
    monkeypatch.setattr(keyword, "STEM", True)


def test_stemming_is_off_by_default():
    assert keyword.STEM is False
    assert tokenize("sleeping owners") == ["sleeping", "owners"]


@pytest.mark.parametrize("words, stem", [
    ("sleeping sleeps sleep", "sleep"),
    ("owned owning own", "own"),
    ("owners owner", "owner"),
])
def test_stemming_joins_regular_word_forms(stemming, words, stem):
    assert tokenize(words) == [stem] * len(words.split())


@pytest.mark.xfail(strict=True, reason="Snowball strips suffixes by rule: the irregular 'slept' stays 'slept'")
def test_stemming_joins_slept_with_sleep(stemming):
    assert len(set(tokenize("slept sleeping sleep"))) == 1


@pytest.mark.xfail(strict=True, reason="Snowball keeps 'owner': '-er' is only stripped from longer words")
def test_stemming_joins_owner_with_own(stemming):
    assert len(set(tokenize("owner own"))) == 1


def test_stemming_happens_after_stop_words_are_dropped(stemming):
    assert tokenize("The sleeping is") == ["sleep"]


def test_bm25_matches_other_word_forms_when_stemming(stemming):
    assert BM25(["he could not sleep", "the sea"]).scores("sleeping")[0] > 0
