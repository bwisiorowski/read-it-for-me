import psycopg
import pytest
import requests

from rag import answer as answer_module
from rag import db, llm
from rag.answer import NOT_IN_BOOK, REFUSALS, answer, page_name, page_names
from rag.chunk import DEFAULT_SIZE

EXCERPTS = [
    {"text": "“I have had no sleep—no sleep at all for six nights.”", "pages": [6, 7], "chapter": "CHAPTER I. INSOMNIA",
     "score": 0.7},
    {"text": "“Two hundred and three, as a matter of fact.”", "pages": [33], "chapter": "CHAPTER III. THE AWAKENING",
     "score": 0.6},
]
NAMES = {6: "6", 7: "7", 33: "33"}
CONN = object()


@pytest.fixture
def fake(monkeypatch):
    """Fake retrieve, page names and generate; the test sets calls["reply"]."""
    calls = {}

    def retrieve(question, book, k, conn, mode="vector", use_summaries=False):
        calls["use_summaries"] = use_summaries
        calls["retrieve"] = (question, book, k, conn)
        calls["mode"] = mode
        return EXCERPTS[:k]

    def generate(prompt, system=None, temperature=0.0, max_tokens=1024):
        calls["generate"] = {"prompt": prompt, "system": system, "temperature": temperature, "max_tokens": max_tokens}
        return calls["reply"]

    monkeypatch.setattr(answer_module, "retrieve", retrieve)
    monkeypatch.setattr(answer_module, "page_names", lambda book: NAMES)
    monkeypatch.setattr(llm, "generate", generate)
    return calls


def ask(fake, reply, question="How long does Graham sleep?", k=2):
    fake["reply"] = reply
    return answer(question, "when_the_sleeper_wakes", k=k, conn=CONN)


def test_prompt_numbers_the_excerpts_with_chapter_and_pages_then_asks(fake):
    ask(fake, "He slept two hundred and three years [2].")
    prompt = fake["generate"]["prompt"]
    order = [prompt.index(part) for part in ("[1] CHAPTER I. INSOMNIA, pages 6, 7", "no sleep at all for six nights",
                                             "[2] CHAPTER III. THE AWAKENING, page 33", "Two hundred and three",
                                             "Question: How long does Graham sleep?")]
    assert order == sorted(order)
    assert prompt.endswith("Question: How long does Graham sleep?")


def test_generate_gets_the_rules_temperature_0_and_600_tokens(fake):
    ask(fake, "He slept two hundred and three years [2].")
    call = fake["generate"]
    assert (call["temperature"], call["max_tokens"]) == (0.0, 600)
    rules = ("only", "She read it twice [2][5].", f"exactly {NOT_IN_BOOK}", "the exact number is not given",
             "language of the question")
    for rule in rules:
        assert rule in call["system"]


def test_retrieve_gets_the_question_book_k_and_connection(fake):
    ask(fake, "He slept two hundred and three years [2].")
    assert fake["retrieve"] == ("How long does Graham sleep?", "when_the_sleeper_wakes", 2, CONN)
    assert (fake["mode"], fake["use_summaries"]) == ("vector", False)


def test_the_retrieval_mode_goes_to_retrieve(fake):
    fake["reply"] = "He slept two hundred and three years [2]."
    answer("How long does Graham sleep?", "when_the_sleeper_wakes", k=2, conn=CONN, mode="hybrid")
    assert fake["mode"] == "hybrid"


def test_use_summaries_goes_to_retrieve(fake):
    fake["reply"] = "He slept two hundred and three years [2]."
    answer("How long does Graham sleep?", "when_the_sleeper_wakes", k=2, conn=CONN, use_summaries=True)
    assert fake["use_summaries"] is True


SUMMARIES = [
    {"text": "Graham cannot sleep and talks to Isbister.", "pages": [6, 7], "chapter": "CHAPTER I. INSOMNIA",
     "score": 0.8, "summary": "chapter"},
    {"text": "A man sleeps for two centuries.", "pages": list(range(6, 34)), "chapter": None, "score": 0.7,
     "summary": "book"},
]


def test_a_summary_excerpt_is_labeled_and_cited_with_its_page_range(fake, monkeypatch):
    monkeypatch.setattr(answer_module, "retrieve", lambda question, book, k, conn, mode, use_summaries: SUMMARIES)
    monkeypatch.setattr(answer_module, "page_names", lambda book: {i: str(i + 1) for i in range(40)})
    result = ask(fake, "He couldn't sleep [1]. He slept two centuries [2].")
    prompt = fake["generate"]["prompt"]
    assert "[1] Summary of CHAPTER I. INSOMNIA, pages 7-8\nGraham cannot sleep" in prompt
    assert "[2] Summary of the book, pages 7-34\nA man sleeps" in prompt
    assert result["citations"] == [
        {"n": 1, "pages": ["7", "8"], "chapter": "CHAPTER I. INSOMNIA", "summary": "chapter"},
        {"n": 2, "pages": ["7", "34"], "chapter": None, "summary": "book"},
    ]
    assert result["problems"] == []


def test_summaries_after_8_full_chunks_are_numbered_9_and_10_and_the_prompt_still_fits(fake, monkeypatch):
    chunk = {"text": "x" * DEFAULT_SIZE, "pages": [6, 7], "chapter": "CHAPTER I. INSOMNIA", "score": 0.5}
    # longer than a chapter summary's 480-token limit or Sleeper's 560-token book limit allows
    summaries = [{**SUMMARIES[0], "text": "y" * 3000}, {**SUMMARIES[1], "text": "z" * 3000}]
    monkeypatch.setattr(answer_module, "retrieve",
                        lambda question, book, k, conn, mode, use_summaries: [chunk] * k + summaries)
    monkeypatch.setattr(answer_module, "page_names", lambda book: {i: str(i + 1) for i in range(40)})
    fake["reply"] = "He slept two centuries [10]."
    result = answer("How long does Graham sleep?", "when_the_sleeper_wakes", k=8, conn=CONN, use_summaries=True)
    call = fake["generate"]
    assert "[9] Summary of CHAPTER I. INSOMNIA, pages 7-8\n" in call["prompt"]
    assert "[10] Summary of the book, pages 7-34\n" in call["prompt"]
    assert len(call["prompt"]) + len(call["system"]) <= (llm.CHAT_CONTEXT - call["max_tokens"]) * llm.CHARS_PER_TOKEN
    assert (result["citations"][0]["n"], result["problems"]) == (10, [])


def test_a_one_page_summary_is_cited_with_one_page(fake, monkeypatch):
    one_page = [{**SUMMARIES[0], "pages": [6]}]
    monkeypatch.setattr(answer_module, "retrieve", lambda question, book, k, conn, mode, use_summaries: one_page)
    result = ask(fake, "He couldn't sleep [1].")
    assert "[1] Summary of CHAPTER I. INSOMNIA, page 6\n" in fake["generate"]["prompt"]
    assert result["citations"][0]["pages"] == ["6"]


def test_citations_map_to_page_names_and_chapters_in_order_of_first_use(fake):
    reply = "He slept two hundred and three years [2]. It came after six nights without sleep [1][2]."
    result = ask(fake, reply)
    assert result["citations"] == [{"n": 2, "pages": ["33"], "chapter": "CHAPTER III. THE AWAKENING"},
                                   {"n": 1, "pages": ["6", "7"], "chapter": "CHAPTER I. INSOMNIA"}]
    assert (result["answer"], result["refused"], result["problems"]) == (reply, False, [])
    assert set(result["timing"]) == {"retrieve", "generate", "total"}
    assert result["excerpts"] == EXCERPTS  # what [1]..[k] referred to


def test_every_sentence_without_a_citation_is_a_problem(fake):
    result = ask(fake, "He slept two hundred and three years [2]. Nobody knew why. “Was it a trance?” he asked!")
    assert result["problems"] == ["sentence without a citation: Nobody knew why.",
                                  "sentence without a citation: “Was it a trance?” he asked!"]


@pytest.mark.parametrize("reply", [
    "He slept long. [2] Then he woke [1].",  # a citation after the full stop belongs to the sentence before it
    "Mr. Isbister found him [1].",  # Mr. doesn't end a sentence
    "Graham asked if his cousin E. Warming had been wired [1].",  # nor does an initial
    "He slept:\n- six nights awake [1]\n- then two centuries [2]",
])
def test_sentences_that_are_cited(fake, reply):
    assert ask(fake, reply)["problems"] == []


def test_several_numbers_in_one_bracket(fake):
    assert [c["n"] for c in ask(fake, "Both say so [1, 2].")["citations"]] == [1, 2]


def test_a_number_out_of_range_is_a_problem(fake):
    result = ask(fake, "He slept long [2][5][0].")
    assert [c["n"] for c in result["citations"]] == [2]
    assert result["problems"] == ["[5] is not an excerpt number, they run 1-2",
                                  "[0] is not an excerpt number, they run 1-2"]


def test_an_answer_without_citations_is_a_problem(fake):
    result = ask(fake, "He slept two hundred and three years.")
    assert (result["citations"], result["problems"]) == (
        [], ["sentence without a citation: He slept two hundred and three years.", "the answer cites no excerpt"])


def test_only_out_of_range_numbers_means_no_citation_either(fake):
    assert ask(fake, "He slept long [3].")["problems"] == ["[3] is not an excerpt number, they run 1-2",
                                                           "the answer cites no excerpt"]


@pytest.mark.parametrize("reply", [NOT_IN_BOOK, f"  {NOT_IN_BOOK}.\n"])
def test_not_in_book_becomes_the_refusal_sentence(fake, reply):
    result = ask(fake, reply)
    assert (result["answer"], result["refused"], result["citations"], result["problems"]) == (
        "The book does not say.", True, [], [])


@pytest.mark.parametrize("question, sentence", [
    ("Jak długo śpi Graham?", "Książka o tym nie mówi."),
    ("Dlaczego Graham nie może spać?", "Książka o tym nie mówi."),
    ("Kim jest Ostrog?", "The book does not say."),  # no Polish letters, so it's taken for English
])
def test_the_refusal_comes_in_the_question_language(fake, question, sentence):
    assert ask(fake, NOT_IN_BOOK, question=question)["answer"] == sentence
    assert sentence in REFUSALS.values()


def test_an_answer_with_not_in_book_anywhere_is_a_refusal(fake):
    reply = (f"They first agree to meet when she begins her story [1]. However, the time is not mentioned in the "
             f"given excerpts. Therefore, the answer is {NOT_IN_BOOK}.")  # run 1, question 3
    result = ask(fake, reply)
    assert (result["answer"], result["refused"], result["citations"], result["problems"]) == (
        "The book does not say.", True, [], [])


def test_a_polish_question(fake):
    result = ask(fake, "Graham spał dwieście trzy lata [2].", question="Jak długo śpi Graham?")
    assert fake["generate"]["prompt"].endswith("Question: Jak długo śpi Graham?")
    assert "language of the question" in fake["generate"]["system"]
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
    fake["reply"] = "Six nights [1]."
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
        pytest.skip("ingest the books first: python -m rag ingest data/pdfs/white_nights.pdf")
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
