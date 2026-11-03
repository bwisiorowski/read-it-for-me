import argparse
import json
import sys
from pathlib import Path

import numpy as np
import psycopg

import db
import llm
from retrieval import retrieve

ROOT = Path(__file__).resolve().parents[1]
EMB_DIR = ROOT / "data" / "emb"
QUESTIONS_PATH = ROOT / "eval" / "questions.json"
KS = (1, 3, 10)
EVIDENCE_KS = (1, 3, 5, 8, 10)  # 8 is answer.py's k
COLUMNS = [("page", k) for k in KS] + [("evidence", k) for k in EVIDENCE_KS]
QUOTES = str.maketrans({"“": '"', "”": '"', "„": '"', "‘": "'", "’": "'", "‚": "'"})


def normalize(text: str) -> str:
    """Straight quotes, single spaces, lower case: so a quote matches however its text was typeset."""
    return " ".join(text.translate(QUOTES).split()).lower()


def load_index(path: Path, model: str) -> tuple[list[dict], np.ndarray]:
    """Units and vectors of an index from build_index.py; refuses one built with another embedding model."""
    index = json.loads(path.read_text(encoding="utf-8"))
    if index["model"] != model:
        raise ValueError(f"{path.stem} was built with {index['model']}, not {model}: rebuild it with build_index.py")
    vectors = np.load(path.with_suffix(".npy"))
    if len(vectors) != len(index["units"]):
        raise ValueError(f"{path.stem} has {len(vectors)} vectors for {len(index['units'])} units: rebuild it")
    return index["units"], vectors


def top_rows(query: np.ndarray, vectors: np.ndarray, k: int) -> list[int]:
    """Rows of the k highest dot products, best first."""
    return [int(i) for i in np.argsort(-(vectors @ query), kind="stable")[:k]]


def page_match(unit: dict, question: dict) -> bool:
    return bool(set(unit["pages"]) & set(question["pages"]))


def evidence_match(unit: dict, question: dict) -> bool:
    text = normalize(unit["text"])
    return any(normalize(quote) in text for quote in question["evidence"])


def first_hit(ranked: list, match) -> int | None:
    """Rank, from 1, of the first item that matches, or None."""
    return next((rank for rank, item in enumerate(ranked, 1) if match(item)), None)


def score(question: dict, ranked: list[dict]) -> dict:
    """The rank of the first page hit and the first evidence hit in a question's ranked units."""
    return {"question": question, "top": ranked[0],
            "page": first_hit(ranked, lambda unit: page_match(unit, question)),
            "evidence": first_hit(ranked, lambda unit: evidence_match(unit, question))}


def evaluate(questions: list[dict], units: list[dict], vectors: np.ndarray, queries) -> list[dict]:
    """Search each question's own book in a numpy index and score the ranking."""
    results = []
    for q, query in zip(questions, queries):
        rows = [i for i, unit in enumerate(units) if unit["book"] == q["book"]]
        results.append(score(q, [units[rows[j]] for j in top_rows(query, vectors[rows], max(KS))]))
    return results


def evaluate_db(questions: list[dict], conn: psycopg.Connection) -> list[dict]:
    """Search each question's own book in Postgres with retrieve() and score the ranking."""
    return [score(q, retrieve(q["question"], q["book"], max(KS), conn)) for q in questions]


def hit_counts(results: list[dict]) -> dict:
    """How many results hit within each k, by page and by evidence."""
    return {(by, k): sum(r[by] is not None and r[by] <= k for r in results) for by, k in COLUMNS}


def table_row(label: str, results: list[dict]) -> str:
    counts = hit_counts(results)
    return f"  {label:34} {len(results):4}" + "".join(f"{counts[column]:>9}" for column in COLUMNS)


HEADER = f"  {'':34} {'n':>4}" + "".join(f"{f'{by[:4]}@{k}':>9}" for by, k in COLUMNS)


def report(name: str, size: int, results: list[dict]) -> None:
    """Print hit counts overall, per book and per question type, then the misses at the largest k."""
    print(f"\n== {name}: {size} units, {llm.EMBED_MODEL}")
    print(HEADER)
    print(table_row("all", results))
    for key in ("book", "type"):
        for value in sorted({r["question"][key] for r in results}):
            print(table_row(f"{key} {value}", [r for r in results if r["question"][key] == value]))
    misses = [r for r in results if r["evidence"] is None]
    print(f"\n  no evidence in the top {max(KS)} ({len(misses)}):")
    for r in misses:
        page = f"page hit at {r['page']}" if r["page"] else "page miss"
        top = r["top"]
        print(f"    [{page}] {r['question']['question']}")
        print(f"        top: idx {top['pages']} {' '.join(top['text'].split())[:80]}")


def main(names: list[str], use_db: bool) -> None:
    questions = [q for q in json.loads(QUESTIONS_PATH.read_text(encoding="utf-8")) if q["evidence"]]
    indexes = {name: load_index(EMB_DIR / f"{name}.json", llm.EMBED_MODEL) for name in names}
    queries = llm.embed([q["question"] for q in questions]) if indexes else []
    summary = []
    for name, (units, vectors) in indexes.items():
        results = evaluate(questions, units, vectors, queries)
        report(name, len(units), results)
        summary.append(table_row(f"{name} ({len(units)} units)", results))
    if use_db:
        with db.connect() as conn:
            loaded = ", ".join(row[0] for row in conn.execute("SELECT DISTINCT chunk_settings->>'index' FROM books"))
            size = conn.execute("SELECT count(*) FROM chunks").fetchone()[0]
            results = evaluate_db(questions, conn)
        report(f"db: {loaded}", size, results)
        summary.append(table_row(f"db: {loaded} ({size} units)", results))
    print(f"\n== comparison, {len(questions)} questions with evidence")
    print(HEADER)
    print("\n".join(summary))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Hit@k by page and by evidence for numpy indexes or the database.")
    parser.add_argument("names", nargs="*", help="indexes in data/emb, such as paragraphs chunks2000")
    parser.add_argument("--db", action="store_true", help="also search the chunks loaded in Postgres with retrieve()")
    args = parser.parse_args()
    if not args.names and not args.db:
        parser.error("give index names, --db, or both")
    try:
        main(args.names, args.db)
    except psycopg.OperationalError as e:
        sys.exit(f"database not reachable: {e}\nStart it with: docker compose up -d")
    except (ValueError, OSError, RuntimeError, llm.LLMError) as e:  # a wrong or missing index, Ollama down, no .env
        sys.exit(str(e))
