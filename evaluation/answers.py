import argparse
import json
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import psycopg

from evaluation.judge import judge, supported
from evaluation.search import QUESTIONS_PATH, evidence_match, page_match
from rag import db, llm
from rag.answer import answer
from rag.retrieval import MODES

ROOT = Path(__file__).resolve().parents[1]
RESULTS_DIR = ROOT / "evaluation" / "results"
DEFAULT_K = 8  # answer()'s default
LABEL = re.compile(r"[\w.-]+")  # the label becomes a file name
VERDICTS = ("correct", "partly", "wrong", "refused")
COMPARED = ("verdict", "supported", "good", "refused")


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


def good(row: dict) -> bool:
    """An answerable question is good when judged correct and supported; one the book can't answer when refused."""
    return row["verdict"] == "correct" and row["supported"] if row["answerable"] else row["refused"]


def scoreboard(rows: list[dict]) -> dict:
    """summarize()'s counts, then the verdicts of answerable questions, support, good answers and time."""
    done = [row for row in rows if "error" not in row]
    answerable = [row for row in done if row["answerable"]]
    seconds = sum(row["seconds"] + row["judge_seconds"] for row in done)
    return {**summarize(rows),
            **{f"verdict {verdict}": sum(row["verdict"] == verdict for row in answerable) for verdict in VERDICTS},
            "supported": sum(row["supported"] for row in answerable),
            "good answerable": sum(row["good"] for row in answerable),
            "good unanswerable": sum(row["good"] for row in done if not row["answerable"]),
            "good": sum(row["good"] for row in done),
            "seconds": round(seconds, 1), "seconds per question": round(seconds / len(done), 1) if done else 0.0}


def score_question(question: dict, k: int, conn: psycopg.Connection, mode: str = "vector",
                   use_summaries: bool = False) -> dict:
    """One scoreboard row: the answer, its grade, the judge's verdict, support and whether it's good."""
    row = {"book": question["book"], "type": question["type"], "question": question["question"],
           "expected": question["answer"], "pages": question["pages"], "answerable": bool(question["evidence"])}
    try:
        result = answer(question["question"], question["book"], k=k, conn=conn, mode=mode,
                        use_summaries=use_summaries)
        checks = grade(question, result)
        start = time.perf_counter()
        verdict = judge(question["question"], question["answer"], result["answer"], result["refused"])
        judge_seconds = time.perf_counter() - start
    except llm.LLMError as e:  # an answer cut off at max_tokens, or a judge reply that isn't a verdict
        return {**row, "error": str(e)}
    row.update(answer=result["answer"], refused=result["refused"], citations=result["citations"],
               problems=result["problems"], checks=checks, seconds=round(result["timing"]["total"], 1),
               verdict=verdict["verdict"], reason=verdict["reason"], supported=supported(checks),
               judge_seconds=round(judge_seconds, 1))
    row["good"] = good(row)
    return row


def book_settings(conn: psycopg.Connection) -> dict:
    """Each loaded book's chunk settings, as the books table holds them."""
    return dict(conn.execute("SELECT name, chunk_settings FROM books ORDER BY name").fetchall())


def git_state() -> dict:
    """The commit the code is at, and whether the working tree differs from it."""
    def git(*args: str) -> str:
        return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()
    # saved results are outputs, not code: one run's file mustn't mark the next run as uncommitted
    status = git("status", "--porcelain", "--", ".", ":(exclude)evaluation/results")
    return {"commit": git("rev-parse", "HEAD"), "uncommitted_changes": bool(status)}


def run(label: str, k: int = DEFAULT_K, force: bool = False, mode: str = "vector",
        use_summaries: bool = False) -> dict:
    """Answer, grade and judge every eval question, print the scoreboard and save it to evaluation/results/<label>.json."""
    if not LABEL.fullmatch(label):
        raise ValueError(f"label {label!r}: use only letters, digits, '.', '-' and '_'")
    path = RESULTS_DIR / f"{label}.json"
    if path.exists() and not force:
        raise ValueError(f"{path} exists: pick another label, or pass --force to overwrite it")
    questions = json.loads(QUESTIONS_PATH.read_text(encoding="utf-8"))
    rows = []
    with db.connect() as conn:
        # read before the first question, so a long run can't fail at the end over its settings
        settings = {"k": k, "mode": mode, "summaries": use_summaries, "chat_model": llm.CHAT_MODEL,
                    "embed_model": llm.EMBED_MODEL, "chunks": book_settings(conn), "git": git_state()}
        for n, question in enumerate(questions, 1):
            row = score_question(question, k, conn, mode, use_summaries)
            rows.append(row)
            status = f"ERROR {row['error']}" if "error" in row else f"{'good' if row['good'] else '    '} {row['verdict']:8}"
            print(f"{n:2}. {status} {question['question']}")
    results = {"label": label, "created": datetime.now(timezone.utc).isoformat(timespec="seconds"),
               "settings": settings, "summary": scoreboard(rows), "rows": rows}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    print()
    for name, count in results["summary"].items():
        print(f"  {name + ':':50} {count}")
    print(f"saved to {path}")
    return results


def changed_questions(a: dict, b: dict) -> list[dict]:
    """The questions, matched by text, whose verdict, support, goodness or refusal differs between two runs."""
    rows_a = {row["question"]: row for row in a["rows"]}
    rows_b = {row["question"]: row for row in b["rows"]}
    changed = []
    for text in dict.fromkeys([*rows_a, *rows_b]):  # a question in one run only changes from or to nothing
        row_a, row_b = rows_a.get(text, {}), rows_b.get(text, {})
        changes = {field: (row_a.get(field), row_b.get(field)) for field in COMPARED
                   if row_a.get(field) != row_b.get(field)}
        if changes:
            changed.append({"question": text, "book": (row_a or row_b).get("book"), "changes": changes,
                            "answers": (row_a.get("answer"), row_b.get("answer"))})
    return changed


def shorten(text: str | None) -> str:
    return " ".join(text.split())[:100] if text else "-"


def compare(label_a: str, label_b: str) -> None:
    """Print two saved runs' summaries side by side, then every question whose grades changed. No database, no model."""
    a, b = (json.loads((RESULTS_DIR / f"{label}.json").read_text(encoding="utf-8")) for label in (label_a, label_b))
    print(f"\n  {'':50} {label_a:>12} {label_b:>12}")
    for key in dict.fromkeys([*a["summary"], *b["summary"]]):
        print(f"  {key + ':':50} {a['summary'].get(key, '-')!s:>12} {b['summary'].get(key, '-')!s:>12}")
    changed = changed_questions(a, b)
    print(f"\n  changed questions ({len(changed)}):")
    for c in changed:
        print(f"    [{c['book']}] {c['question']}")
        print("        " + "; ".join(f"{field}: {old} -> {new}" for field, (old, new) in c["changes"].items()))
        for label, text in zip((label_a, label_b), c["answers"]):
            print(f"        {label}: {shorten(text)}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Score every eval question into evaluation/results, or compare two runs.")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--label", help="name of this run, saved to evaluation/results/<label>.json")
    mode.add_argument("--compare", nargs=2, metavar=("A", "B"), help="two saved runs to compare, by label")
    parser.add_argument("--k", type=int, default=DEFAULT_K, help=f"excerpts per question, default {DEFAULT_K}")
    parser.add_argument("--force", action="store_true", help="overwrite a saved run with the same label")
    parser.add_argument("--mode", choices=MODES, default="vector", help="retrieval mode, default vector")
    parser.add_argument("--summaries", action="store_true", help="add up to 2 chapter or book summaries after the k chunks")
    return parser


def main(argv: list[str] | None = None) -> None:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.k < 1:
        parser.error("--k must be at least 1")
    try:
        if args.compare:
            compare(*args.compare)
        else:
            run(args.label, args.k, args.force, args.mode, args.summaries)
    except psycopg.OperationalError as e:
        sys.exit(f"database not reachable: {e}\nStart it with: docker compose up -d")
    except (ValueError, RuntimeError, OSError, subprocess.CalledProcessError) as e:  # a missing run, no .env, Ollama
        sys.exit(str(e))


if __name__ == "__main__":
    main()
