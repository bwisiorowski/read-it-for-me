import queue
import re
import tempfile
import threading
import traceback
import uuid
from pathlib import Path
from typing import Annotated, Literal

import psycopg
from fastapi import Depends, FastAPI, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, StringConstraints

from rag import db
from rag.answer import answer, page_names
from rag.ingest import ingest
from rag.llm import LLMError
from rag.summarize import stored_summaries, summarize_book

PDF_DIR = Path(__file__).resolve().parents[1] / "data" / "pdfs"
MAX_PDF_BYTES = 50 * 2**20  # the test books are under 1 MB
BOOKS = """
SELECT name, title, (SELECT count(*) FROM chunks c WHERE c.book_id = b.id),
    EXISTS (SELECT 1 FROM summaries s WHERE s.book_id = b.id AND s.level = 'book')
FROM books b ORDER BY title
"""
JOBS = {}  # id -> job; a restart forgets them: keep them in the database if that starts to matter
JOBS_LOCK = threading.Lock()
QUEUE = queue.Queue()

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


class Summarize(BaseModel):
    start: Literal["chunk", "chapter", "book"] = "chunk"  # like --from: "chapter" keeps the chunk summaries


class Job(BaseModel):
    id: str
    book: str
    kind: Literal["ingest", "summarize"]
    status: Literal["queued", "running", "done", "failed"]
    result: dict | None = None  # what the CLI prints when it's done
    error: str | None = None


def connection():
    with db.connect() as conn:
        yield conn


def not_from_another_site(request: Request) -> None:
    """Refuse a form that another website's page sends here through the browser: localhost doesn't stop those."""
    if request.headers.get("Sec-Fetch-Site") in ("cross-site", "same-site"):  # set by the browser, not the page
        raise HTTPException(403, "a page of another website can't upload books")


def has_book(book: str, conn: psycopg.Connection) -> bool:
    return conn.execute("SELECT 1 FROM books WHERE name = %s", (book,)).fetchone() is not None


def require_book(book: str, conn: psycopg.Connection) -> None:
    if not has_book(book, conn):
        raise HTTPException(404, f"{book} isn't in the database")


def book_name(filename: str) -> str:
    """A book's name, made from its file's: When the Sleeper Wakes.pdf becomes when_the_sleeper_wakes."""
    return "_".join(re.findall(r"[^\W_]+", Path(filename).stem.lower()))


def run_jobs() -> None:
    while True:
        job, work = QUEUE.get()
        job["status"] = "running"
        try:
            job["result"] = work()
            job["status"] = "done"  # after the result, so a done job always has one
        except Exception as e:
            traceback.print_exc()
            job["error"] = db.not_reachable(e) if isinstance(e, psycopg.OperationalError) else str(e)
            job["status"] = "failed"


# one job at a time, as Ollama answers one request at a time; a daemon, so Ctrl+C doesn't wait out a summary
threading.Thread(target=run_jobs, daemon=True).start()


def start_job(book: str, kind: str, work) -> Job:
    with JOBS_LOCK:  # two quick clicks must not both get past the check
        busy = [job for job in JOBS.values() if job["book"] == book and job["status"] in ("queued", "running")]
        if busy:
            raise HTTPException(409, f"{book} already has an unfinished {busy[0]['kind']} job: {busy[0]['id']}")
        job = {"id": uuid.uuid4().hex, "book": book, "kind": kind, "status": "queued", "result": None, "error": None}
        JOBS[job["id"]] = job
    queued = Job.model_validate(job)  # before the worker can pick it up
    QUEUE.put((job, work))
    return queued


def summarize_job(book: str, start: str) -> dict:
    with db.connect() as conn:
        return summarize_book(book, conn, start)


def ingest_job(book: str, pdf: bytes) -> dict:
    """Ingest the PDF from a temporary folder and save it last, so a failed job leaves the book as it was."""
    saved = PDF_DIR / f"{book}.pdf"
    if saved.exists():
        saved.open("ab").close()  # fails now, not after the ingest, if another program has the old PDF open
    with tempfile.TemporaryDirectory() as folder, db.connect() as conn:
        path = Path(folder) / saved.name  # ingest names the book after its file
        path.write_bytes(pdf)
        result = ingest(path, conn)
    PDF_DIR.mkdir(parents=True, exist_ok=True)
    saved.write_bytes(pdf)
    return result


@app.get("/api/books")
def books(conn: psycopg.Connection = Depends(connection)) -> list[Book]:
    return [Book(name=name, title=title, chunks=chunks, summarized=summarized)
            for name, title, chunks, summarized in conn.execute(BOOKS)]


@app.post("/api/books", status_code=202, dependencies=[Depends(not_from_another_site)])
def upload(file: UploadFile, replace: Annotated[bool, Form()] = False,
           conn: psycopg.Connection = Depends(connection)) -> Job:
    book = book_name(file.filename or "")
    pdf = file.file.read(MAX_PDF_BYTES + 1)
    if not pdf.startswith(b"%PDF-"):
        raise HTTPException(400, f"{file.filename} isn't a PDF")
    if not book:
        raise HTTPException(400, f"no letters or digits in {file.filename!r} to name the book after")
    if len(pdf) > MAX_PDF_BYTES:
        raise HTTPException(413, f"{file.filename} is over the limit of {MAX_PDF_BYTES // 2**20} MB")
    if has_book(book, conn) and not replace:
        raise HTTPException(409, f"{book} is already in the database: upload it with replace to ingest it again")
    # the worker saves the PDF, so a refused upload saves nothing
    return start_job(book, "ingest", lambda: ingest_job(book, pdf))


@app.get("/api/books/{book}/summaries")
def summaries(book: str, conn: psycopg.Connection = Depends(connection)) -> Summaries:
    stored = stored_summaries(book, conn)
    if not stored:
        require_book(book, conn)
        raise HTTPException(404, f"{book} has no summaries yet")
    names = page_names(book)
    *chapters, whole = [Summary(chapter=s["chapter"], first_page=names[s["first_page"]],
                                last_page=names[s["last_page"]], text=s["text"]) for s in stored]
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
    # without no-cache a browser can go on showing a replaced book's old PDF for days
    return FileResponse(path, media_type="application/pdf", headers={"Cache-Control": "no-cache"})


@app.post("/api/books/{book}/summaries", status_code=202)
def summarize(book: str, body: Summarize, conn: psycopg.Connection = Depends(connection)) -> Job:
    require_book(book, conn)
    return start_job(book, "summarize", lambda: summarize_job(book, body.start))


@app.get("/api/jobs")
def jobs() -> list[Job]:  # since the server started, oldest first
    with JOBS_LOCK:  # no job can be added halfway through the list
        return [Job.model_validate(job) for job in JOBS.values()]


@app.get("/api/jobs/{job_id}")
def job(job_id: str) -> Job:
    if job_id not in JOBS:
        raise HTTPException(404, f"no job {job_id}: jobs are forgotten when the server restarts")
    return Job.model_validate(JOBS[job_id])


# {"detail": message}, as in FastAPI's own errors
@app.exception_handler(psycopg.OperationalError)
def database_down(request: Request, error: psycopg.OperationalError) -> JSONResponse:
    return JSONResponse({"detail": db.not_reachable(error)}, status_code=503)


@app.exception_handler(LLMError)
def ollama_failed(request: Request, error: LLMError) -> JSONResponse:
    return JSONResponse({"detail": str(error)}, status_code=502)


@app.exception_handler(ValueError)
def bad_request(request: Request, error: ValueError) -> JSONResponse:  # summaries in keyword mode, an old embed model
    return JSONResponse({"detail": str(error)}, status_code=400)
