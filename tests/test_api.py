import json

import numpy as np
import psycopg
import pytest
from fastapi.testclient import TestClient

import api.__main__ as server
from api import main as main_module
from api.main import app, connection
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


@pytest.mark.db
@pytest.mark.parametrize("book, message", [
    ("c_novel", "c_novel isn't in the database"),
    ("b_novel", "b_novel.pdf isn't in data/pdfs"),  # ingested from somewhere else
])
def test_pdf_of_a_missing_book_or_file_is_not_found(client, monkeypatch, tmp_path, book, message):
    monkeypatch.setattr(main_module, "PDF_DIR", tmp_path)
    response = client.get(f"/api/books/{book}/pdf")
    assert (response.status_code, response.json()) == (404, {"detail": message})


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


def test_the_server_listens_on_this_computer_only(monkeypatch):
    calls = []
    monkeypatch.setattr(server.uvicorn, "run", lambda app, **options: calls.append((app, options)))
    server.main()
    assert calls == [("api.main:app", {"host": "127.0.0.1", "port": 8000})]
