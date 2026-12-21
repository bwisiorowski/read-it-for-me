from pathlib import Path
from typing import Annotated, Literal

import psycopg
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, StringConstraints

from rag import db
from rag.answer import answer, page_names
from rag.llm import LLMError
from rag.summarize import STORED

PDF_DIR = Path(__file__).resolve().parents[1] / "data" / "pdfs"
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


class Question(BaseModel):
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
    mode: Literal["vector", "keyword", "hybrid"] = "vector"
    summaries: bool = False  # add up to 2 chapter or book summaries to the excerpts, mode vector only


class Citation(BaseModel):
    n: int
    pages: list[str]  # page names; a summary's first and last
    page_index: int  # the PDF page a viewer opens: the excerpt's first, 0-based
    chapter: str | None
    summary: str | None = None  # "chapter" or "book" when the excerpt was a summary


class Answer(BaseModel):
    answer: str
    refused: bool
    citations: list[Citation]
    problems: list[str]
    timing: dict[str, float]  # seconds: retrieve, generate, total


def connection():
    with db.connect() as conn:
        yield conn


def require_book(book: str, conn: psycopg.Connection) -> None:
    if conn.execute("SELECT 1 FROM books WHERE name = %s", (book,)).fetchone() is None:
        raise HTTPException(404, f"{book} isn't in the database")


@app.get("/api/books")
def books(conn: psycopg.Connection = Depends(connection)) -> list[Book]:
    return [Book(name=name, title=title, chunks=chunks, summarized=summarized)
            for name, title, chunks, summarized in conn.execute(BOOKS)]


@app.get("/api/books/{book}/summaries")
def summaries(book: str, conn: psycopg.Connection = Depends(connection)) -> Summaries:
    rows = conn.execute(STORED, (book,)).fetchall()
    if not rows:
        require_book(book, conn)
        raise HTTPException(404, f"{book} has no summaries yet")
    names = page_names(book)
    *chapters, whole = [Summary(chapter=chapter, first_page=names[first], last_page=names[last], text=text)
                        for _, chapter, first, last, text in rows]  # the book's summary is stored last
    return Summaries(book=whole, chapters=chapters)


@app.post("/api/books/{book}/ask")
def ask(book: str, body: Question, conn: psycopg.Connection = Depends(connection)) -> Answer:
    require_book(book, conn)
    result = answer(body.question, book, conn=conn, mode=body.mode, use_summaries=body.summaries)
    excerpts = result["excerpts"]
    citations = [{**citation, "page_index": excerpts[citation["n"] - 1]["pages"][0]}
                 for citation in result["citations"]]
    return Answer.model_validate({**result, "citations": citations})


@app.get("/api/books/{book}/pdf", response_class=FileResponse)
def pdf(book: str, conn: psycopg.Connection = Depends(connection)) -> FileResponse:
    require_book(book, conn)  # an ingested book's name is a file name, so the path can't leave data/pdfs
    path = PDF_DIR / f"{book}.pdf"
    if not path.is_file():
        raise HTTPException(404, f"{book}.pdf isn't in data/pdfs")
    return FileResponse(path, media_type="application/pdf")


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
