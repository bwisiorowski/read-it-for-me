import argparse
import sys
from pathlib import Path

import psycopg

from rag import db, llm
from rag.answer import answer, page_names, pages_text, span_text, summary_label
from rag.chunk import book_title
from rag.ingest import ingest
from rag.retrieval import MODES
from rag.summarize import stored_summary, summarize_book


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m rag", description="Ingest PDFs and ask questions about them.")
    commands = parser.add_subparsers(dest="command", required=True)
    ingest_command = commands.add_parser("ingest", help="extract, clean, chunk, embed and store PDFs")
    ingest_command.add_argument("pdfs", nargs="+", type=Path, metavar="pdf", help="a PDF; the book is named after it")
    ask_command = commands.add_parser("ask", help="answer a question about an ingested book")
    ask_command.add_argument("question")
    ask_command.add_argument("--book", required=True, help="an ingested book, such as white_nights")
    ask_command.add_argument("--mode", choices=MODES, default="vector", help="how to find the excerpts, default vector")
    ask_command.add_argument("--summaries", action="store_true",
                             help="let the book's chapter and book summaries compete with its chunks (mode vector)")
    summarize_command = commands.add_parser("summarize", help="summarize an ingested book: chunks, chapters, the book")
    summarize_command.add_argument("book", help="an ingested book, such as white_nights")
    summarize_command.add_argument("--from", dest="start", choices=("chapter", "book"), default="chunk",
                                   help="redo only the chapters and the book, or only the book, from the stored "
                                        "summaries below them")
    summary_command = commands.add_parser("summary", help="print a stored summary of a book or one of its chapters")
    summary_command.add_argument("--book", required=True, help="a summarized book, such as white_nights")
    summary_command.add_argument("--chapter", help="a chapter title, in any case; the whole book without it")
    return parser


def print_answer(result: dict) -> None:
    print(result["answer"])
    if result["citations"]:
        print("\nSources:")
        for citation in result["citations"]:
            if citation.get("summary"):
                print(f"  [{citation['n']}] {summary_label(citation['chapter'], citation['summary'], citation['pages'])}")
                continue
            chapter = f", {citation['chapter']}" if citation["chapter"] else ""
            print(f"  [{citation['n']}] {pages_text(citation['pages'])}{chapter}")
    for problem in result["problems"]:
        print(f"WARNING: {problem}")
    timing = result["timing"]
    print(f"\n({timing['retrieve']:.2f} s retrieval, {timing['generate']:.1f} s generation)")


def print_summary(book: str, summary: dict) -> None:
    names = page_names(book)
    pages = span_text(names[summary["first_page"]], names[summary["last_page"]])
    print(f"Summary of {summary['chapter'] or book_title(book)}, {pages}\n")
    print(summary["text"])


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "ingest":
            with db.connect() as conn:
                for path in args.pdfs:
                    result = ingest(path, conn)
                    print(f"{result['book']}: {result['pages']} pages, {result['chunks']} chunks stored "
                          f"in {result['seconds']:.1f} s")
        elif args.command == "summarize":
            with db.connect() as conn:
                result = summarize_book(args.book, conn, args.start)
            done = {"chunk": f"{result['chunks']} chunks and {result['chapters']} chapters summarized",
                    "chapter": f"{result['chapters']} chapters and the book summarized again from the stored chunk "
                               "summaries",
                    "book": "the book summarized again from the stored chapter summaries"}[args.start]
            print(f"{result['book']}: {done} in {result['seconds']:.0f} s")
        elif args.command == "summary":
            with db.connect() as conn:
                summary = stored_summary(args.book, args.chapter, conn)
            print_summary(args.book, summary)
        else:
            print_answer(answer(args.question, args.book, mode=args.mode, use_summaries=args.summaries))
    except psycopg.OperationalError as e:
        sys.exit(f"database not reachable: {e}\nStart it with: docker compose up -d")
    except (ValueError, RuntimeError, llm.LLMError, FileNotFoundError) as e:  # bad PDF or book, no .env, Ollama trouble
        sys.exit(str(e))


if __name__ == "__main__":
    main()
