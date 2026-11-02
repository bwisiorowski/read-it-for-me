import json
import sys
import time
from pathlib import Path

import numpy as np

import llm

ROOT = Path(__file__).resolve().parents[1]
CLEAN_DIR = ROOT / "data" / "clean"
QUESTIONS_PATH = ROOT / "eval" / "questions.json"
MATRIX_PAGES = {  # few pages: the table has a column per paragraph
    "white_nights": [20, 21, 22, 55],
    "when_the_sleeper_wakes": [41, 42, 259],
}
SEARCH_PAGES = {  # every page eval/questions.json expects, so each question competes with the others pages
    "white_nights": [7, 8, 11, 12, 16, 20, 21, 22, 27, 29, 32, 53, 54, 55],
    "when_the_sleeper_wakes": [6, 7, 8, 15, 20, 30, 31, 33, 41, 42, 61, 62, 72, 81, 82, 99, 104, 114, 115, 154, 258,
                               259],
}
TOP_K = 3
TIMED_PARAGRAPHS = 100
SNIPPET = 70  # characters of a paragraph to print


def load_book(path: Path) -> list[dict]:
    """The paragraph blocks on a book's body pages, as {"page", "n", "text"}."""
    data = json.loads(path.read_text(encoding="utf-8"))
    paragraphs = []
    for page in data["pages"]:
        if page["kind"] == "body":
            texts = [block["text"] for block in page["blocks"] if block["type"] == "paragraph"]
            paragraphs += [{"page": page["page_index"], "n": n, "text": text} for n, text in enumerate(texts)]
    return paragraphs


def on_pages(paragraphs: list[dict], pages: list[int]) -> list[dict]:
    """The paragraphs on the listed pages."""
    return [p for p in paragraphs if p["page"] in pages]


def label(paragraph: dict) -> str:
    """Page and paragraph number, like 259.4."""
    return f"{paragraph['page']}.{paragraph['n']}"


def top_matches(query: np.ndarray, vectors: np.ndarray, k: int) -> list[tuple[int, float]]:
    """(row, cosine similarity) of the k best rows. Expects L2-normalized vectors."""
    scores = vectors @ query
    return [(int(i), float(scores[i])) for i in np.argsort(-scores)[:k]]


def matrix_table(labels: list[str], scores: np.ndarray) -> str:
    """Scores as a text table with a row and a column per label."""
    width = max(max(map(len, labels)), 4) + 2
    lines = [" " * width + "".join(f"{name:>{width}}" for name in labels)]
    for name, row in zip(labels, scores):
        lines.append(f"{name:>{width}}" + "".join(f"{score:>{width}.2f}" for score in row))
    return "\n".join(lines)


def show_vector(text: str) -> None:
    """Print the size and norm of one vector as Ollama returns it, before embed() normalizes it."""
    raw = np.array(llm.post("/embeddings", {"model": llm.EMBED_MODEL, "input": [text]})["data"][0]["embedding"])
    print(f"model {llm.EMBED_MODEL}, dim {raw.size}, norm of the raw vector {np.linalg.norm(raw):.6f}")


def show_matrix(name: str, paragraphs: list[dict]) -> None:
    """Print the cosine similarity of every pair of paragraphs."""
    print(f"\n{name}")
    for p in paragraphs:
        print(f"  {label(p):>6}  {p['text'][:SNIPPET]}")
    vectors = llm.embed([p["text"] for p in paragraphs])
    print(matrix_table([label(p) for p in paragraphs], vectors @ vectors.T))


def show_search(name: str, paragraphs: list[dict], questions: list[dict]) -> None:
    """Print each question's best paragraphs, with * on a page the question expects."""
    print(f"\n{name}: {len(paragraphs)} paragraphs")
    vectors = llm.embed([p["text"] for p in paragraphs])
    for q, query in zip(questions, llm.embed([q["question"] for q in questions])):
        print(f"\n{q['question']}  (expected {q['pages']})")
        for rank, (i, score) in enumerate(top_matches(query, vectors, TOP_K), 1):
            p = paragraphs[i]
            mark = "*" if p["page"] in q["pages"] else " "
            print(f"  {rank}. {score:.3f} {mark} idx {p['page']:<4} {p['text'][:SNIPPET]}")


def show_timing(texts: list[str]) -> None:
    """Print how long the texts take as one request each and in batches."""
    start = time.perf_counter()
    for text in texts:
        llm.embed([text])
    one_each = time.perf_counter() - start
    start = time.perf_counter()
    llm.embed(texts)
    batched = time.perf_counter() - start
    print(f"{len(texts)} paragraphs, {sum(map(len, texts))} characters")
    print(f"  one request each:     {one_each:6.2f} s, {len(texts) / one_each:6.1f} paragraphs/s")
    print(f"  batches of {llm.BATCH_SIZE}:        {batched:6.2f} s, {len(texts) / batched:6.1f} paragraphs/s")
    print(f"  batches are {one_each / batched:.1f}x faster")


def main() -> None:
    books = {path.stem: load_book(path) for path in sorted(CLEAN_DIR.glob("*.json"))}
    questions = json.loads(QUESTIONS_PATH.read_text(encoding="utf-8"))
    every_paragraph = [p for paragraphs in books.values() for p in paragraphs]

    print("== 1. One vector")
    show_vector(every_paragraph[0]["text"])
    print("\n== 2. Cosine similarity")
    for name, pages in MATRIX_PAGES.items():
        show_matrix(name, on_pages(books[name], pages))
    print("\n== 3. Questions")
    for name, pages in SEARCH_PAGES.items():
        show_search(name, on_pages(books[name], pages), [q for q in questions if q["book"] == name])
    print("\n== 4. Timing")
    show_timing([p["text"] for p in every_paragraph[:TIMED_PARAGRAPHS]])


if __name__ == "__main__":
    try:
        main()
    except llm.LLMError as e:
        sys.exit(str(e))
