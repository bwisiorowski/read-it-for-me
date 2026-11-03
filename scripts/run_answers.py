import json
import sys
from pathlib import Path

import psycopg

import db
import llm
from answer import answer
from eval_search import QUESTIONS_PATH, evidence_match, page_match

OUT_PATH = Path(__file__).resolve().parents[1] / "eval" / "answers.json"


def grade(question: dict, result: dict) -> dict:
    """Was the question's evidence among the excerpts, and did the answer cite an excerpt with it, or its page?"""
    cited = [result["excerpts"][citation["n"] - 1] for citation in result["citations"]]
    return {"evidence_retrieved": any(evidence_match(excerpt, question) for excerpt in result["excerpts"]),
            "evidence_cited": any(evidence_match(excerpt, question) for excerpt in cited),
            "page_cited": any(page_match(excerpt, question) for excerpt in cited)}


def summarize(rows: list[dict]) -> dict:
    """Counts for the manual review: retrieval, citing, refusing, and the answers validation flagged."""
    done = [row for row in rows if "error" not in row]
    answerable = [row for row in done if row["answerable"]]
    unanswerable = [row for row in done if not row["answerable"]]
    return {
        "questions": len(rows), "errors": len(rows) - len(done), "answerable": len(answerable),
        "evidence retrieved": sum(row["checks"]["evidence_retrieved"] for row in answerable),
        "evidence cited": sum(row["checks"]["evidence_cited"] for row in answerable),
        "refused although the evidence was retrieved":
            sum(row["refused"] and row["checks"]["evidence_retrieved"] for row in answerable),
        "answered although the evidence wasn't retrieved":
            sum(not row["refused"] and not row["checks"]["evidence_retrieved"] for row in answerable),
        "unanswerable": len(unanswerable), "unanswerable refused": sum(row["refused"] for row in unanswerable),
        "answers with problems": sum(bool(row["problems"]) for row in done),
    }


def main() -> None:
    questions = json.loads(QUESTIONS_PATH.read_text(encoding="utf-8"))
    rows = []
    with db.connect() as conn:
        for n, q in enumerate(questions, 1):
            row = {"book": q["book"], "type": q["type"], "question": q["question"], "expected": q["answer"],
                   "pages": q["pages"], "answerable": bool(q["evidence"])}
            try:
                result = answer(q["question"], q["book"], conn=conn)
            except llm.LLMError as e:  # an answer cut off at max_tokens, say: record it and go on
                rows.append({**row, "error": str(e)})
                print(f"{n:2}. ERROR {q['question']}: {e}")
                continue
            rows.append({**row, "answer": result["answer"], "refused": result["refused"],
                         "citations": result["citations"], "sentences": result["sentences"], "problems": result["problems"],
                         "checks": grade(q, result), "seconds": round(result["timing"]["total"], 1)})
            print(f"{n:2}. {'refused ' if result['refused'] else ''}{len(result['problems'])} problems  {q['question']}")
    OUT_PATH.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    print()
    for name, count in summarize(rows).items():
        print(f"  {name + ':':50} {count}")
    print(f"saved to {OUT_PATH}")


if __name__ == "__main__":
    try:
        main()
    except psycopg.OperationalError as e:
        sys.exit(f"database not reachable: {e}\nStart it with: docker compose up -d")
    except (ValueError, RuntimeError, llm.LLMError) as e:  # a book not loaded, .env incomplete, Ollama down
        sys.exit(str(e))
