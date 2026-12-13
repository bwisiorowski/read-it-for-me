import itertools
import time

import psycopg

from rag import llm

RULES = ("Summarize only what the text says. Add nothing you may know about the book from elsewhere: no names, "
         "events or endings the text doesn't give. Write in the language of the text.")
CHUNK_SYSTEM = f"You summarize a passage of a book in 2-3 sentences.\n{RULES}"
CHAPTER_SYSTEM = (
    "You get summaries of a chapter's passages, in order. In one paragraph, retell what happens in the chapter, "
    f"in order, and say how the chapter ends.\n{RULES}"
)
BOOK_SYSTEM = (
    "You get summaries of a book's chapters, in order. Retell the story in order, in one or two sentences for each "
    "chapter summary. Keep track of who each person is: someone the summaries name in different ways is still one "
    "person, so never split one person into two. Always say how the book ends. Make no general statements about the "
    f"book's themes or meaning.\n{RULES}"
)
# a sentence or two for each of Sleeper's 24 chapters needs more room than a paragraph; its chapter summaries
# (about 23,000 characters) still fit the 8192-token context beside it
CHUNK_TOKENS, CHAPTER_TOKENS, BOOK_TOKENS = 300, 600, 1500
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


def summarize(system: str, text: str, max_tokens: int) -> str:
    return llm.generate(text, system=system, temperature=0.0, max_tokens=max_tokens).strip()


def summary(level: str, chapter: str | None, parts: list[dict], text: str) -> dict:
    """A summary of parts (chunk rows or summaries) with their page range."""
    return {"level": level, "chapter": chapter, "first_page": min(p["first_page"] for p in parts),
            "last_page": max(p["last_page"] for p in parts), "text": text}


def summarize_book(book: str, conn: psycopg.Connection, start: str = "chunk") -> dict:
    """Summarize a loaded book's chunks, then each chapter from its chunks' summaries, then the book from the
    chapters'; store them all in place of the book's old summaries, in one transaction: {book, chunks, chapters, seconds}.

    start "chapter" redoes the chapters and the book from the stored chunk summaries; "book" redoes only the book from
    the stored chapter summaries. Kept summaries keep the chat model that wrote them.
    """
    # shortcut: one call per chapter and one for the book; a chapter or book whose summaries outgrow the chat context
    # (Second Night's 30 chunks fit easily) needs another level of grouping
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
            parts = group if start == "chapter" else [
                summary("chunk", chapter, [c], summarize(CHUNK_SYSTEM, c["text"], CHUNK_TOKENS)) for c in group]
            whole = summary("chapter", chapter, parts,
                            summarize(CHAPTER_SYSTEM, "\n\n".join(p["text"] for p in parts), CHAPTER_TOKENS))
            summaries += [*parts, whole]
            chapters.append(whole)
            print(f"  [{n}/{len(groups)}] {chapter}: {len(group)} chunks, {time.perf_counter() - began:.0f} s")
    text = "\n\n".join(f"{c['chapter']}\n{c['text']}" for c in chapters)
    summaries.append(summary("book", None, chapters, summarize(BOOK_SYSTEM, text, BOOK_TOKENS)))
    searched = [s for s in summaries if s["level"] != "chunk"]
    for s, vector in zip(searched, llm.embed([s["text"] for s in searched])):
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
