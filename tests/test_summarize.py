import numpy as np
import pytest

from rag import llm, summarize
from rag.store import load
from rag.summarize import stored_summary, summarize_book

SETTINGS = {"index": "chunks2000", "size": 2000, "overlap": 0, "prefix": False}
LEVELS = {summarize.CHUNK_SYSTEM: "chunk", summarize.CHAPTER_SYSTEM: "chapter", summarize.BOOK_SYSTEM: "book"}


def unit(book, n, chapter, pages):
    return {"book": book, "text": f"{book} text {n}", "pages": pages, "chapter": chapter, "blocks": [[pages[0], n]]}


UNITS = [unit("a_novel", 0, "One", [1]), unit("a_novel", 1, "One", [1, 2]), unit("a_novel", 2, "Two", [3, 4]),
         unit("b_novel", 0, "Only", [7])]


def vector(i):
    row = np.zeros(1024, dtype=np.float32)
    row[i] = 1.0
    return row


@pytest.fixture
def fakes(conn, monkeypatch):
    """The two books' chunks loaded, and generate and embed faked: a summary is "<level: its input>"."""
    calls = {"generate": [], "embed": [], "prefix": ""}

    def generate(prompt, system=None, temperature=0.0, max_tokens=1024):
        calls["generate"].append({"prompt": prompt, "system": system, "temperature": temperature,
                                  "max_tokens": max_tokens})
        return f" {calls['prefix']}<{LEVELS[system]}: {prompt}> "

    def embed(texts):
        calls["embed"].append(list(texts))
        return np.array([vector(i) for i in range(len(texts))])

    load(conn, UNITS, np.array([vector(9)] * len(UNITS)), llm.EMBED_MODEL, SETTINGS)
    monkeypatch.setattr(llm, "generate", generate)
    monkeypatch.setattr(llm, "embed", embed)
    return calls


def rows(conn, book="a_novel"):
    return conn.execute("SELECT s.level, s.chapter, s.first_page, s.last_page, s.text, s.embedding IS NULL, "
                        "s.chat_model FROM summaries s JOIN books b ON b.id = s.book_id WHERE b.name = %s "
                        "ORDER BY s.id", (book,)).fetchall()


ONE = "<chapter: <chunk: a_novel text 0>\n\n<chunk: a_novel text 1>>"
TWO = "<chapter: <chunk: a_novel text 2>>"
BOOK = f"<book: One\n{ONE}\n\nTwo\n{TWO}>"


@pytest.mark.db
def test_chunks_then_chapters_then_the_book_with_their_page_ranges(conn, fakes):
    result = summarize_book("a_novel", conn)
    assert rows(conn) == [
        ("chunk", "One", 1, 1, "<chunk: a_novel text 0>", True, llm.CHAT_MODEL),
        ("chunk", "One", 1, 2, "<chunk: a_novel text 1>", True, llm.CHAT_MODEL),
        ("chapter", "One", 1, 2, ONE, False, llm.CHAT_MODEL),
        ("chunk", "Two", 3, 4, "<chunk: a_novel text 2>", True, llm.CHAT_MODEL),
        ("chapter", "Two", 3, 4, TWO, False, llm.CHAT_MODEL),
        ("book", None, 1, 4, BOOK, False, llm.CHAT_MODEL),
    ]
    assert {key: result[key] for key in ("book", "chunks", "chapters")} == {"book": "a_novel", "chunks": 3,
                                                                           "chapters": 2}
    assert rows(conn, "b_novel") == []  # only the book asked for


@pytest.mark.db
def test_prompts_ask_for_the_text_only_at_temperature_0(conn, fakes):
    summarize_book("a_novel", conn)
    assert {call["temperature"] for call in fakes["generate"]} == {0.0}
    assert "2-3 sentences" in summarize.CHUNK_SYSTEM
    for system in LEVELS:
        for rule in ("only what the text says", "nothing you may know about the book", "language of the text"):
            assert rule in system
    for system in (summarize.CHAPTER_SYSTEM, summarize.BOOK_SYSTEM):
        assert "one paragraph" in system


@pytest.mark.db
def test_only_chapter_and_book_summaries_are_embedded(conn, fakes):
    summarize_book("a_novel", conn)
    assert fakes["embed"] == [[ONE, TWO, BOOK]]
    stored = conn.execute("SELECT embedding FROM summaries WHERE embedding IS NOT NULL ORDER BY id").fetchall()
    assert np.array_equal(np.array([row[0].to_numpy() for row in stored]), np.array([vector(i) for i in range(3)]))


@pytest.mark.db
def test_summarizing_again_replaces_only_that_books_summaries(conn, fakes):
    summarize_book("b_novel", conn)
    summarize_book("a_novel", conn)
    fakes["prefix"] = "new "
    summarize_book("a_novel", conn)
    assert len(rows(conn)) == 6 and all(row[4].startswith("new ") for row in rows(conn))
    assert [r[0] for r in rows(conn, "b_novel")] == ["chunk", "chapter", "book"]


@pytest.mark.db
def test_a_failed_run_keeps_the_old_summaries(conn, fakes, monkeypatch):
    summarize_book("a_novel", conn)
    before = rows(conn)

    def fail(prompt, system=None, temperature=0.0, max_tokens=1024):
        if system == summarize.BOOK_SYSTEM:
            raise llm.LLMError("The answer was cut off at max_tokens=600")
        return "<new>"

    monkeypatch.setattr(llm, "generate", fail)
    with pytest.raises(llm.LLMError):
        summarize_book("a_novel", conn)
    assert rows(conn) == before


@pytest.mark.db
def test_a_book_that_isnt_loaded_is_refused(conn, fakes):
    with pytest.raises(ValueError, match="c_novel isn't in the database"):
        summarize_book("c_novel", conn)


@pytest.mark.db
def test_stored_summary_of_the_book_or_a_chapter(conn, fakes):
    summarize_book("a_novel", conn)
    assert stored_summary("a_novel", None, conn) == {"level": "book", "chapter": None, "first_page": 1,
                                                     "last_page": 4, "text": BOOK}
    assert stored_summary("a_novel", "two", conn)["text"] == TWO  # the title in any case
    with pytest.raises(ValueError, match="no chapter 'Three' in a_novel: One, Two"):
        stored_summary("a_novel", "Three", conn)
    with pytest.raises(ValueError, match="python -m rag summarize b_novel"):
        stored_summary("b_novel", None, conn)
