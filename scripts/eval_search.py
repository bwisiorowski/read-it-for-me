import json
import sys
from pathlib import Path

import numpy as np

import llm

ROOT = Path(__file__).resolve().parents[1]
EMB_DIR = ROOT / "data" / "emb"
QUESTIONS_PATH = ROOT / "eval" / "questions.json"
KS = (1, 3, 10)
COLUMNS = [(by, k) for by in ("page", "evidence") for k in KS]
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


def evaluate(questions: list[dict], units: list[dict], vectors: np.ndarray, queries) -> list[dict]:
    """Search each question's own book; record the rank of its first page hit and first evidence hit."""
    results = []
    for q, query in zip(questions, queries):
        rows = [i for i, unit in enumerate(units) if unit["book"] == q["book"]]
        ranked = [units[rows[j]] for j in top_rows(query, vectors[rows], max(KS))]
        results.append({"question": q, "top": ranked[0],
                        "page": first_hit(ranked, lambda unit: page_match(unit, q)),
                        "evidence": first_hit(ranked, lambda unit: evidence_match(unit, q))})
    return results


def hit_counts(results: list[dict]) -> dict:
    """How many results hit within each k, by page and by evidence."""
    return {(by, k): sum(r[by] is not None and r[by] <= k for r in results) for by, k in COLUMNS}


def table_row(label: str, results: list[dict]) -> str:
    counts = hit_counts(results)
    return f"  {label:34} {len(results):4}" + "".join(f"{counts[column]:>9}" for column in COLUMNS)


HEADER = f"  {'':34} {'n':>4}" + "".join(f"{f'{by[:4]}@{k}':>9}" for by, k in COLUMNS)


def report(name: str, units: list[dict], results: list[dict]) -> None:
    """Print hit counts overall, per book and per question type, then the misses at the largest k."""
    print(f"\n== {name}: {len(units)} units, {llm.EMBED_MODEL}")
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


def main(names: list[str]) -> None:
    questions = [q for q in json.loads(QUESTIONS_PATH.read_text(encoding="utf-8")) if q["evidence"]]
    indexes = {name: load_index(EMB_DIR / f"{name}.json", llm.EMBED_MODEL) for name in names}
    queries = llm.embed([q["question"] for q in questions])
    summary = []
    for name, (units, vectors) in indexes.items():
        results = evaluate(questions, units, vectors, queries)
        report(name, units, results)
        summary.append(table_row(f"{name} ({len(units)} units)", results))
    print(f"\n== comparison, {len(questions)} questions with evidence")
    print(HEADER)
    print("\n".join(summary))


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit("usage: python scripts/eval_search.py paragraphs [pages ...]")
    try:
        main(sys.argv[1:])
    except (ValueError, OSError, llm.LLMError) as e:  # a wrong or missing index, or Ollama down
        sys.exit(str(e))
