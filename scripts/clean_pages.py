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
MIN_TOC_ENTRIES = 2  # one title on a page is just a heading
MIN_TOC_SHARE = 1 / 3  # share of a page's lines that must be entries; wrapped entries take two lines
GUTENBERG_MARKER = re.compile(r"\*\*\*\s*(START|END) OF (?:THE|THIS) PROJECT GUTENBERG", re.IGNORECASE)
NUMBER_LINE = re.compile(r"\W*(\d+)\W*")  # 12, - 12 -, [12]
ROW_TOLERANCE = 2.0  # y distance that still counts as the same row
MIN_FURNITURE_PAGES = 3  # a header or page offset needs at least this many pages
MIN_FURNITURE_SHARE = 0.25  # and this share of the book, which a repeated line of dialogue never reaches
PARAGRAPH_GAP = 1.2  # a y0 gap over this many line gaps starts a paragraph; Sleeper's real ones are 1.21x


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


def norm(text: str) -> str:
    """Lowercase text with whitespace runs collapsed, to compare headings with bookmark titles."""
    return " ".join(text.split()).lower()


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


def edge_lines(page: dict) -> list[dict]:
    """Lines in the page's top and bottom rows, where headers and page numbers sit."""
    lines = reading_order(page["lines"])
    return [line for line in lines if abs(line["y0"] - lines[0]["y0"]) <= ROW_TOLERANCE
            or abs(line["y0"] - lines[-1]["y0"]) <= ROW_TOLERANCE]


def printed_number(line: dict) -> int | None:
    """The number a line consists of, or None."""
    match = NUMBER_LINE.fullmatch(line["text"])
    return int(match[1]) if match else None


def find_furniture(pages: list[dict]) -> tuple[int | None, set[str]]:
    """Return k, where printed page number = page_index + k (None if the book has none), and the header texts."""
    offsets, texts = Counter(), Counter()
    for p in pages:
        edge = edge_lines(p)
        offsets.update({printed_number(line) - p["page_index"] for line in edge if printed_number(line) is not None})
        texts.update({norm(line["text"]) for line in edge})
    need = max(MIN_FURNITURE_PAGES, MIN_FURNITURE_SHARE * sum(bool(p["lines"]) for p in pages))
    # shortcut: one k per book, so numbers after unnumbered plates stay, use one k per stretch if a book has those
    k, count = offsets.most_common(1)[0] if offsets else (None, 0)
    # shortcut: chapter-title headers repeat too rarely and stay, lower the share if a book has them
    return (k if count >= need else None), {text for text, n in texts.items() if n >= need}


def remove_furniture(data: dict) -> dict:
    """Copy of data with page numbers (kept as printed_page) and repeated headers moved from "lines" to "removed"."""
    k, headers = find_furniture(data["pages"])
    pages = []
    for p in data["pages"]:
        edge = edge_lines(p)
        numbers = [] if k is None else [line for line in edge if printed_number(line) == p["page_index"] + k]
        removed = numbers + [line for line in edge if norm(line["text"]) in headers and line not in numbers]
        pages.append({**p, "lines": [line for line in p["lines"] if line not in removed], "removed": removed,
                      "printed_page": p["page_index"] + k if numbers else None})
    return {**data, "page_offset": k, "headers": headers, "pages": pages}


def heading_texts(page: dict, stats: dict) -> set[str]:
    """Normalized headings of a page, with wrapped headings as one."""
    lines = join_wrapped_headings(reading_order(tag_page(page, stats)))
    return {norm(line["text"]) for line in lines if line["tag"] == "heading"}


def is_contents(page: dict, titles: list[str]) -> bool:
    """True if a good share of the page's lines are bookmark titles, which may wrap or end in a page number."""
    text = "\n".join(line["text"] for line in reading_order(page["lines"]))
    patterns = [r"\s+".join(map(re.escape, title.split())) for title in titles]
    entries = sum(re.search(rf"^\W*{p}[\s.\d]*$", text, re.IGNORECASE | re.MULTILINE) is not None for p in patterns)
    return entries >= MIN_TOC_ENTRIES and entries >= MIN_TOC_SHARE * len(page["lines"])


def gutenberg_range(pages: list[dict]) -> tuple[int, int]:
    """First and last page of the book itself by the Gutenberg markers; all pages if there are none."""
    start, end = 0, len(pages) - 1
    for p in pages:
        for n, line in enumerate(reading_order(p["lines"])):
            marker = GUTENBERG_MARKER.search(line["text"])
            if marker and marker[1].upper() == "START":
                start = p["page_index"]
            elif marker:
                # shortcut: lines below the marker stay on a page with text above it, cut them if a book does that
                end = p["page_index"] if n else p["page_index"] - 1
    return start, end


def contents_pages(data: dict) -> set[int]:
    """Indexes of the contents pages inside the Gutenberg markers."""
    start, end = gutenberg_range(data["pages"])
    titles = [title for _, title, _ in data["toc"]]
    return {p["page_index"] for p in data["pages"][start:end + 1] if is_contents(p, titles)}


def text_range(data: dict) -> tuple[int, int]:
    """First and last page chapters can be on: after the contents, inside the Gutenberg markers."""
    start, end = gutenberg_range(data["pages"])
    return max(contents_pages(data), default=start - 1) + 1, end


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


def chapter_starts(data: dict, stats: dict) -> list[tuple[str, int]]:
    """(title, page_index) of level-1 TOC entries that are a heading on their target page or the first non-blank page after it."""
    pages = data["pages"]
    first, last = text_range(data)
    starts = []
    for level, title, page in data["toc"]:
        if level != 1:
            continue
        i = page - 1  # TOC pages are 1-based
        while 0 <= i < len(pages) and is_blank(pages[i]) and norm(title) not in heading_texts(pages[i], stats):
            i += 1
        if first <= i <= last and norm(title) in heading_texts(pages[i], stats):
            starts.append((title, i))
    return starts


def classify_pages(data: dict, stats: dict) -> list[str]:
    """Return a kind per page: blank, toc, front_matter, body or back_matter."""
    first, last = text_range(data)
    toc = contents_pages(data)
    chapters = {i for _, i in chapter_starts(data, stats)}
    first_chapter = min(chapters, default=first)
    kinds = []
    for p in data["pages"]:
        i = p["page_index"]
        if is_blank(p) and i not in chapters:  # a chapter can be titled "IV"
            kinds.append("blank")
        elif i > last:
            kinds.append("back_matter")
        elif i in toc:
            kinds.append("toc")
        elif i >= first_chapter:
            kinds.append("body")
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
    """Join the drop cap to the first line beside it.

    Expects one page's tagged lines in reading order. Returns new dicts and leaves the input unchanged.
    """
    caps = [i for i, line in enumerate(lines) if line["tag"] == "dropcap"]
    if not caps:
        return lines
    cap = lines[caps[0]]
    beside = [i for i, line in enumerate(lines) if cap["y0"] <= line["y0"] <= cap["y1"] and line["x0"] >= cap["x1"]]
    if not beside:  # broken PDF: nothing to join to, so keep the cap as an ordinary line
        return [{**line, "tag": "body"} if line is cap else line for line in lines]
    result = [dict(line) for line in lines]
    first = result[beside[0]]
    first["text"] = cap["text"] + first["text"]
    first["x0"] = cap["x0"]
    del result[caps[0]]
    return result


def join_wrapped_headings(lines: list[dict]) -> list[dict]:
    """Merge heading lines with less than a line's height between them.

    Expects one page's tagged lines in reading order. Returns new dicts and leaves the input unchanged.
    """
    result = []
    for line in lines:
        prev = result[-1] if result else None
        if prev and prev["tag"] == line["tag"] == "heading" and line["y0"] - prev["y1"] < line["size"]:
            result[-1] = {**prev, "text": f"{prev['text'].rstrip()} {line['text'].lstrip()}",
                          "x0": min(prev["x0"], line["x0"]), "x1": max(prev["x1"], line["x1"]), "y1": line["y1"]}
        else:
            result.append(line)
    return result


def clean_page(page: dict, stats: dict) -> list[dict]:
    """The cleaning steps so far for one body page: tags, reading order, headings and drop cap joined."""
    return join_drop_cap(join_wrapped_headings(reading_order(tag_page(page, stats))))


def split_paragraphs(lines: list[dict], stats: dict) -> list[list[dict]]:
    """Group one page's cleaned lines, in reading order: a bigger gap or a change of tag or size starts a paragraph."""
    # shortcut: paragraphs inside a small-font letter stay together (idx 34), use a line gap per size if a book needs it
    limit = PARAGRAPH_GAP * stats["line_gap"]
    paragraphs = []
    for line in lines:
        prev = paragraphs[-1][-1] if paragraphs else None
        same_kind = prev and prev["tag"] == line["tag"] and prev["size"] == line["size"]
        if same_kind and round(line["y0"] - prev["y0"], 1) <= limit:
            paragraphs[-1].append(line)
        else:
            paragraphs.append([line])
    return paragraphs


def print_summary(data: dict, stats: dict, kinds: list[str]) -> None:
    """Print the book stats, page kinds, chapters, tags and paragraphs, and check that cleaning keeps every character."""
    print(data["source"])
    indent = f"{stats['indent']} ({stats['indent_share']:.0%} of lines)" if stats["indent"] else "none"
    print(f"  {'body font:':13} size {stats['size']}, margin {stats['margin']}, indent {indent}, "
          f"line gap {stats['line_gap']}, {stats['lines']} lines")
    trimmed =[p for p in data["pages"] if p["removed"]]
    print(f"  {'furniture:':13} k = {data['page_offset']}, {len(data['headers'])} headers, "
          f"{sum(len(p['removed']) for p in trimmed)} lines off {len(trimmed)} of {len(data['pages'])} pages")
    for kind in ("blank", "toc", "front_matter", "body", "back_matter"):
        print(f"  {kind + ':':13} {[i for i, k in enumerate(kinds) if k == kind]}")
    chapters = chapter_starts(data, stats)
    print(f"  {'chapters:':13} {chapters}")
    if not chapters:
        print("  WARNING: no bookmark matched a chapter page, so title and contents pages count as body")
    matched = {title for title, _ in chapters}
    print(f"  {'unmatched:':13} {[title for _, title, _ in data['toc'] if title not in matched]} (bookmarks)")
    markers = [(p["page_index"], n, len(p["lines"])) for p in data["pages"]
               for n, line in enumerate(reading_order(p["lines"])) if GUTENBERG_MARKER.search(line["text"])]
    print(f"  {'gutenberg:':13} {markers} (page, line, lines on page)")
    body = [p for p, kind in zip(data["pages"], kinds) if kind == "body"]
    tags = Counter(line["tag"] for p in body for line in tag_page(p, stats))
    print(f"  {'tags:':13} {dict(tags.most_common())} (body pages)")
    paragraphs = sum(len(split_paragraphs(clean_page(p, stats), stats)) for p in body)
    print(f"  {'paragraphs:':13} {paragraphs} (body pages)")
    for p in body:
        if chars("".join(line["text"] for line in clean_page(p, stats) + p["removed"])) != chars(p["text"]):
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
            data = remove_furniture(load_raw(path))
            stats = book_stats(data)
        except ValueError as e:  # also bad JSON or a non-text file passed by mistake
            sys.exit(f"{path}: {e}")
        print_summary(data, stats, classify_pages(data, stats))
