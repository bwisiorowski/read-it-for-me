import itertools
import math
import time

import psycopg

from rag import llm

RULES = ("Summarize only what the text says. Add nothing you may know about the book from elsewhere: no names, "
         "events or endings the text doesn't give. Write in the language of the text.")
CHUNK_SYSTEM = f"You summarize a passage of a book in 2-3 sentences.\n{RULES}"
CHAPTER_SYSTEM = (
    "You get summaries of a chapter's passages, in order. In at most 6 sentences, retell what happens in the chapter, "
    f"in order, and say how the chapter ends.\n{RULES}"
)
PERSONS = (
    "Keep track of who each person is: someone the summaries name in different ways is still one person, so never "
    "split one person into two. A person may be described before the text names them (e.g. 'a woman' in one chapter, "
    "named in a later one). When later summaries show it is the same person, use the name throughout."
)
OWN_WORDS = 'Write your own sentences: don\'t copy phrases like "The chapter ends with".'
PART_SYSTEM = (
    "You get summaries of consecutive chapters of a book, in order. Retell what happens in them in order, in at most "
    f"2 sentences for each chapter summary given.\n{PERSONS}\n{OWN_WORDS}\n{RULES}"
)
BOOK_SYSTEM = (  # {chapters}: a collection of 10 stories needs 10 sentences, however few parts it's retold in
    "You get retellings of a book's consecutive parts, in order. The book has {chapters} chapters. Retell the whole "
    "story in order, in about {chapters} sentences, about one for each chapter, then one sentence on how the book "
    f"ends. Make no general statements about the book's themes or meaning.\n{PERSONS}\n{OWN_WORDS}\n{RULES}"
)
# every limit is twice the most sentences its prompt allows, at about 40 tokens for a long narrative sentence;
# a part's grows with its chapters and the book's with the book's, so a cut-off means the model wrote past its prompt
SENTENCE_TOKENS = 40
CHUNK_TOKENS = 2 * 3 * SENTENCE_TOKENS  # 2-3 sentences
CHAPTER_TOKENS = 2 * 6 * SENTENCE_TOKENS  # at most 6 sentences
PART_TOKENS_PER_CHAPTER = 2 * 2 * SENTENCE_TOKENS  # at most 2 sentences for each chapter given
BOOK_TOKENS_PER_CHAPTER = 2 * 1 * SENTENCE_TOKENS  # about one sentence for each chapter of the book
BOOK_ENDING_TOKENS = 2 * 1 * SENTENCE_TOKENS  # and one on how the book ends
BOOK_MIN_TOKENS = CHAPTER_TOKENS  # "about" isn't "at most": a short book's retelling may run as long as a chapter's
PART_CHAPTERS = 8  # chapters per part; Sleeper's 24 chapter summaries (31,000 characters) don't fit one prompt
LEVELS = ("chunk", "chapter", "book")
BOOK = "SELECT id FROM books WHERE name = %s"
CHUNKS = "SELECT chapter, pages, text FROM chunks WHERE book_id = %s ORDER BY chunk_index"
BOOK_SUMMARIES = """
SELECT level, chapter, first_page, last_page, text, chat_model FROM summaries WHERE book_id = %s ORDER BY id
"""
INSERT = """
INSERT INTO summaries (book_id, level, chapter, first_page, last_page, text, embedding, chat_model)
VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
"""
STORED = """
SELECT s.level, s.chapter, s.first_page, s.last_page, s.text FROM summaries s JOIN books b ON b.id = s.book_id
WHERE b.name = %s AND s.level <> 'chunk' ORDER BY s.id
"""


def summarize(system: str, text: str, max_tokens: int, what: str) -> str:
    """One summary; a failure, such as an answer cut off at max_tokens, names what was being summarized."""
    try:
        return llm.generate(text, system=system, temperature=0.0, max_tokens=max_tokens).strip()
    except llm.LLMError as e:
        raise llm.LLMError(f"{what}: {e}") from e


def summary(level: str, chapter: str | None, parts: list[dict], text: str) -> dict:
    """A summary of parts (chunk rows or summaries) with their page range."""
    return {"level": level, "chapter": chapter, "first_page": min(p["first_page"] for p in parts),
            "last_page": max(p["last_page"] for p in parts), "text": text}


def part_prompt(chapters: list[dict]) -> str:
    return "\n\n".join(f"{c['chapter']}\n{c['text']}" for c in chapters)


def fits(part: list[dict]) -> bool:
    """Whether a part's prompt and its max_tokens fit the chat context, as generate() checks."""
    budget = (llm.CHAT_CONTEXT - PART_TOKENS_PER_CHAPTER * len(part)) * llm.CHARS_PER_TOKEN - len(PART_SYSTEM)
    return len(part_prompt(part)) <= budget


def parts_of(chapters: list[dict]) -> list[list[dict]]:
    """The chapter summaries in consecutive parts of about PART_CHAPTERS, more and smaller parts when one won't fit."""
    count = max(1, math.ceil(len(chapters) / PART_CHAPTERS))
    while True:
        size = math.ceil(len(chapters) / count)
        parts = [chapters[i:i + size] for i in range(0, len(chapters), size)]
        if size == 1 or all(fits(part) for part in parts):
            return parts
        count += 1


def embedded_text(chapter: dict, n: int, count: int) -> str:
    """What a chapter summary is embedded as: its place in the book first, so "the end" can find the last chapter."""
    return f"Chapter {n} of {count}{' (the last chapter)' if n == count else ''}\n{chapter['text']}"


def summarize_book(book: str, conn: psycopg.Connection, start: str = "chunk") -> dict:
    """Summarize a loaded book's chunks, then each chapter from its chunks' summaries, then parts of about 8 chapters
    from theirs, then the book from the parts'; store all but the parts in place of the book's old summaries, in one
    transaction: {book, chunks, chapters, seconds}.

    start "chapter" redoes the chapters and the book from the stored chunk summaries; "book" redoes the parts and the
    book from the stored chapter summaries. Kept summaries keep the chat model that wrote them.
    """
    # shortcut: one call per chapter, and the book from part retellings; a chapter whose chunk summaries outgrow the
    # chat context (Second Night's 30 fit easily), or a book with dozens of parts, needs another level of grouping
    if start not in LEVELS:
        raise ValueError(f"start level {start!r}: use one of {', '.join(LEVELS)}")
    began = time.perf_counter()
    row = conn.execute(BOOK, (book,)).fetchone()
    if row is None:
        raise ValueError(f"{book} isn't in the database: ingest its PDF with python -m rag ingest")
    book_id = row[0]
    if start == "chunk":
        units = [{"chapter": chapter, "first_page": min(pages), "last_page": max(pages), "text": text}
                 for chapter, pages, text in conn.execute(CHUNKS, (book_id,)).fetchall()]
    else:
        stored = [dict(zip(("level", "chapter", "first_page", "last_page", "text", "chat_model"), row))
                  for row in conn.execute(BOOK_SUMMARIES, (book_id,)).fetchall()]
        units = [s for s in stored if s["level"] == "chunk"]
        if not units:
            raise ValueError(f"{book} has no stored summaries to start from: run python -m rag summarize {book} first")
    if start == "book":
        summaries = [s for s in stored if s["level"] != "book"]
        chapters = [s for s in summaries if s["level"] == "chapter"]
    else:
        groups = [(chapter, list(group)) for chapter, group in itertools.groupby(units, key=lambda u: u["chapter"])]
        summaries, chapters = [], []
        for n, (chapter, group) in enumerate(groups, 1):
            pieces = group if start == "chapter" else [
                summary("chunk", chapter, [c], summarize(
                    CHUNK_SYSTEM, c["text"], CHUNK_TOKENS,
                    f"chunk summary of {book}, chapter {chapter!r}, page_index {c['first_page']}-{c['last_page']}"))
                for c in group]
            whole = summary("chapter", chapter, pieces, summarize(
                CHAPTER_SYSTEM, "\n\n".join(p["text"] for p in pieces), CHAPTER_TOKENS,
                f"chapter summary of {book}, chapter {chapter!r}"))
            summaries += [*pieces, whole]
            chapters.append(whole)
            print(f"  [{n}/{len(groups)}] {chapter}: {len(group)} chunks, {time.perf_counter() - began:.0f} s")
    retellings = []  # a step only: neither stored nor embedded
    parts = parts_of(chapters)
    for n, part in enumerate(parts, 1):
        span = f"chapters {part[0]['chapter']!r} to {part[-1]['chapter']!r}"
        retellings.append(summarize(PART_SYSTEM, part_prompt(part), PART_TOKENS_PER_CHAPTER * len(part),
                                    f"part summary of {book}, {span}"))
        print(f"  part {n}/{len(parts)}: {span}")
    book_tokens = max(BOOK_MIN_TOKENS, BOOK_TOKENS_PER_CHAPTER * len(chapters) + BOOK_ENDING_TOKENS)
    whole = summary("book", None, chapters, summarize(  # generate() checks that prompt and limit fit the context
        BOOK_SYSTEM.format(chapters=len(chapters)), "\n\n".join(retellings), book_tokens, f"book summary of {book}"))
    summaries.append(whole)
    texts = [embedded_text(c, n, len(chapters)) for n, c in enumerate(chapters, 1)] + [whole["text"]]
    for s, vector in zip([*chapters, whole], llm.embed(texts)):
        s["embedding"] = vector
    with conn.transaction():  # every model call is done: a failure above kept the old summaries
        conn.execute("DELETE FROM summaries WHERE book_id = %s", (book_id,))
        with conn.cursor() as cur:
            cur.executemany(INSERT, [(book_id, s["level"], s["chapter"], s["first_page"], s["last_page"], s["text"],
                                      s.get("embedding"), s.get("chat_model") or llm.CHAT_MODEL) for s in summaries])
    return {"book": book, "chunks": sum(s["level"] == "chunk" for s in summaries), "chapters": len(chapters),
            "seconds": time.perf_counter() - began}


def stored_summary(book: str, chapter: str | None, conn: psycopg.Connection) -> dict:
    """A book's stored summary, or one chapter's, the title matched in any case: {level, chapter, pages, text}."""
    rows = [dict(zip(("level", "chapter", "first_page", "last_page", "text"), row))
            for row in conn.execute(STORED, (book,)).fetchall()]
    if not rows:
        raise ValueError(f"{book} has no summaries: make them with python -m rag summarize {book}")
    if chapter is None:
        return next(row for row in rows if row["level"] == "book")
    found = [row for row in rows if row["level"] == "chapter" and (row["chapter"] or "").lower() == chapter.lower()]
    if not found:
        titles = ", ".join(row["chapter"] for row in rows if row["level"] == "chapter" and row["chapter"])
        raise ValueError(f"no chapter {chapter!r} in {book}: {titles}")
    return found[0]
