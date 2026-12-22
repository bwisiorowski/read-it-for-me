import json
import mimetypes
import threading
import time
from contextlib import nullcontext

import numpy as np
import psycopg
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import api.__main__ as server
from api import main as main_module
from api.main import app, book_name, connection
from rag import db
from rag.llm import LLMError
from rag.store import load

UNITS = [{"book": "a_novel", "text": "text 0", "pages": [0, 1], "chapter": "One", "blocks": []},
         {"book": "a_novel", "text": "text 1", "pages": [2, 3], "chapter": "Two", "blocks": []},
         {"book": "b_novel", "text": "text 0", "pages": [0], "chapter": None, "blocks": []}]
SUMMARIES = [("chunk", "One", 0, 1, "Chunk 0, retold."), ("chapter", "One", 0, 1, "One, retold."),
             ("chapter", "Two", 2, 3, "Two, retold."), ("book", None, 0, 3, "The book, retold.")]
NAMES = {0: "i", 1: "ii", 2: "1", 3: "2"}  # a preface in Roman numerals, then the text from 1


@pytest.fixture
def client(conn, monkeypatch):
    """The API on the test schema, with a_novel summarized and b_novel not."""
    load(conn, UNITS, np.zeros((len(UNITS), 1024), dtype=np.float32), "m", {"size": 2000})
    book_id = conn.execute("SELECT id FROM books WHERE name = 'a_novel'").fetchone()[0]
    for summary in SUMMARIES:
        conn.execute("INSERT INTO summaries (book_id, level, chapter, first_page, last_page, text, chat_model) "
                     "VALUES (%s, %s, %s, %s, %s, %s, 'm')", (book_id, *summary))
    monkeypatch.setattr(main_module, "page_names", lambda book: NAMES)
    app.dependency_overrides[connection] = lambda: conn
    yield TestClient(app)
    app.dependency_overrides.clear()


@pytest.mark.db
def test_books_lists_every_book_with_its_chunks(client):
    assert client.get("/api/books").json() == [
        {"name": "a_novel", "title": "A Novel", "chunks": 2, "summarized": True},
        {"name": "b_novel", "title": "B Novel", "chunks": 1, "summarized": False}]


@pytest.mark.db
def test_summaries_of_the_book_and_its_chapters_in_order_with_page_names(client):
    assert client.get("/api/books/a_novel/summaries").json() == {
        "book": {"chapter": None, "first_page": "i", "last_page": "2", "text": "The book, retold."},
        "chapters": [{"chapter": "One", "first_page": "i", "last_page": "ii", "text": "One, retold."},
                     {"chapter": "Two", "first_page": "1", "last_page": "2", "text": "Two, retold."}]}


@pytest.mark.db
@pytest.mark.parametrize("book, message", [
    ("c_novel", "c_novel isn't in the database"),
    ("b_novel", "b_novel has no summaries yet"),
])
def test_summaries_of_a_missing_book_or_one_not_summarized_are_not_found(client, book, message):
    response = client.get(f"/api/books/{book}/summaries")
    assert (response.status_code, response.json()) == (404, {"detail": message})


EXCERPTS = [{"text": "text 0", "pages": [0, 1], "chapter": "One", "score": 0.9},
            {"text": "text 1", "pages": [2, 3], "chapter": "Two", "score": 0.8},
            {"text": "One, retold.", "pages": [0, 1], "chapter": "One", "score": 0.7, "summary": "chapter"}]
RESULT = {"answer": "She waits on the bridge [2]. It is the first night [3]. Nobody comes.", "refused": False,
          "citations": [{"n": 2, "pages": ["1", "2"], "chapter": "Two"},
                        {"n": 3, "pages": ["i", "ii"], "chapter": "One", "summary": "chapter"}],
          "problems": ["sentence without a citation: Nobody comes."],
          "timing": {"retrieve": 0.03, "generate": 2.9, "total": 2.93}, "excerpts": EXCERPTS}


@pytest.fixture
def asked(monkeypatch):
    calls = []
    monkeypatch.setattr(main_module, "answer", lambda question, book, conn, mode, use_summaries: calls.append(
        (question, book, mode, use_summaries)) or RESULT)
    return calls


@pytest.mark.db
def test_ask_answers_with_citations_and_the_pdf_page_each_one_opens(client, asked):
    response = client.post("/api/books/a_novel/ask", json={"question": "Who waits?", "summaries": True})
    assert response.json() == {
        "answer": RESULT["answer"], "refused": False,
        "citations": [{"n": 2, "pages": ["1", "2"], "page_index": 2, "chapter": "Two", "summary": None},
                      {"n": 3, "pages": ["i", "ii"], "page_index": 0, "chapter": "One", "summary": "chapter"}],
        "problems": RESULT["problems"], "timing": RESULT["timing"]}
    assert asked == [("Who waits?", "a_novel", "vector", True)]


@pytest.mark.db
@pytest.mark.parametrize("book, body, status", [
    ("c_novel", {"question": "Who waits?"}, 404),
    ("a_novel", {"question": "  "}, 422),
    ("a_novel", {"question": "Who waits?", "mode": "fuzzy"}, 422),
])
def test_ask_checks_the_book_and_the_question_before_answering(client, asked, book, body, status):
    assert client.post(f"/api/books/{book}/ask", json=body).status_code == status
    assert asked == []


@pytest.mark.db
def test_pdf_serves_the_books_file_from_data_pdfs(client, monkeypatch, tmp_path):
    monkeypatch.setattr(main_module, "PDF_DIR", tmp_path)
    (tmp_path / "a_novel.pdf").write_bytes(b"%PDF-1.7 a novel")
    response = client.get("/api/books/a_novel/pdf")
    assert (response.status_code, response.headers["content-type"], response.content) == (
        200, "application/pdf", b"%PDF-1.7 a novel")
    assert response.headers["cache-control"] == "no-cache"  # else a browser keeps a replaced book's old PDF


@pytest.mark.db
@pytest.mark.parametrize("book, message", [
    ("c_novel", "c_novel isn't in the database"),
    ("b_novel", "b_novel.pdf isn't in data/pdfs"),  # ingested from somewhere else
])
def test_pdf_of_a_missing_book_or_file_is_not_found(client, monkeypatch, tmp_path, book, message):
    monkeypatch.setattr(main_module, "PDF_DIR", tmp_path)
    response = client.get(f"/api/books/{book}/pdf")
    assert (response.status_code, response.json()) == (404, {"detail": message})


@pytest.fixture
def summarizing(monkeypatch):
    """No jobs yet, and summarize_book faked: it waits to be released, then returns or raises the outcome."""
    fake = {"calls": [], "release": threading.Event(),
            "outcome": {"book": "a_novel", "chunks": 2, "chapters": 2, "seconds": 1.5}}

    def summarize_book(book, conn, start):
        fake["calls"].append((book, conn, start))
        fake["release"].wait(5)
        if isinstance(fake["outcome"], Exception):
            raise fake["outcome"]
        return fake["outcome"]

    monkeypatch.setattr(main_module, "JOBS", {})
    monkeypatch.setattr(main_module, "summarize_book", summarize_book)
    monkeypatch.setattr(db, "connect", lambda: nullcontext("conn"))  # the job's own connection
    return fake


def finished(client, job):
    for _ in range(500):
        job = client.get(f"/api/jobs/{job['id']}").json()
        if job["status"] in ("done", "failed"):
            return job
        time.sleep(0.01)
    raise AssertionError(f"the job is still {job['status']}")


@pytest.mark.db
def test_summarize_runs_as_a_job_that_can_be_followed(client, summarizing):
    response = client.post("/api/books/a_novel/summaries", json={"start": "chapter"})
    job = response.json()
    assert (response.status_code, job) == (202, {"id": job["id"], "book": "a_novel", "kind": "summarize",
                                                 "status": "queued", "result": None, "error": None})
    summarizing["release"].set()
    assert finished(client, job) == {**job, "status": "done", "result": summarizing["outcome"]}
    assert summarizing["calls"] == [("a_novel", "conn", "chapter")]


@pytest.mark.db
def test_a_book_gets_no_second_job_while_one_waits_or_runs(client, summarizing):
    first = client.post("/api/books/a_novel/summaries", json={}).json()
    second = client.post("/api/books/a_novel/summaries", json={})
    assert (second.status_code, second.json()) == (
        409, {"detail": f"a_novel already has an unfinished summarize job: {first['id']}"})
    other = client.post("/api/books/b_novel/summaries", json={})
    assert other.status_code == 202
    summarizing["release"].set()
    finished(client, first)
    finished(client, other.json())
    third = client.post("/api/books/a_novel/summaries", json={})
    assert third.status_code == 202
    finished(client, third.json())


@pytest.mark.db
def test_jobs_are_listed_so_a_reloaded_page_can_find_the_one_still_running(client, summarizing):
    assert client.get("/api/jobs").json() == []
    first = client.post("/api/books/a_novel/summaries", json={}).json()
    second = client.post("/api/books/b_novel/summaries", json={}).json()
    jobs = client.get("/api/jobs").json()
    assert [(job["id"], job["book"], job["kind"]) for job in jobs] == [
        (first["id"], "a_novel", "summarize"), (second["id"], "b_novel", "summarize")]
    assert jobs[1]["status"] == "queued"  # one job at a time, and the first isn't released yet
    summarizing["release"].set()
    done = [finished(client, first), finished(client, second)]
    assert client.get("/api/jobs").json() == done


@pytest.mark.db
@pytest.mark.parametrize("error, message", [
    (LLMError("The answer was cut off at max_tokens=480"), "The answer was cut off at max_tokens=480"),
    (psycopg.OperationalError("connection refused"),
     "database not reachable: connection refused\nStart it with: docker compose up -d"),
])
def test_a_failed_job_keeps_its_message(client, summarizing, error, message):
    summarizing["outcome"] = error
    summarizing["release"].set()
    job = client.post("/api/books/a_novel/summaries", json={}).json()
    assert finished(client, job) == {**job, "status": "failed", "error": message}


@pytest.mark.db
def test_summarize_checks_the_book_and_the_start_and_unknown_jobs_are_not_found(client, summarizing):
    assert client.post("/api/books/c_novel/summaries", json={}).status_code == 404
    assert client.post("/api/books/a_novel/summaries", json={"start": "part"}).status_code == 422
    response = client.get("/api/jobs/nope")
    assert (response.status_code, response.json()) == (
        404, {"detail": "no job nope: jobs are forgotten when the server restarts"})
    assert summarizing["calls"] == []


@pytest.mark.parametrize("filename, book", [
    ("white_nights.pdf", "white_nights"),
    ("When the Sleeper Wakes.pdf", "when_the_sleeper_wakes"),
    ("Lalka - Bolesław Prus.PDF", "lalka_bolesław_prus"),
    ("../../a novel.pdf", "a_novel"),
    ("???.pdf", ""),
])
def test_a_book_is_named_after_its_file(filename, book):
    assert book_name(filename) == book


@pytest.fixture
def ingesting(monkeypatch, tmp_path):
    """No jobs yet, PDFs saved to tmp_path, and ingest faked: it returns or raises the outcome."""
    fake = {"calls": [], "outcome": {"book": "a_novel", "pages": 2, "chunks": 1, "seconds": 0.5}}

    def ingest(path, conn):
        fake["calls"].append((path.name, path.read_bytes(), conn))
        if isinstance(fake["outcome"], Exception):
            raise fake["outcome"]
        return fake["outcome"]

    monkeypatch.setattr(main_module, "JOBS", {})
    monkeypatch.setattr(main_module, "PDF_DIR", tmp_path)
    monkeypatch.setattr(main_module, "ingest", ingest)
    monkeypatch.setattr(db, "connect", lambda: nullcontext("conn"))
    return fake


def upload(client, filename, content, headers=None, **data):
    return client.post("/api/books", files={"file": (filename, content, "application/pdf")}, data=data,
                       headers=headers)


@pytest.mark.db
def test_an_upload_is_saved_to_data_pdfs_and_ingested_as_a_job(client, ingesting, tmp_path):
    response = upload(client, "When the Sleeper Wakes.pdf", b"%PDF-1.7 a sleeper")
    job = response.json()
    assert (response.status_code, job["book"], job["kind"], job["status"]) == (
        202, "when_the_sleeper_wakes", "ingest", "queued")
    assert finished(client, job)["result"] == ingesting["outcome"]
    assert ingesting["calls"] == [("when_the_sleeper_wakes.pdf", b"%PDF-1.7 a sleeper", "conn")]
    assert (tmp_path / "when_the_sleeper_wakes.pdf").read_bytes() == b"%PDF-1.7 a sleeper"


@pytest.mark.db
@pytest.mark.parametrize("filename, content, status, message", [
    ("notes.txt", b"just text", 400, "notes.txt isn't a PDF"),
    ("???.pdf", b"%PDF-1.7", 400, "no letters or digits in '???.pdf' to name the book after"),
    ("big.pdf", b"%PDF-1.7" + b" " * 2**20, 413, "big.pdf is over the limit of 1 MB"),
    ("a_novel.pdf", b"%PDF-1.7", 409, "a_novel is already in the database: upload it with replace to ingest it again"),
])
def test_an_upload_is_checked_before_anything_is_saved(client, ingesting, monkeypatch, tmp_path, filename, content,
                                                       status, message):
    monkeypatch.setattr(main_module, "MAX_PDF_BYTES", 2**20)
    response = upload(client, filename, content)
    assert (response.status_code, response.json()) == (status, {"detail": message})
    assert (ingesting["calls"], list(tmp_path.iterdir())) == ([], [])


@pytest.fixture
def old_pdf(tmp_path):
    path = tmp_path / "a_novel.pdf"
    path.write_bytes(b"%PDF-1.7 first edition")
    return path


@pytest.mark.db
def test_replace_ingests_a_book_again(client, ingesting, old_pdf):
    response = upload(client, "a_novel.pdf", b"%PDF-1.7 second edition", replace="true")
    assert response.status_code == 202
    assert finished(client, response.json())["status"] == "done"
    assert old_pdf.read_bytes() == b"%PDF-1.7 second edition"


@pytest.mark.db
def test_a_failed_replace_keeps_the_old_pdf(client, ingesting, old_pdf):
    ingesting["outcome"] = LLMError("Ollama not reachable")
    job = finished(client, upload(client, "a_novel.pdf", b"%PDF-1.7 second edition", replace="true").json())
    assert (job["status"], job["error"]) == ("failed", "Ollama not reachable")
    assert old_pdf.read_bytes() == b"%PDF-1.7 first edition"


@pytest.mark.db
def test_a_pdf_that_cant_be_written_stops_a_replace_before_the_ingest(client, ingesting, tmp_path):
    (tmp_path / "a_novel.pdf").mkdir()  # can't be written either, like a PDF that another program has open
    job = finished(client, upload(client, "a_novel.pdf", b"%PDF-1.7 second edition", replace="true").json())
    assert (job["status"], ingesting["calls"]) == ("failed", [])


@pytest.mark.db
@pytest.mark.parametrize("site, status", [("cross-site", 403), ("same-site", 403), ("same-origin", 202)])
def test_other_websites_cant_upload_through_the_browser(client, ingesting, site, status):
    response = upload(client, "c_novel.pdf", b"%PDF-1.7", headers={"Sec-Fetch-Site": site})
    assert response.status_code == status
    if status == 202:
        finished(client, response.json())
    else:
        assert ingesting["calls"] == []


def test_a_database_that_is_down_answers_503(monkeypatch):
    def refuse():
        raise psycopg.OperationalError("connection refused")

    monkeypatch.setattr(db, "connect", refuse)
    response = TestClient(app).get("/api/books")
    assert (response.status_code, response.json()) == (
        503, {"detail": "database not reachable: connection refused\nStart it with: docker compose up -d"})


@pytest.mark.parametrize("error, status, message", [
    (psycopg.OperationalError("connection refused"), 503,
     "database not reachable: connection refused\nStart it with: docker compose up -d"),
    (LLMError("Ollama not reachable at http://127.0.0.1:11434/v1"), 502,
     "Ollama not reachable at http://127.0.0.1:11434/v1"),
    (ValueError("c_novel isn't in the database"), 400, "c_novel isn't in the database"),
])
def test_errors_answer_with_a_status_and_their_message(error, status, message):
    response = app.exception_handlers[type(error)](None, error)
    assert (response.status_code, json.loads(response.body)) == (status, {"detail": message})


@pytest.fixture
def started(monkeypatch, tmp_path):
    """What python -m api starts, with the page's build in tmp_path / "dist"."""
    calls = []
    monkeypatch.setattr(server, "app", FastAPI(routes=app.routes))  # a copy, so the other tests' app gets no page
    monkeypatch.setattr(server, "PAGE_DIR", tmp_path / "dist")
    monkeypatch.setattr(server.uvicorn, "run", lambda app, **options: calls.append((app, options)))
    return calls


def test_the_server_listens_on_this_computer_only(started):
    server.main()
    assert started == [(server.app, {"host": "127.0.0.1", "port": 8000, "headers": [("Cache-Control", "no-cache")]})]


def test_the_server_adds_the_built_page_to_the_api(started, monkeypatch, tmp_path):
    (tmp_path / "dist").mkdir()
    (tmp_path / "dist" / "index.html").write_text("the page")
    (tmp_path / "dist" / "index.js").write_text("its script")
    monkeypatch.setitem(mimetypes.types_map, ".js", "text/plain")  # as some Windows programs register it
    server.main()
    client = TestClient(server.app)
    assert client.get("/").text == "the page"
    assert client.get("/index.js").headers["content-type"] == "text/javascript; charset=utf-8"
    assert client.get("/api/jobs").json() == []


def test_without_a_built_page_the_server_runs_the_api_and_says_how_to_build_it(started, capsys):
    server.main()
    assert len(started) == 1
    assert "npm run build" in capsys.readouterr().out
