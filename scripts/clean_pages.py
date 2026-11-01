import json
import re
import sys
from collections import Counter
from pathlib import Path

SCHEMA_VERSION = 2  # raw JSON version this script reads
PAGE_NUMBER = re.compile(r"\d+|[ivxlcdm]+", re.IGNORECASE)  # 12, xiv
MIN_INDENT = 3.0  # an indent must be at least this far right of the margin
INDENT_TOLERANCE = 2.0  # x distance that still counts as "at the indent"
MIN_INDENT_SHARE = 0.05  # indent must appear on at least this share of lines
CENTER_TOLERANCE = 3.0  # points a heading's center may be off the page center
DROPCAP_FACTOR = 3  # drop caps are 5x the body size here; the title page is only 2x
DROPCAP_TEXT = re.compile(r"[“\"‘']?[^\W\d_]")  # one letter after an optional opening quote: I, “W


def load_raw(path: Path) -> dict:
    """Read a raw book JSON and refuse other schema versions."""
    data = json.loads(path.read_text(encoding="utf-8"))
    # shortcut: a JSON file whose top level isn't an object crashes here with AttributeError, add a type check if other files land in data/raw
    version = data.get("schema_version")
    if version != SCHEMA_VERSION:
        raise ValueError(f"schema_version {version}, expected {SCHEMA_VERSION}. Re-run extract_pages.py.")
    return data


def chars(text: str) -> list[str]:
    """Sorted non-whitespace characters, to check that cleaning loses or adds nothing."""
    return sorted("".join(text.split()))


def reading_order(lines: list[dict]) -> list[dict]:
    """Sort lines top to bottom, then left to right. Replace this for multi-column books."""
    return sorted(lines, key=lambda line: (line["y0"], line["x0"]))


def most_common(values):
    """Return the most common value, or None if there are none."""
    counts = Counter(values).most_common(1)
    return counts[0][0] if counts else None


def is_blank(page: dict) -> bool:
    """True for a page without images whose text is empty or only a page number."""
    text = "".join("".join(line["text"].split()) for line in page["lines"])
    return not page["has_images"] and (not text or PAGE_NUMBER.fullmatch(text) is not None)


def has_line(page: dict, text: str) -> bool:
    """True if one of the page's lines equals text, ignoring case and outer spaces."""
    return any(line["text"].strip().lower() == text.strip().lower() for line in page["lines"])


def book_stats(data: dict) -> dict:
    """Body font size, margin, indent and normal line gap, over the whole book."""
    size = most_common(line["size"] for p in data["pages"] for line in p["lines"] if not line["bold"])
    if size is None:
        raise ValueError("no text lines (scanned PDF?)")
    by_page = [[line for line in reading_order(p["lines"]) if line["size"] == size and not line["bold"]]
               for p in data["pages"]]
    xs = [line["x0"] for page in by_page for line in page]
    gaps = [round(b["y0"] - a["y0"], 1) for page in by_page for a, b in zip(page, page[1:])]
    margin = most_common(xs)
    indent = most_common(x for x in xs if x > margin + MIN_INDENT)
    share = sum(abs(x - indent) <= INDENT_TOLERANCE for x in xs) / len(xs) if indent else 0.0
    if share < MIN_INDENT_SHARE:
        indent = None
    return {"size": size, "lines": len(xs), "margin": margin, "indent": indent,
            "indent_share": round(share, 2), "line_gap": most_common(gaps)}


def chapter_starts(data: dict) -> list[tuple[str, int]]:
    """(title, page_index) of TOC entries whose title is on their target page or the first non-blank page after it."""
    pages = data["pages"]
    starts = []
    for _, title, page in data["toc"]:
        i = page - 1  # TOC pages are 1-based
        while 0 <= i < len(pages) and is_blank(pages[i]) and not has_line(pages[i], title):
            i += 1
        if 0 <= i < len(pages) and has_line(pages[i], title):
            starts.append((title, i))
    return starts


def classify_pages(data: dict) -> list[str]:
    """Return a kind per page: blank, toc, front_matter or body."""
    first_chapter = min((i for _, i in chapter_starts(data)), default=0)
    titles = {title.strip().lower() for _, title, _ in data["toc"]}
    kinds = []
    for p in data["pages"]:
        if is_blank(p) and not any(has_line(p, title) for title in titles):  # a chapter can be titled "IV"
            kinds.append("blank")
        elif p["page_index"] >= first_chapter:
            kinds.append("body")  # textbooks repeat bold "Contents" boxes inside chapters, so no toc check here
        elif any(line["bold"] and "contents" in line["text"].lower() for line in p["lines"]) \
                or sum(line["text"].strip().lower() in titles for line in p["lines"]) >= 2:
            kinds.append("toc")
        else:
            kinds.append("front_matter")  # could mislabel a real preface or introduction
    return kinds


def tag_line(line: dict, stats: dict, page_width: float) -> str:
    """Tag a line as heading, dropcap or body."""
    if line["bold"] and abs((line["x0"] + line["x1"]) / 2 - page_width / 2) <= CENTER_TOLERANCE:
        return "heading"
    if line["size"] >= DROPCAP_FACTOR * stats["size"] and DROPCAP_TEXT.fullmatch("".join(line["text"].split())):
        return "dropcap"
    return "body"


def tag_page(page: dict, stats: dict) -> list[dict]:
    """Copies of the page's lines, each with a "tag" key."""
    return [{**line, "tag": tag_line(line, stats, page["width"])} for line in page["lines"]]


def join_drop_cap(lines: list[dict]) -> list[dict]:
    """Join the drop cap to the first line beside it; lines beside it get their own "margin".

    Expects one page's tagged lines in reading order. Returns new dicts and leaves the input unchanged.
    """
    caps = [i for i, line in enumerate(lines) if line["tag"] == "dropcap"]
    if not caps:
        return lines
    cap = lines[caps[0]]
    beside = [i for i, line in enumerate(lines) if cap["y0"] <= line["y0"] <= cap["y1"] and line["x0"] >= cap["x1"]]
    if not beside:  # broken PDF: nothing to join to, so keep the cap as an ordinary line
        return [{**line, "tag": "body"} if line is cap else line for line in lines]
    margin = lines[beside[0]]["x0"]  # read before the first line's x0 moves to the cap
    result = [dict(line) for line in lines]
    for i in beside:
        result[i]["margin"] = margin  # beside the cap the indent is measured from here (idx 15)
    first = result[beside[0]]
    first["text"] = cap["text"] + first["text"]
    first["x0"] = cap["x0"]
    del result[caps[0]]
    return result


def clean_page(page: dict, stats: dict) -> list[dict]:
    """The cleaning steps so far for one body page: tags, reading order, drop cap joined."""
    return join_drop_cap(reading_order(tag_page(page, stats)))


def print_summary(data: dict, stats: dict, kinds: list[str]) -> None:
    """Print the book stats, page kinds, chapters and tags, and check that cleaning keeps every character."""
    print(data["source"])
    indent = f"{stats['indent']} ({stats['indent_share']:.0%} of lines)" if stats["indent"] else "none"
    print(f"  {'body font:':13} size {stats['size']}, margin {stats['margin']}, indent {indent}, "
          f"line gap {stats['line_gap']}, {stats['lines']} lines")
    if not stats["indent"]:
        print("  WARNING: no paragraph indent found, paragraphs will need the line-gap rule")
    for kind in ("blank", "toc", "front_matter", "body"):
        print(f"  {kind + ':':13} {[i for i, k in enumerate(kinds) if k == kind]}")
    chapters = chapter_starts(data)
    print(f"  {'chapters:':13} {chapters}")
    if not chapters:
        print("  WARNING: no bookmark matched a chapter page, so title and contents pages count as body")
    body = [p for p, kind in zip(data["pages"], kinds) if kind == "body"]
    tags = Counter(line["tag"] for p in body for line in tag_page(p, stats))
    print(f"  {'tags:':13} {dict(tags.most_common())} (body pages)")
    for p in body:
        if chars("".join(line["text"] for line in clean_page(p, stats))) != chars(p["text"]):
            print(f"  WARNING: idx {p['page_index']}: cleaning changed the characters")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit("usage: python scripts/clean_pages.py data/raw/book.json [more.json ...]")
    for arg in sys.argv[1:]:
        path = Path(arg)
        if not path.is_file():
            print(f"skipped, file not found: {path}")
            continue
        try:
            data = load_raw(path)
            stats = book_stats(data)
        except ValueError as e:  # also bad JSON or a non-text file passed by mistake
            sys.exit(f"{path}: {e}")
        print_summary(data, stats, classify_pages(data))
