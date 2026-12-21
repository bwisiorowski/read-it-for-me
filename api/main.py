import psycopg
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from rag import db
from rag.answer import page_names
from rag.llm import LLMError
from rag.summarize import STORED

BOOKS = """
SELECT name, title, (SELECT count(*) FROM chunks c WHERE c.book_id = b.id),
    EXISTS (SELECT 1 FROM summaries s WHERE s.book_id = b.id AND s.level = 'book')
FROM books b ORDER BY title
"""

app = FastAPI(title="read-it-for-me")


class Book(BaseModel):
    name: str
    title: str
    chunks: int
    summarized: bool


class Summary(BaseModel):
    chapter: str | None  # None for the book, and for pages before the first chapter
    first_page: str  # page names, as citations show them
    last_page: str
    text: str


class Summaries(BaseModel):
    book: Summary
    chapters: list[Summary]


def connection():
    with db.connect() as conn:
        yield conn


@app.get("/api/books")
def books(conn: psycopg.Connection = Depends(connection)) -> list[Book]:
    return [Book(name=name, title=title, chunks=chunks, summarized=summarized)
            for name, title, chunks, summarized in conn.execute(BOOKS)]


@app.get("/api/books/{book}/summaries")
def summaries(book: str, conn: psycopg.Connection = Depends(connection)) -> Summaries:
    rows = conn.execute(STORED, (book,)).fetchall()
    if not rows:
        known = conn.execute("SELECT 1 FROM books WHERE name = %s", (book,)).fetchone()
        raise HTTPException(404, f"{book} has no summaries yet" if known else f"{book} isn't in the database")
    names = page_names(book)
    *chapters, whole = [Summary(chapter=chapter, first_page=names[first], last_page=names[last], text=text)
                        for _, chapter, first, last, text in rows]  # the book's summary is stored last
    return Summaries(book=whole, chapters=chapters)


# {"detail": message}, as in FastAPI's own errors
@app.exception_handler(psycopg.OperationalError)
def database_down(request: Request, error: psycopg.OperationalError) -> JSONResponse:
    return JSONResponse({"detail": db.not_reachable(error)}, status_code=503)


@app.exception_handler(LLMError)
def ollama_failed(request: Request, error: LLMError) -> JSONResponse:
    return JSONResponse({"detail": str(error)}, status_code=502)


@app.exception_handler(ValueError)
def bad_request(request: Request, error: ValueError) -> JSONResponse:  # a wrong mode, no summaries to start from
    return JSONResponse({"detail": str(error)}, status_code=400)
