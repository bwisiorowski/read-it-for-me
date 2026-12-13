import re

import numpy as np
import pytest

from rag import llm, summarize
from rag.store import load
from rag.summarize import parts_of, stored_summary, summarize_book

SETTINGS = {"index": "chunks2000", "size": 2000, "overlap": 0, "prefix": False}
LEVELS = {summarize.CHUNK_SYSTEM: "chunk", summarize.CHAPTER_SYSTEM: "chapter", summarize.PART_SYSTEM: "part"}
BOOK_SYSTEM = re.compile(re.escape(summarize.BOOK_SYSTEM).replace(re.escape("{chapters}"), r"\d+"))


def level(system):
    """The step a system prompt is for; the book's names its number of chapters."""
    return "book" if BOOK_SYSTEM.fullmatch(system) else LEVELS[system]


def unit(book, n, chapter, pages):
    return {"book": book, "text": f"{book} text {n}", "pages": pages, "chapter": chapter, "blocks": [[pages[0], n]]}


UNITS = [unit("a_novel", 0, "One", [1]), unit("a_novel", 1, "One", [1, 2]), unit("a_novel", 2, "Two", [3, 4]),
         unit("b_novel", 0, "Only", [7])]


def vector(i):
    row = np.zeros(1024, dtype=np.float32)
    row[i] = 1.0
    return row


def fits(prompt, system, max_tokens):
    """What llm.generate() checks before it sends a prompt."""
    return len(prompt) + len(system) <= (llm.CHAT_CONTEXT - max_tokens) * llm.CHARS_PER_TOKEN


@pytest.fixture
def fakes(conn, monkeypatch):
    """The two books' chunks loaded, and generate and embed faked: a summary is "<level: its input>"."""
    calls = {"generate": [], "embed": [], "prefix": ""}

    def generate(prompt, system=None, temperature=0.0, max_tokens=1024):
        assert fits(prompt, system, max_tokens)
        calls["generate"].append({"prompt": prompt, "system": system, "temperature": temperature,
                                  "max_tokens": max_tokens})
        return f" {calls['prefix']}<{level(system)}: {prompt}> "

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
PART = f"<part: One\n{ONE}\n\nTwo\n{TWO}>"
BOOK = f"<book: {PART}>"


@pytest.mark.db
def test_chunks_then_chapters_then_the_book_with_their_page_ranges(conn, fakes):
    result = summarize_book("a_novel", conn)
    assert rows(conn) == [
        ("chunk", "One", 1, 1, "<chunk: a_novel text 0>", True, llm.CHAT_MODEL),
        ("chunk", "One", 1, 2, "<chunk: a_novel text 1>", True, llm.CHAT_MODEL),
        ("chapter", "One", 1, 2, ONE, False, llm.CHAT_MODEL),
        ("chunk", "Two", 3, 4, "<chunk: a_novel text 2>", True, llm.CHAT_MODEL),
        ("chapter", "Two", 3, 4, TWO, False, llm.CHAT_MODEL),
        ("book", None, 1, 4, BOOK, False, llm.CHAT_MODEL),  # the part retelling is only a step: not stored
    ]
    assert {key: result[key] for key in ("book", "chunks", "chapters")} == {"book": "a_novel", "chunks": 3,
                                                                           "chapters": 2}
    assert rows(conn, "b_novel") == []  # only the book asked for


@pytest.mark.db
def test_prompts_ask_for_the_text_only_at_temperature_0(conn, fakes):
    summarize_book("a_novel", conn)
    assert {call["temperature"] for call in fakes["generate"]} == {0.0}
    assert "2-3 sentences" in summarize.CHUNK_SYSTEM
    for system in [*LEVELS, summarize.BOOK_SYSTEM]:
        for rule in ("only what the text says", "nothing you may know about the book", "language of the text"):
            assert rule in system
    for rule in ("In at most 6 sentences", "what happens in the chapter, in order", "say how the chapter ends"):
        assert rule in summarize.CHAPTER_SYSTEM
    assert "in at most 2 sentences for each chapter summary given" in summarize.PART_SYSTEM
    for rule in ("The book has {chapters} chapters. Retell the whole story in order, in about {chapters} sentences, "
                 "about one for each chapter", "then one sentence on how the book ends",
                 "no general statements about the book's themes"):
        assert rule in summarize.BOOK_SYSTEM
    for system in (summarize.PART_SYSTEM, summarize.BOOK_SYSTEM):
        for rule in ("never split one person into two",
                     "A person may be described before the text names them (e.g. 'a woman' in one chapter, named "
                     "in a later one). When later summaries show it is the same person, use the name throughout.",
                     "Write your own sentences", '"The chapter ends with"'):
            assert rule in system
    tokens = {level(call["system"]): call["max_tokens"] for call in fakes["generate"]}  # 2 chapters, 1 part
    assert tokens == {"chunk": summarize.CHUNK_TOKENS, "chapter": summarize.CHAPTER_TOKENS,
                      "part": 2 * summarize.PART_TOKENS_PER_CHAPTER,
                      "book": summarize.BOOK_MIN_TOKENS}  # 2 chapters ask for less than the minimum


def test_each_limit_is_twice_the_most_sentences_its_prompt_allows():
    sentence = summarize.SENTENCE_TOKENS
    assert summarize.CHUNK_TOKENS == 2 * 3 * sentence  # 2-3 sentences
    assert summarize.CHAPTER_TOKENS == 2 * 6 * sentence  # at most 6
    assert summarize.PART_TOKENS_PER_CHAPTER == 2 * 2 * sentence  # at most 2 per chapter given
    assert summarize.BOOK_TOKENS_PER_CHAPTER == 2 * 1 * sentence  # about one per chapter of the book
    assert summarize.BOOK_ENDING_TOKENS == 2 * 1 * sentence  # and one on how the book ends
    assert summarize.BOOK_MIN_TOKENS == 2 * 6 * sentence  # a short book's retelling may run as long as a chapter's


@pytest.mark.db
@pytest.mark.parametrize("count", [10, 24])  # The King in Yellow's 10 stories in 2 parts, Sleeper's 24 chapters in 3
def test_the_book_asks_for_about_one_sentence_per_chapter_and_gets_twice_the_tokens(conn, fakes, count):
    units = [unit("c_novel", n, f"Chapter {n + 1}", [n]) for n in range(count)]
    load(conn, units, np.array([vector(9)] * len(units)), llm.EMBED_MODEL, SETTINGS)
    summarize_book("c_novel", conn)  # the fake generate checks that each prompt fits the context with its max_tokens
    [book] = [call for call in fakes["generate"] if level(call["system"]) == "book"]
    assert (f"The book has {count} chapters. Retell the whole story in order, in about {count} sentences, about one "
            "for each chapter, then one sentence on how the book ends.") in book["system"]
    assert book["max_tokens"] == 2 * (count + 1) * summarize.SENTENCE_TOKENS


@pytest.mark.db
@pytest.mark.parametrize("step, where", [
    ("chunk", "chunk summary of a_novel, chapter 'One', page_index 1-1"),
    ("chapter", "chapter summary of a_novel, chapter 'One'"),
    ("part", "part summary of a_novel, chapters 'One' to 'Two'"),
    ("book", "book summary of a_novel"),
])
def test_a_summary_cut_off_at_its_limit_names_the_step_book_and_chapters(conn, fakes, monkeypatch, step, where):
    def generate(prompt, system=None, temperature=0.0, max_tokens=1024):
        if level(system) == step:
            raise llm.LLMError(f"The answer was cut off at max_tokens={max_tokens}: raise it or ask for a shorter answer")
        return "<summary>"

    monkeypatch.setattr(llm, "generate", generate)
    with pytest.raises(llm.LLMError, match=re.escape(f"{where}: The answer was cut off at max_tokens=")):
        summarize_book("a_novel", conn)
    assert rows(conn) == []  # nothing stored


@pytest.mark.db
def test_chapter_position_is_embedded_but_not_stored_or_shown(conn, fakes):
    summarize_book("a_novel", conn)
    assert fakes["embed"] == [[f"Chapter 1 of 2\n{ONE}", f"Chapter 2 of 2 (the last chapter)\n{TWO}", BOOK]]
    stored = conn.execute("SELECT embedding FROM summaries WHERE embedding IS NOT NULL ORDER BY id").fetchall()
    assert np.array_equal(np.array([row[0].to_numpy() for row in stored]), np.array([vector(i) for i in range(3)]))
    assert [row[4] for row in rows(conn) if row[0] == "chapter"] == [ONE, TWO]
    assert stored_summary("a_novel", "Two", conn)["text"] == TWO


@pytest.mark.db
def test_a_long_book_is_retold_in_parts_that_each_fit_the_context(conn, fakes, monkeypatch):
    units = [unit("c_novel", n, f"Chapter {n + 1}", [n]) for n in range(24)]
    load(conn, units, np.array([vector(9)] * len(units)), llm.EMBED_MODEL, SETTINGS)
    calls = []

    def generate(prompt, system=None, temperature=0.0, max_tokens=1024):
        assert fits(prompt, system, max_tokens)
        step = level(system)
        reply = prompt + " and then more happened" * 80 if step == "chapter" else f"<{step} {len(calls)}>"
        calls.append((step, prompt, reply))
        return reply

    monkeypatch.setattr(llm, "generate", generate)
    summarize_book("c_novel", conn)
    chapters = [reply for level, _, reply in calls if level == "chapter"]
    assert len("\n\n".join(chapters)) > llm.CHAT_CONTEXT * llm.CHARS_PER_TOKEN  # more than the whole context holds
    parts = [(prompt, reply) for level, prompt, reply in calls if level == "part"]
    assert [re.findall(r"^Chapter \d+$", prompt, re.M) for prompt, _ in parts] == [
        [f"Chapter {n}" for n in range(first, first + 8)] for first in (1, 9, 17)]
    assert [level for level, _, _ in calls][-1:] == ["book"] and [level for level, _, _ in calls].count("book") == 1
    assert calls[-1][1] == "\n\n".join(reply for _, reply in parts)


def test_parts_hold_about_8_consecutive_chapters_and_split_finer_when_they_dont_fit():
    short = [{"chapter": f"Chapter {n}", "text": "x" * 100} for n in range(1, 25)]
    assert [[c["chapter"] for c in part] for part in parts_of(short)] == [
        [f"Chapter {n}" for n in range(first, first + 8)] for first in (1, 9, 17)]
    assert [len(part) for part in parts_of(short[:4])] == [4]
    long = [{"chapter": f"Chapter {n}", "text": "x" * 6000} for n in range(1, 25)]  # 8 of these don't fit
    parts = parts_of(long)
    assert sum(parts, []) == long and len(parts) > 3
    assert all(fits(summarize.part_prompt(part), summarize.PART_SYSTEM,
                    summarize.PART_TOKENS_PER_CHAPTER * len(part)) for part in parts)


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
        if level(system) == "book":
            raise llm.LLMError("The answer was cut off at max_tokens=1500")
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


def levels_called(fakes):
    return [level(call["system"]) for call in fakes["generate"]]


@pytest.mark.db
def test_from_chapter_redoes_chapters_and_book_from_the_stored_chunk_summaries(conn, fakes, monkeypatch):
    summarize_book("a_novel", conn)
    first_model = llm.CHAT_MODEL
    fakes.update(prefix="new ", generate=[], embed=[])
    monkeypatch.setattr(llm, "CHAT_MODEL", "a-newer-model")
    result = summarize_book("a_novel", conn, start="chapter")
    assert levels_called(fakes) == ["chapter", "chapter", "part", "book"]
    assert fakes["generate"][0]["prompt"] == "<chunk: a_novel text 0>\n\n<chunk: a_novel text 1>"  # as stored
    assert [(level, text.startswith("new "), model) for level, _, _, _, text, _, model in rows(conn)] == [
        ("chunk", False, first_model), ("chunk", False, first_model), ("chapter", True, "a-newer-model"),
        ("chunk", False, first_model), ("chapter", True, "a-newer-model"), ("book", True, "a-newer-model")]
    assert [len(texts) for texts in fakes["embed"]] == [3]  # the new chapters and book
    assert {key: result[key] for key in ("book", "chunks", "chapters")} == {"book": "a_novel", "chunks": 3,
                                                                           "chapters": 2}


@pytest.mark.db
def test_from_book_redoes_the_parts_and_the_book_from_the_stored_chapter_summaries(conn, fakes):
    summarize_book("a_novel", conn)
    before = rows(conn)
    fakes.update(prefix="new ", generate=[], embed=[])
    summarize_book("a_novel", conn, start="book")
    assert levels_called(fakes) == ["part", "book"]
    assert fakes["generate"][0]["prompt"] == f"One\n{ONE}\n\nTwo\n{TWO}"
    after = rows(conn)
    assert after[:-1] == before[:-1] and after[-1][:4] == before[-1][:4]
    assert after[-1][4] == f"new <book: new {PART}>"


@pytest.mark.db
@pytest.mark.parametrize("start", ["chapter", "book"])
def test_redoing_the_upper_levels_needs_stored_summaries(conn, fakes, start):
    with pytest.raises(ValueError, match="python -m rag summarize a_novel first"):
        summarize_book("a_novel", conn, start=start)
    assert fakes["generate"] == []


def test_an_unknown_start_level_is_refused_before_any_query():
    with pytest.raises(ValueError, match="'paragraph'"):
        summarize_book("a_novel", object(), start="paragraph")
