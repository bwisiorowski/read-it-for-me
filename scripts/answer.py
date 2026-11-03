import functools
import json
import re
import time
from pathlib import Path

import psycopg

import db
import llm
from eval_search import normalize
from retrieval import retrieve

CLEAN_DIR = Path(__file__).resolve().parents[1] / "data" / "clean"
REFUSALS = {"en": "The book does not say.", "pl": "Książka o tym nie mówi."}
POLISH_LETTERS = re.compile(r"[ąćęłńóśźżĄĆĘŁŃÓŚŹŻ]")  # shortcut: a Polish question without them gets English
SYSTEM = (
    "You answer questions about a book using only the numbered excerpts from it that you are given.\n"
    "If the excerpts contain the answer, set in_book to true and write the answer as sentences. For each sentence "
    "give cites, the numbers of the excerpts it comes from, and quote, words copied exactly from one of those "
    "excerpts that support it. For example: "
    '{"in_book": true, "sentences": [{"text": "The letter came in the morning.", "cites": [2], '
    '"quote": "the letter was brought at eight"}]}\n'
    "If the excerpts don't contain the answer, set in_book to false and give no sentences.\n"
    "Never answer with what the excerpts leave out, such as \"the exact number is not given\": "
    "set in_book to false instead.\n"
    "Write the sentences in the language of the question, and copy the quotes as they are in the excerpts."
)
SCHEMA = {
    "type": "object",
    "properties": {
        "in_book": {"type": "boolean"},
        "sentences": {"type": "array", "items": {
            "type": "object",
            "properties": {"text": {"type": "string"}, "cites": {"type": "array", "items": {"type": "integer"}},
                           "quote": {"type": "string"}},
            "required": ["text", "cites", "quote"],
        }},
    },
    "required": ["in_book", "sentences"],
}


def page_name(page: dict) -> str:
    """How a page is cited: its PDF label, else its printed number, else its position in the PDF."""
    if page.get("page_label"):
        return page["page_label"]
    if page.get("printed_page") is not None:
        return str(page["printed_page"])
    return str(page["page_index"] + 1)


@functools.cache
def page_names(book: str) -> dict[int, str]:
    """page_index -> the name a citation shows, for every page of a clean book."""
    data = json.loads((CLEAN_DIR / f"{book}.json").read_text(encoding="utf-8"))
    return {page["page_index"]: page_name(page) for page in data["pages"]}


def pages_text(names: list[str]) -> str:
    return ("page " if len(names) == 1 else "pages ") + ", ".join(names)


def build_prompt(question: str, excerpts: list[dict], names: dict[int, str]) -> str:
    """The excerpts as [1]..[k], each with its chapter and pages, then the question."""
    parts = []
    for n, excerpt in enumerate(excerpts, 1):
        where = pages_text([names[i] for i in excerpt["pages"]])
        head = f"[{n}] {excerpt['chapter']}, {where}" if excerpt["chapter"] else f"[{n}] {where}"
        parts.append(f"{head}\n{excerpt['text']}")
    parts.append(f"Question: {question}")
    return "\n\n".join(parts)


def parse(reply: str) -> dict | None:
    """The reply as {in_book, sentences}, or None if it isn't JSON of the schema's shape."""
    try:
        data = json.loads(reply)
    except json.JSONDecodeError:
        return None
    if not (isinstance(data, dict) and isinstance(data.get("in_book"), bool)
            and isinstance(data.get("sentences"), list)):
        return None
    for s in data["sentences"]:
        if not (isinstance(s, dict) and isinstance(s.get("text"), str) and isinstance(s.get("quote"), str)
                and isinstance(s.get("cites"), list) and all(type(n) is int for n in s["cites"])):
            return None
    return data


def check(reply: str, excerpts: list[dict], names: dict[int, str], question: str) -> dict:
    """The reply rendered with [n] after each sentence, its citations mapped to real pages, and what's wrong with it."""
    data = parse(reply)
    if data is None:
        return {"answer": reply, "refused": False, "citations": [], "sentences": [],
                "problems": ["invalid JSON: the reply doesn't match the schema"]}
    if not data["in_book"]:
        refusal = REFUSALS["pl" if POLISH_LETTERS.search(question) else "en"]
        return {"answer": refusal, "refused": True, "citations": [], "sentences": [], "problems": []}
    problems, parts = [], []
    for s in data["sentences"]:
        problems += [f"[{n}] is not an excerpt number, they run 1-{len(excerpts)}"
                     for n in s["cites"] if not 1 <= n <= len(excerpts)]
        cited = [n for n in s["cites"] if 1 <= n <= len(excerpts)]
        marks = "".join(f"[{n}]" for n in cited)
        if not cited:
            problems.append(f"sentence without a citation: {s['text']}")
        elif not s["quote"].strip():
            problems.append(f"sentence without a quote: {s['text']}")
        elif not any(normalize(s["quote"]) in normalize(excerpts[n - 1]["text"]) for n in cited):
            problems.append(f"quote not found in {marks}: {s['quote']}")
        parts.append(f"{s['text'].strip()} {marks}".strip())
    numbers = list(dict.fromkeys(n for s in data["sentences"] for n in s["cites"] if 1 <= n <= len(excerpts)))
    if not numbers:
        problems.append("the answer cites no excerpt")
    citations = [{"n": n, "pages": [names[i] for i in excerpts[n - 1]["pages"]], "chapter": excerpts[n - 1]["chapter"]}
                 for n in numbers]
    return {"answer": " ".join(parts), "refused": False, "citations": citations, "sentences": data["sentences"],
            "problems": problems}


def answer(question: str, book: str, k: int = 8, conn: psycopg.Connection | None = None) -> dict:
    """Answer from a book's k best chunks: {answer, refused, citations, sentences, problems, timing, excerpts}.

    The model cites excerpt numbers, never pages, so it can't invent a page: the code maps each number to its chunk's pages.
    """
    if conn is None:
        with db.connect() as conn:
            return answer(question, book, k, conn)
    start = time.perf_counter()
    excerpts = retrieve(question, book, k, conn)
    retrieved = time.perf_counter()
    names = page_names(book)
    prompt = build_prompt(question, excerpts, names)
    reply = llm.generate(prompt, system=SYSTEM, temperature=0.0, max_tokens=1000, schema=SCHEMA)
    done = time.perf_counter()
    timing = {"retrieve": retrieved - start, "generate": done - retrieved, "total": done - start}
    return {**check(reply, excerpts, names, question), "timing": timing, "excerpts": excerpts}
