import functools
import json
import re
import time
from pathlib import Path

import psycopg

from rag import db, llm
from rag.chunk import sentence_cuts
from rag.retrieval import retrieve

CLEAN_DIR = Path(__file__).resolve().parents[1] / "data" / "clean"
DEFAULT_K = 8  # excerpts per question
NOT_IN_BOOK = "NOT_IN_BOOK"
REFUSALS = {"en": "The book does not say.", "pl": "Książka o tym nie mówi."}
POLISH_LETTERS = re.compile(r"[ąćęłńóśźżĄĆĘŁŃÓŚŹŻ]")  # shortcut: a Polish question without them gets English
SYSTEM = (
    "You answer questions about a book using only the numbered excerpts from it that you are given.\n"
    "After every sentence, put the number of the excerpt it comes from in square brackets, like this: "
    "The letter came in the morning [2]. She read it twice [2][5].\n"
    f"If the excerpts don't contain the answer, reply with exactly {NOT_IN_BOOK} and nothing else.\n"
    "Never answer with what the excerpts leave out, such as \"the exact number is not given\": "
    f"reply {NOT_IN_BOOK} instead.\n"
    "Answer in the language of the question."
)
CITATION = re.compile(r"\[(\d+(?:\s*,\s*\d+)*)\]")  # [2] or [1, 3]
CITED_AFTER_STOP = re.compile(r"([.?!…][”’\"')]*)((?:\s*\[\d+(?:\s*,\s*\d+)*\])+)")  # long. [2] -> long [2].
TITLE = re.compile(r"\b(?:Mr|Mrs|Dr|St|[A-Z])\.\s*$")  # shortcut: English titles and initials, add others as needed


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


def span_text(first: str, last: str) -> str:
    """A page range: page 4, or pages 4-15."""
    return f"page {first}" if first == last else f"pages {first}-{last}"


def cited_pages(excerpt: dict, names: dict[int, str]) -> list[str]:
    """The page names a citation shows: every page of a chunk, the first and last of a summary's range."""
    pages = [names[i] for i in excerpt["pages"]]
    return list(dict.fromkeys([pages[0], pages[-1]])) if excerpt.get("summary") else pages


def summary_label(chapter: str | None, level: str, pages: list[str]) -> str:
    """How a summary excerpt or citation is named: Summary of Second Night, pages 27-40."""
    return f"Summary of {chapter or ('the book' if level == 'book' else 'the opening pages')}, " \
           f"{span_text(pages[0], pages[-1])}"


def build_prompt(question: str, excerpts: list[dict], names: dict[int, str]) -> str:
    """The excerpts as [1]..[k], each with its chapter and pages or as a summary of a page range, then the question."""
    parts = []
    for n, excerpt in enumerate(excerpts, 1):
        pages = cited_pages(excerpt, names)
        if excerpt.get("summary"):
            head = f"[{n}] {summary_label(excerpt['chapter'], excerpt['summary'], pages)}"
        elif excerpt["chapter"]:
            head = f"[{n}] {excerpt['chapter']}, {pages_text(pages)}"
        else:
            head = f"[{n}] {pages_text(pages)}"
        parts.append(f"{head}\n{excerpt['text']}")
    parts.append(f"Question: {question}")
    return "\n\n".join(parts)


def sentences(text: str) -> list[str]:
    """The text cut into sentences, with a citation written after a full stop counted for the sentence before it."""
    text = CITED_AFTER_STOP.sub(r"\2\1", text)
    cuts = [cut for cut in sentence_cuts(text) if not TITLE.search(text[:cut])]
    return [s for s in (text[a:b].strip() for a, b in zip([0, *cuts], [*cuts, len(text)])) if s]


def check(reply: str, excerpts: list[dict], names: dict[int, str], question: str) -> dict:
    """The reply's citations mapped to their excerpts' real pages, and what's wrong with them."""
    if NOT_IN_BOOK in reply:  # the model's verdict even after a hedge, and the raw marker never reaches the user
        refusal = REFUSALS["pl" if POLISH_LETTERS.search(question) else "en"]
        return {"answer": refusal, "refused": True, "citations": [], "problems": []}
    numbers = list(dict.fromkeys(int(n) for group in CITATION.findall(reply) for n in group.split(",")))
    problems = [f"[{n}] is not an excerpt number, they run 1-{len(excerpts)}"
                for n in numbers if not 1 <= n <= len(excerpts)]
    problems += [f"sentence without a citation: {s}" for s in sentences(reply) if not CITATION.search(s)]
    cited = [n for n in numbers if 1 <= n <= len(excerpts)]
    if not cited:
        problems.append("the answer cites no excerpt")
    citations = []
    for n in cited:
        excerpt = excerpts[n - 1]
        citation = {"n": n, "pages": cited_pages(excerpt, names), "chapter": excerpt["chapter"]}
        if excerpt.get("summary"):
            citation["summary"] = excerpt["summary"]
        citations.append(citation)
    return {"answer": reply, "refused": False, "citations": citations, "problems": problems}


def answer(question: str, book: str, k: int = DEFAULT_K, conn: psycopg.Connection | None = None,
           mode: str = "vector", use_summaries: bool = False) -> dict:
    """Answer from a book's k best chunks, found by retrieve() in mode: {answer, refused, citations, problems, timing}.

    use_summaries adds up to 2 chapter or book summaries after the k chunks, cited with their page range.
    The model cites excerpt numbers, never pages, so it can't invent a page: the code maps each number to its
    chunk's pages.
    """
    if conn is None:
        with db.connect() as conn:
            return answer(question, book, k, conn, mode, use_summaries)
    start = time.perf_counter()
    excerpts = retrieve(question, book, k, conn, mode=mode, use_summaries=use_summaries)
    retrieved = time.perf_counter()
    names = page_names(book)
    prompt = build_prompt(question, excerpts, names)
    reply = llm.generate(prompt, system=SYSTEM, temperature=0.0, max_tokens=600).strip()
    done = time.perf_counter()
    timing = {"retrieve": retrieved - start, "generate": done - retrieved, "total": done - start}
    return {**check(reply, excerpts, names, question), "timing": timing, "excerpts": excerpts}
