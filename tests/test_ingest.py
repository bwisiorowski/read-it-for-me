import json
from pathlib import Path

import numpy as np
import pytest
import requests

from rag import chunk, clean, db, ingest as ingest_module, llm, pdf, store
from rag.ingest import ingest

WHITE_NIGHTS_PDF = Path(__file__).resolve().parents[1] / "data" / "pdfs" / "white_nights.pdf"
SETTINGS = {"index": "chunks2000", "size": 2000, "overlap": 0, "prefix": False}
CONN = object()
RAW = {"schema_version": 2, "source": "a_novel.pdf", "page_count": 2, "toc": [],
       "pages": [{"page_index": 0}, {"page_index": 1}]}
CLEAN = {"schema_version": 1, "source": "a_novel.pdf", "stats": {}, "chapters": [{"title": "One", "page_index": 1}],
         "pages": [{"page_index": 0, "kind": "front_matter", "blocks": [{"type": "paragraph", "text": "A Novel"}]},
                   {"page_index": 1, "kind": "body", "blocks": [{"type": "heading", "text": "ONE"},
                                                                {"type": "paragraph", "text": "It was a night."}]}]}


@pytest.fixture
def calls(monkeypatch, tmp_path):
    """Fake extraction, cleaning, embedding and storing, record every step, and point the data folders at tmp_path."""
    steps = []

    def step(name, result=None):
        def run(*args):
            steps.append((name, args))
            return result
        return run

    def embed(texts):
        steps.append(("embed", (texts,)))
        return np.zeros((len(texts), 4), dtype=np.float32)

    monkeypatch.setattr(pdf, "extract_pages", step("extract_pages", RAW))
    monkeypatch.setattr(pdf, "print_report", step("print_report"))
    monkeypatch.setattr(clean, "clean_raw", step("clean_raw", CLEAN))
    monkeypatch.setattr(clean, "print_summary", step("print_summary"))
    monkeypatch.setattr(llm, "embed", embed)
    monkeypatch.setattr(store, "load", step("load", {"a_novel": 1}))
    monkeypatch.setattr(ingest_module, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(ingest_module, "CLEAN_DIR", tmp_path / "clean")
    return steps


@pytest.fixture
def a_pdf(tmp_path):
    path = tmp_path / "pdfs" / "a_novel.pdf"
    path.parent.mkdir()
    path.write_bytes(b"%PDF-")  # extract_pages is faked, so it only has to exist
    return path


def test_writes_the_raw_and_the_clean_json(calls, a_pdf, tmp_path):
    ingest(a_pdf, CONN)
    assert json.loads((tmp_path / "raw" / "a_novel.json").read_text(encoding="utf-8")) == RAW
    assert json.loads((tmp_path / "clean" / "a_novel.json").read_text(encoding="utf-8")) == CLEAN


def test_steps_run_in_order_on_each_others_results(calls, a_pdf):
    ingest(a_pdf, CONN)
    assert [name for name, _ in calls] == ["extract_pages", "print_report", "clean_raw", "print_summary", "embed",
                                           "load"]
    args = dict(calls)
    assert args["extract_pages"] == (a_pdf,)
    assert (args["print_report"], args["clean_raw"], args["print_summary"]) == ((RAW,), (RAW,), (RAW, CLEAN))
    assert args["embed"] == (["ONE\nIt was a night."],)  # the body chunks of CLEAN, at the default size
    conn, units, vectors, model, settings = args["load"]
    assert (conn, [u["id"] for u in units], vectors.shape, model, settings) == (
        CONN, ["a_novel-0"], (1, 4), llm.EMBED_MODEL, SETTINGS)


def test_embed_text_is_embedded_when_a_chunk_has_one(calls, a_pdf, monkeypatch):
    units = [{"book": "a_novel", "text": "plain", "embed_text": "A Novel — One\nplain"},
             {"book": "a_novel", "text": "no prefix"}]
    monkeypatch.setattr(chunk, "chunk_units", lambda book, data, size: units)
    monkeypatch.setattr(chunk, "same_text", lambda data, chunks: True)
    ingest(a_pdf, CONN)
    assert dict(calls)["embed"] == (["A Novel — One\nplain", "no prefix"],)


def test_chunks_that_lose_text_stop_the_ingest_before_embedding(calls, a_pdf, monkeypatch):
    monkeypatch.setattr(chunk, "same_text", lambda data, chunks: False)
    with pytest.raises(ValueError, match="a_novel"):
        ingest(a_pdf, CONN)
    assert "embed" not in dict(calls) and "load" not in dict(calls)


def test_returns_book_pages_chunks_and_seconds(calls, a_pdf):
    result = ingest(a_pdf, CONN)
    assert {key: result[key] for key in ("book", "pages", "chunks")} == {"book": "a_novel", "pages": 2, "chunks": 1}
    assert result["seconds"] >= 0


def test_a_missing_pdf_raises_before_any_work(calls, tmp_path):
    with pytest.raises(FileNotFoundError, match="no_such.pdf"):
        ingest(tmp_path / "no_such.pdf")
    assert calls == []


def test_opens_one_connection_when_given_none(calls, a_pdf, monkeypatch):
    opened = []

    class FakeConnection:
        def __enter__(self):
            opened.append(self)
            return self

        def __exit__(self, *exc):
            return False

    monkeypatch.setattr(db, "connect", FakeConnection)
    ingest(a_pdf)
    assert len(opened) == 1 and dict(calls)["load"][0] is opened[0]


@pytest.fixture
def ollama():
    try:
        llm.SESSION.get(f"{llm.BASE_URL}/models", timeout=5)
    except requests.RequestException:
        pytest.skip("Ollama isn't reachable")


@pytest.mark.db
@pytest.mark.ollama
def test_a_real_pdf_end_to_end(conn, ollama, monkeypatch, tmp_path):
    if not WHITE_NIGHTS_PDF.is_file():
        pytest.skip("data/pdfs/white_nights.pdf isn't there")
    monkeypatch.setattr(ingest_module, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(ingest_module, "CLEAN_DIR", tmp_path / "clean")
    result = ingest(WHITE_NIGHTS_PDF, conn)  # conn works in a throwaway schema
    raw = json.loads((tmp_path / "raw" / "white_nights.json").read_text(encoding="utf-8"))
    assert (tmp_path / "clean" / "white_nights.json").is_file()
    assert {key: result[key] for key in ("book", "pages", "chunks")} == {
        "book": "white_nights", "pages": raw["page_count"], "chunks": 66}  # as many as the chunks2000 index has
    assert conn.execute("SELECT name, embed_model, chunk_settings FROM books").fetchall() == [
        ("white_nights", llm.EMBED_MODEL, SETTINGS)]
    assert conn.execute("SELECT count(*) FROM chunks").fetchone()[0] == 66
