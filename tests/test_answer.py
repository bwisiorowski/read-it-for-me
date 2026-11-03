import json

import psycopg
import pytest
import requests

import answer as answer_module
import db
import llm
from answer import REFUSALS, SCHEMA, answer, page_name, page_names

EXCERPTS = [
    {"text": "“I have had no sleep—no sleep at all for six nights.”", "pages": [6, 7], "chapter": "CHAPTER I. INSOMNIA",
     "score": 0.7},
    {"text": "“Two hundred and three, as a matter of fact.”", "pages": [33], "chapter": "CHAPTER III. THE AWAKENING",
     "score": 0.6},
]
NAMES = {6: "6", 7: "7", 33: "33"}
CONN = object()
SLEPT = ("He slept two hundred and three years.", [2], "Two hundred and three")


def reply(*sentences, in_book=True):
    """The model's JSON reply, from (text, cites, quote) triples."""
    return json.dumps({"in_book": in_book,
                       "sentences": [{"text": t, "cites": c, "quote": q} for t, c, q in sentences]})


@pytest.fixture
def fake(monkeypatch):
    """Fake retrieve, page names and generate; the test sets calls["reply"]."""
    calls = {}

    def retrieve(question, book, k, conn):
        calls["retrieve"] = (question, book, k, conn)
        return EXCERPTS[:k]

    def generate(prompt, system=None, temperature=0.0, max_tokens=1024, schema=None):
        calls["generate"] = {"prompt": prompt, "system": system, "temperature": temperature, "max_tokens": max_tokens,
                             "schema": schema}
        return calls["reply"]

    monkeypatch.setattr(answer_module, "retrieve", retrieve)
    monkeypatch.setattr(answer_module, "page_names", lambda book: NAMES)
    monkeypatch.setattr(llm, "generate", generate)
    return calls


def ask(fake, model_reply, question="How long does Graham sleep?", k=2):
    fake["reply"] = model_reply
    return answer(question, "when_the_sleeper_wakes", k=k, conn=CONN)


def test_prompt_numbers_the_excerpts_with_chapter_and_pages_then_asks(fake):
    ask(fake, reply(SLEPT))
    prompt = fake["generate"]["prompt"]
    order = [prompt.index(part) for part in ("[1] CHAPTER I. INSOMNIA, pages 6, 7", "no sleep at all for six nights",
                                             "[2] CHAPTER III. THE AWAKENING, page 33", "Two hundred and three",
                                             "Question: How long does Graham sleep?")]
    assert order == sorted(order)
    assert prompt.endswith("Question: How long does Graham sleep?")


def test_generate_gets_the_rules_the_schema_temperature_0_and_1000_tokens(fake):
    ask(fake, reply(SLEPT))
    call = fake["generate"]
    assert (call["temperature"], call["max_tokens"], call["schema"]) == (0.0, 1000, SCHEMA)
    for rule in ("only", "in_book", "cites", "quote", "the exact number is not given", "language of the question"):
        assert rule in call["system"]


def test_the_schema_asks_for_in_book_and_sentences_with_text_cites_and_quote():
    assert SCHEMA["required"] == ["in_book", "sentences"]
    assert SCHEMA["properties"]["sentences"]["items"]["required"] == ["text", "cites", "quote"]


def test_retrieve_gets_the_question_book_k_and_connection(fake):
    ask(fake, reply(SLEPT))
    assert fake["retrieve"] == ("How long does Graham sleep?", "when_the_sleeper_wakes", 2, CONN)


def test_sentences_are_rendered_with_their_citations(fake):
    result = ask(fake, reply(SLEPT, ("Before that he hadn’t slept for six nights.", [1, 2], "no sleep at all")))
    assert result["answer"] == ("He slept two hundred and three years. [2] "
                                "Before that he hadn’t slept for six nights. [1][2]")
    assert (result["refused"], result["problems"]) == (False, [])
    assert result["citations"] == [{"n": 2, "pages": ["33"], "chapter": "CHAPTER III. THE AWAKENING"},
                                   {"n": 1, "pages": ["6", "7"], "chapter": "CHAPTER I. INSOMNIA"}]
    assert [s["quote"] for s in result["sentences"]] == ["Two hundred and three", "no sleep at all"]
    assert set(result["timing"]) == {"retrieve", "generate", "total"}
    assert result["excerpts"] == EXCERPTS  # what [1]..[k] referred to


def test_a_sentence_without_cites_is_a_problem(fake):
    result = ask(fake, reply(SLEPT, ("Nobody knew why.", [], "")))
    assert result["answer"] == "He slept two hundred and three years. [2] Nobody knew why."
    assert result["problems"] == ["sentence without a citation: Nobody knew why."]


def test_a_cite_out_of_range_is_a_problem(fake):
    result = ask(fake, reply(("He slept long.", [2, 5, 0], "Two hundred")))
    assert [c["n"] for c in result["citations"]] == [2]
    assert result["answer"] == "He slept long. [2]"
    assert result["problems"] == ["[5] is not an excerpt number, they run 1-2",
                                  "[0] is not an excerpt number, they run 1-2"]


def test_only_cites_out_of_range_means_no_citation_either(fake):
    assert ask(fake, reply(("He slept long.", [3], "Two hundred")))["problems"] == [
        "[3] is not an excerpt number, they run 1-2", "sentence without a citation: He slept long.",
        "the answer cites no excerpt"]


def test_a_quote_that_isnt_in_its_cited_excerpts_is_a_problem(fake):
    result = ask(fake, reply(("He slept long.", [1], "Two hundred and three")))
    assert result["problems"] == ["quote not found in [1]: Two hundred and three"]


def test_a_quote_in_any_of_its_cited_excerpts_is_found(fake):
    assert ask(fake, reply(("He slept long.", [1, 2], "Two hundred and three")))["problems"] == []


def test_quotes_match_whatever_their_quote_marks_spaces_and_case(fake):
    quote = '"two  hundred AND three,\nas a matter of fact."'
    assert ask(fake, reply(("He slept long.", [2], quote)))["problems"] == []


def test_an_empty_quote_is_a_problem(fake):
    assert ask(fake, reply(("He slept long.", [2], " ")))["problems"] == ["sentence without a quote: He slept long."]


def test_in_book_true_without_sentences_is_a_problem(fake):
    result = ask(fake, reply())
    assert (result["answer"], result["refused"], result["problems"]) == ("", False, ["the answer cites no excerpt"])


@pytest.mark.parametrize("question, sentence", [
    ("How long does Graham sleep?", "The book does not say."),
    ("Jak długo śpi Graham?", "Książka o tym nie mówi."),
    ("Kim jest Ostrog?", "The book does not say."),  # no Polish letters, so it's taken for English
])
def test_in_book_false_is_a_refusal_in_the_question_language(fake, question, sentence):
    result = ask(fake, reply(in_book=False), question=question)
    assert (result["answer"], result["refused"], result["citations"], result["problems"]) == (sentence, True, [], [])
    assert sentence in REFUSALS.values()


def test_a_refusal_ignores_any_sentences(fake):
    result = ask(fake, reply(SLEPT, in_book=False))
    assert (result["answer"], result["refused"], result["citations"]) == ("The book does not say.", True, [])


@pytest.mark.parametrize("model_reply", [
    "He slept two hundred and three years [2].",
    '{"in_book": true, "sentences": [{"text": "He slept long.", "cites": [2]',  # cut off
    '{"in_book": true}',
    '{"in_book": "yes", "sentences": []}',
    '{"in_book": true, "sentences": [{"text": "He slept long.", "cites": ["2"], "quote": "Two hundred"}]}',
    '[]',
])
def test_a_reply_that_isnt_json_of_the_schema_is_a_problem(fake, model_reply):
    result = ask(fake, model_reply)
    assert (result["answer"], result["refused"], result["citations"], result["problems"]) == (
        model_reply, False, [], ["invalid JSON: the reply doesn't match the schema"])


def test_a_polish_question(fake):
    result = ask(fake, reply(("Graham spał dwieście trzy lata.", [2], "Two hundred and three")),
                 question="Jak długo śpi Graham?")
    assert fake["generate"]["prompt"].endswith("Question: Jak długo śpi Graham?")
    assert ([c["n"] for c in result["citations"]], result["refused"], result["problems"]) == ([2], False, [])


def test_answer_opens_one_connection_when_given_none(fake, monkeypatch):
    opened = []

    class FakeConnection:
        def __enter__(self):
            opened.append(self)
            return self

        def __exit__(self, *exc):
            return False

    monkeypatch.setattr(db, "connect", FakeConnection)
    fake["reply"] = reply(("Six nights.", [1], "six nights"))
    answer("Why can’t Graham sleep?", "when_the_sleeper_wakes", k=1)
    assert len(opened) == 1 and fake["retrieve"][3] is opened[0]


@pytest.mark.parametrize("page, expected", [
    ({"page_index": 4, "page_label": "iv", "printed_page": 5}, "iv"),
    ({"page_index": 4, "page_label": "", "printed_page": 5}, "5"),
    ({"page_index": 4, "printed_page": 0}, "0"),
    ({"page_index": 4, "printed_page": None}, "5"),
])
def test_page_name_prefers_label_then_printed_number_then_position(page, expected):
    assert page_name(page) == expected


def test_page_names_of_the_clean_books():
    try:
        white_nights, sleeper = page_names("white_nights"), page_names("when_the_sleeper_wakes")
    except FileNotFoundError:
        pytest.skip("data/clean isn't there")
    assert (white_nights[27], sleeper[33]) == ("28", "33")  # no printed numbers / printed number = index


@pytest.fixture
def services():
    """A real connection with the books loaded, and a reachable Ollama; skips if either is missing."""
    try:
        conn = db.connect()
    except (psycopg.OperationalError, RuntimeError) as e:
        pytest.skip(f"database isn't reachable: {e}")
    try:
        llm.SESSION.get(f"{llm.BASE_URL}/models", timeout=5)
    except requests.RequestException:
        conn.close()
        pytest.skip("Ollama isn't reachable")
    if conn.execute("SELECT count(*) FROM books WHERE name = 'white_nights'").fetchone()[0] == 0:
        conn.close()
        pytest.skip("load the books first: load_book.py chunks2000")
    yield conn
    conn.close()


@pytest.mark.ollama
@pytest.mark.db
def test_a_real_answer_cites_its_page_and_a_missing_fact_is_refused(services):
    result = answer("How old is Nastenka?", "white_nights", conn=services)
    assert (result["refused"], result["problems"]) == (False, [])
    assert any("28" in citation["pages"] for citation in result["citations"])  # “now I am seventeen”, idx 27
    refusal = answer("What is Nastenka’s surname?", "white_nights", conn=services)
    assert (refusal["refused"], refusal["answer"]) == (True, "The book does not say.")
