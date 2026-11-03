import argparse
import sys

import psycopg

from rag import llm
from rag.answer import answer, pages_text

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Answer a question about a loaded book and show where it comes from.")
    parser.add_argument("question")
    parser.add_argument("--book", required=True, help="a loaded book, such as white_nights")
    args = parser.parse_args()
    try:
        result = answer(args.question, args.book)
    except psycopg.OperationalError as e:
        sys.exit(f"database not reachable: {e}\nStart it with: docker compose up -d")
    except (ValueError, RuntimeError, llm.LLMError) as e:  # book not loaded, .env incomplete, or Ollama trouble
        sys.exit(str(e))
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
