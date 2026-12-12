import itertools
import time

import psycopg

from rag import llm

RULES = ("Summarize only what the text says. Add nothing you may know about the book from elsewhere: no names, "
         "events or endings the text doesn't give. Write in the language of the text.")
CHUNK_SYSTEM = f"You summarize a passage of a book in 2-3 sentences.\n{RULES}"
CHAPTER_SYSTEM = f"You get summaries of a chapter's passages, in order. Summarize the chapter in one paragraph.\n{RULES}"
BOOK_SYSTEM = f"You get summaries of a book's chapters, in order. Summarize the book in one paragraph.\n{RULES}"
CHUNK_TOKENS, PARAGRAPH_TOKENS = 300, 600  # room for 2-3 sentences, and for a paragraph
BOOK = "SELECT id FROM books WHERE name = %s"
CHUNKS = "SELECT chapter, pages, text FROM chunks WHERE book_id = %s ORDER BY chunk_index"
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


def summarize_book(book: str, conn: psycopg.Connection) -> dict:
    """Summarize a loaded book's chunks, then each chapter from its chunks' summaries, then the book from the
    chapters'; store them all in place of the book's old summaries, in one transaction: {book, chunks, chapters, seconds}.
    """
    # shortcut: one call per chapter and one for the book; a chapter or book whose summaries outgrow the chat context
    # (Second Night's 30 chunks fit easily) needs another level of grouping
    start = time.perf_counter()
    row = conn.execute(BOOK, (book,)).fetchone()
    if row is None:
        raise ValueError(f"{book} isn't in the database: ingest its PDF with python -m rag ingest")
    book_id = row[0]
    chunks = [{"chapter": chapter, "first_page": min(pages), "last_page": max(pages), "text": text}
              for chapter, pages, text in conn.execute(CHUNKS, (book_id,)).fetchall()]
    groups = [(chapter, list(group)) for chapter, group in itertools.groupby(chunks, key=lambda c: c["chapter"])]
    summaries, chapters = [], []
    for n, (chapter, group) in enumerate(groups, 1):
        parts = [summary("chunk", chapter, [c], summarize(CHUNK_SYSTEM, c["text"], CHUNK_TOKENS)) for c in group]
        whole = summary("chapter", chapter, parts,
                        summarize(CHAPTER_SYSTEM, "\n\n".join(p["text"] for p in parts), PARAGRAPH_TOKENS))
        summaries += [*parts, whole]
        chapters.append(whole)
        print(f"  [{n}/{len(groups)}] {chapter}: {len(group)} chunks, {time.perf_counter() - start:.0f} s")
    text = "\n\n".join(f"{c['chapter']}\n{c['text']}" for c in chapters)
    summaries.append(summary("book", None, chapters, summarize(BOOK_SYSTEM, text, PARAGRAPH_TOKENS)))
    searched = [s for s in summaries if s["level"] != "chunk"]
    for s, vector in zip(searched, llm.embed([s["text"] for s in searched])):
        s["embedding"] = vector
    with conn.transaction():  # every model call is done: a failure above kept the old summaries
        conn.execute("DELETE FROM summaries WHERE book_id = %s", (book_id,))
        with conn.cursor() as cur:
            cur.executemany(INSERT, [(book_id, s["level"], s["chapter"], s["first_page"], s["last_page"], s["text"],
                                      s.get("embedding"), llm.CHAT_MODEL) for s in summaries])
    return {"book": book, "chunks": len(chunks), "chapters": len(chapters), "seconds": time.perf_counter() - start}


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
