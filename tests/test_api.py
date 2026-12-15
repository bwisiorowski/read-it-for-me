import json

import psycopg
import pytest

import api.__main__ as server
from api.main import app
from rag.llm import LLMError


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
