import argparse
import sys
from pathlib import Path

import psycopg

from rag import db, llm
from rag.answer import answer, pages_text
from rag.ingest import ingest
from rag.retrieval import MODES


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m rag", description="Ingest PDFs and ask questions about them.")
    commands = parser.add_subparsers(dest="command", required=True)
    ingest_command = commands.add_parser("ingest", help="extract, clean, chunk, embed and store PDFs")
    ingest_command.add_argument("pdfs", nargs="+", type=Path, metavar="pdf", help="a PDF; the book is named after it")
    ask_command = commands.add_parser("ask", help="answer a question about an ingested book")
    ask_command.add_argument("question")
    ask_command.add_argument("--book", required=True, help="an ingested book, such as white_nights")
    ask_command.add_argument("--mode", choices=MODES, default="vector", help="how to find the excerpts, default vector")
    return parser


def print_answer(result: dict) -> None:
    print(result["answer"])
    if result["citations"]:
        print("\nSources:")
        for citation in result["citations"]:
            chapter = f", {citation['chapter']}" if citation["chapter"] else ""
            print(f"  [{citation['n']}] {pages_text(citation['pages'])}{chapter}")
    for problem in result["problems"]:
        print(f"WARNING: {problem}")
    timing = result["timing"]
    print(f"\n({timing['retrieve']:.2f} s retrieval, {timing['generate']:.1f} s generation)")


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "ingest":
            with db.connect() as conn:
                for path in args.pdfs:
                    result = ingest(path, conn)
                    print(f"{result['book']}: {result['pages']} pages, {result['chunks']} chunks stored "
                          f"in {result['seconds']:.1f} s")
        else:
            print_answer(answer(args.question, args.book, mode=args.mode))
    except psycopg.OperationalError as e:
        sys.exit(f"database not reachable: {e}\nStart it with: docker compose up -d")
    except (ValueError, RuntimeError, llm.LLMError, FileNotFoundError) as e:  # bad PDF or book, no .env, Ollama trouble
        sys.exit(str(e))


if __name__ == "__main__":
    main()
