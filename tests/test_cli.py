from pathlib import Path

import psycopg
import pytest

import rag.__main__ as cli
from rag.__main__ import build_parser


def test_ingest_takes_one_or_more_pdfs():
    args = build_parser().parse_args(["ingest", "data/pdfs/a.pdf", "b.pdf"])
    assert (args.command, args.pdfs) == ("ingest", [Path("data/pdfs/a.pdf"), Path("b.pdf")])


def test_ask_takes_a_question_and_a_book():
    args = build_parser().parse_args(["ask", "How old is Nastenka?", "--book", "white_nights"])
    assert (args.command, args.question, args.book, args.mode) == ("ask", "How old is Nastenka?", "white_nights",
                                                                   "vector")


def test_ask_takes_a_retrieval_mode():
    assert build_parser().parse_args(["ask", "?", "--book", "white_nights", "--mode", "hybrid"]).mode == "hybrid"


def test_ask_can_search_the_summaries_too():
    assert build_parser().parse_args(["ask", "?", "--book", "white_nights"]).summaries is False
    assert build_parser().parse_args(["ask", "?", "--book", "white_nights", "--summaries"]).summaries is True


def test_ask_passes_summaries_to_answer(monkeypatch, capsys):
    calls = []
    result = {"answer": "The book does not say.", "refused": True, "problems": [], "citations": [],
              "timing": {"retrieve": 0.1, "generate": 1.0, "total": 1.1}}
    monkeypatch.setattr(cli, "answer", lambda question, book, mode, use_summaries: calls.append(
        (mode, use_summaries)) or result)
    cli.main(["ask", "How does it end?", "--book", "white_nights", "--summaries"])
    assert calls == [("vector", True)]


@pytest.mark.parametrize("argv", [["ask", "How old is Nastenka?"], ["ingest"], [],
                                  ["ask", "?", "--book", "white_nights", "--mode", "fuzzy"]])
def test_an_incomplete_command_line_fails(argv):
    with pytest.raises(SystemExit) as error:
        build_parser().parse_args(argv)
    assert error.value.code == 2


def test_ask_prints_what_rag_ask_printed(monkeypatch, capsys):
    result = {"answer": "Nastenka is seventeen [1].", "refused": False, "problems": [],
              "citations": [{"n": 1, "pages": ["27", "28"], "chapter": "Second Night"}],
              "timing": {"retrieve": 0.031, "generate": 0.3, "total": 0.331}}
    modes = []
    monkeypatch.setattr(cli, "answer", lambda question, book, mode, use_summaries: modes.append(mode) or result)
    cli.main(["ask", "How old is Nastenka?", "--book", "white_nights", "--mode", "keyword"])
    assert modes == ["keyword"]
    assert capsys.readouterr().out == ("Nastenka is seventeen [1].\n\nSources:\n  [1] pages 27, 28, Second Night\n\n"
                                       "(0.03 s retrieval, 0.3 s generation)\n")


@pytest.mark.parametrize("error, message", [
    (ValueError("c_novel isn't in the database"), "c_novel isn't in the database"),
    (FileNotFoundError("file not found: x.pdf"), "file not found: x.pdf"),
    (psycopg.OperationalError("connection refused"),
     "database not reachable: connection refused\nStart it with: docker compose up -d"),
])
def test_errors_exit_with_their_message(monkeypatch, error, message):
    def fail(question, book, mode, use_summaries):
        raise error

    monkeypatch.setattr(cli, "answer", fail)
    with pytest.raises(SystemExit) as exit_:
        cli.main(["ask", "?", "--book", "c_novel"])
    assert exit_.value.code == message  # sys.exit prints a message and exits with status 1


def test_summarize_takes_a_book():
    args = build_parser().parse_args(["summarize", "white_nights"])
    assert (args.command, args.book, args.start) == ("summarize", "white_nights", "chunk")


@pytest.mark.parametrize("level", ["chapter", "book"])
def test_summarize_can_start_from_an_upper_level(level):
    assert build_parser().parse_args(["summarize", "white_nights", "--from", level]).start == level


def test_summarize_from_chunk_is_not_an_option():  # that's the whole run, without --from
    with pytest.raises(SystemExit) as error:
        build_parser().parse_args(["summarize", "white_nights", "--from", "chunk"])
    assert error.value.code == 2


def test_summary_takes_a_book_and_maybe_a_chapter():
    args = build_parser().parse_args(["summary", "--book", "white_nights", "--chapter", "First Night"])
    assert (args.command, args.book, args.chapter) == ("summary", "white_nights", "First Night")
    assert build_parser().parse_args(["summary", "--book", "white_nights"]).chapter is None
    with pytest.raises(SystemExit) as error:
        build_parser().parse_args(["summary", "--chapter", "First Night"])
    assert error.value.code == 2


class FakeConnection:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


@pytest.fixture
def no_database(monkeypatch):
    monkeypatch.setattr(cli.db, "connect", FakeConnection)
    monkeypatch.setattr(cli, "page_names", lambda book: {i: str(i + 1) for i in range(60)})


@pytest.mark.parametrize("argv, stored, heading", [
    (["--chapter", "first night"], {"level": "chapter", "chapter": "First Night", "first_page": 4, "last_page": 15},
     "Summary of First Night, pages 5-16"),
    ([], {"level": "book", "chapter": None, "first_page": 4, "last_page": 55}, "Summary of White Nights, pages 5-56"),
    (["--chapter", "Morning"], {"level": "chapter", "chapter": "Morning", "first_page": 55, "last_page": 55},
     "Summary of Morning, page 56"),
])
def test_summary_prints_the_stored_summary_with_its_pages(no_database, monkeypatch, capsys, argv, stored, heading):
    asked = []
    monkeypatch.setattr(cli, "stored_summary", lambda book, chapter, conn: asked.append((book, chapter)) or {
        **stored, "text": "The narrator meets Nastenka."})
    cli.main(["summary", "--book", "white_nights", *argv])
    assert capsys.readouterr().out == f"{heading}\n\nThe narrator meets Nastenka.\n"
    assert asked == [("white_nights", argv[1] if argv else None)]


@pytest.mark.parametrize("argv, start, said", [
    ([], "chunk", "white_nights: 66 chunks and 4 chapters summarized in 312 s"),
    (["--from", "chapter"], "chapter",
     "white_nights: 4 chapters and the book summarized again from the stored chunk summaries in 312 s"),
    (["--from", "book"], "book", "white_nights: the book summarized again from the stored chapter summaries in 312 s"),
])
def test_summarize_makes_the_summaries_and_says_so(no_database, monkeypatch, capsys, argv, start, said):
    starts = []
    monkeypatch.setattr(cli, "summarize_book", lambda book, conn, start: starts.append(start) or {
        "book": book, "chunks": 66, "chapters": 4, "seconds": 312.4})
    cli.main(["summarize", "white_nights", *argv])
    assert starts == [start]
    assert capsys.readouterr().out.endswith(said + "\n")


def test_ask_prints_a_summary_citation_with_its_page_range(monkeypatch, capsys):
    result = {"answer": "They meet four nights [1].", "refused": False, "problems": [],
              "citations": [{"n": 1, "pages": ["27", "40"], "chapter": "Second Night", "summary": "chapter"},
                            {"n": 2, "pages": ["5", "56"], "chapter": None, "summary": "book"}],
              "timing": {"retrieve": 0.031, "generate": 0.3, "total": 0.331}}
    monkeypatch.setattr(cli, "answer", lambda question, book, mode, use_summaries: result)
    cli.main(["ask", "How often do they meet?", "--book", "white_nights"])
    out = capsys.readouterr().out
    assert "  [1] Summary of Second Night, pages 27-40\n  [2] Summary of the book, pages 5-56\n" in out
