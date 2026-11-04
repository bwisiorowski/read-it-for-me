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
    monkeypatch.setattr(cli, "answer", lambda question, book, mode: modes.append(mode) or result)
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
    def fail(question, book, mode):
        raise error

    monkeypatch.setattr(cli, "answer", fail)
    with pytest.raises(SystemExit) as exit_:
        cli.main(["ask", "?", "--book", "c_novel"])
    assert exit_.value.code == message  # sys.exit prints a message and exits with status 1
