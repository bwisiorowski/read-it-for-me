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


def load_raw(path: Path) -> dict:
    """Read a raw book JSON and refuse other schema versions."""
    data = json.loads(path.read_text(encoding="utf-8"))
    # shortcut: a JSON file whose top level isn't an object crashes here with AttributeError, add a type check if other files land in data/raw
    version = data.get("schema_version")
    if version != SCHEMA_VERSION:
        raise ValueError(f"schema_version {version}, expected {SCHEMA_VERSION}. Re-run extract_pages.py.")
    return data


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


def font_stats(pages: list[dict], size: float) -> dict:
    """Margin, indent and normal line gap of the non-bold lines in one font size, over the whole book."""
    by_page = [[line for line in reading_order(p["lines"]) if line["size"] == size and not line["bold"]] for p in pages]
    xs = [line["x0"] for page in by_page for line in page]
    gaps = [round(b["y0"] - a["y0"], 1) for page in by_page for a, b in zip(page, page[1:])]
    margin = most_common(xs)
    indent = most_common(x for x in xs if x > margin + MIN_INDENT)
    share = sum(abs(x - indent) <= INDENT_TOLERANCE for x in xs) / len(xs) if indent else 0.0
    if share < MIN_INDENT_SHARE:
        indent = None
    return {"size": size, "lines": len(xs), "margin": margin, "indent": indent,
            "indent_share": round(share, 2), "line_gap": most_common(gaps)}


def book_stats(data: dict) -> dict:
    """Stats for the body font and for the most common smaller font (letters in White Nights)."""
    sizes = [line["size"] for p in data["pages"] for line in p["lines"] if not line["bold"]]
    body_size = most_common(sizes)
    if body_size is None:
        raise ValueError("no text lines (scanned PDF?)")
    letter_size = most_common(s for s in sizes if s < body_size)
    stats = {"body": font_stats(data["pages"], body_size)}
    if letter_size:
        stats["letter"] = font_stats(data["pages"], letter_size)
    return stats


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


def print_summary(data: dict, stats: dict, kinds: list[str]) -> None:
    """Print the book stats and page kinds."""
    print(data["source"])
    for name, s in stats.items():
        indent = f"{s['indent']} ({s['indent_share']:.0%} of lines)" if s["indent"] else "none"
        print(f"  {name + ':':13} size {s['size']}, margin {s['margin']}, indent {indent}, "
              f"line gap {s['line_gap']}, {s['lines']} lines")
    if not stats["body"]["indent"]:
        print("  WARNING: no paragraph indent found in the body font")
    for kind in ("blank", "toc", "front_matter", "body"):
        print(f"  {kind + ':':13} {[i for i, k in enumerate(kinds) if k == kind]}")
    chapters = chapter_starts(data)
    print(f"  {'chapters:':13} {chapters}")
    if not chapters:
        print("  WARNING: no bookmark matched a chapter page, so title and contents pages count as body")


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
