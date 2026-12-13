import json
import re
from collections import Counter
from pathlib import Path

SCHEMA_VERSION = 2  # raw JSON version this script reads
CLEAN_SCHEMA_VERSION = 1  # clean JSON version this script writes: its own format, so not the raw number
PAGE_NUMBER = re.compile(r"\d+|[ivxlcdm]+", re.IGNORECASE)  # 12, xiv
MIN_INDENT = 3.0  # an indent must be at least this far right of the margin
INDENT_TOLERANCE = 2.0  # x distance that still counts as "at the indent"
MIN_INDENT_SHARE = 0.05  # indent must appear on at least this share of lines
CENTER_TOLERANCE = 3.0  # points a heading's center may be off the text column's center
HEADING_FACTOR = 1.1  # a bold line this many times the body size is a heading, wherever it sits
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
EDGE_TOLERANCE = 2.0  # x distance that still counts as reaching the right edge
MIN_FULL_SHARE = 0.5  # if fewer lines reach the right edge, go by punctuation instead
SENTENCE_END = re.compile(r"[.?!…]\s*[”’\"')\]]*\s*$")  # went. “Who?” here. . . . ”


def check_schema(data: dict) -> dict:
    """The raw book, or a ValueError if it has another schema version."""
    # shortcut: a JSON file whose top level isn't an object crashes here with AttributeError, add a type check if other files land in data/raw
    version = data.get("schema_version")
    if version != SCHEMA_VERSION:
        raise ValueError(f"schema_version {version}, expected {SCHEMA_VERSION}. Re-run python -m rag ingest.")
    return data


def load_raw(path: Path) -> dict:
    """Read a raw book JSON and refuse other schema versions."""
    return check_schema(json.loads(path.read_text(encoding="utf-8")))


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
    # a title bookmarked twice is one entry; "I" or "12" also matches section headings in the text
    distinct = {norm(title) for title in titles if not PAGE_NUMBER.fullmatch(title.strip(" ."))}
    patterns = [r"\s+".join(map(re.escape, title.split())) for title in distinct]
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


def text_range(data: dict, stats: dict) -> tuple[int, int]:
    """First and last page chapters can be on: after the contents, inside the Gutenberg markers."""
    start, end = gutenberg_range(data["pages"])
    toc = contents_pages(data)
    if not toc:
        return start, end
    # a contents-like page after the first chapter is in the text, so it doesn't move the start
    first_chapter = min((i for _, i in heading_bookmarks(data, stats) if i > min(toc)), default=end + 1)
    return max(i for i in toc if i < first_chapter) + 1, end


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
    right_edge = most_common(line["x1"] for page in by_page for line in page)
    full = sum(line["x1"] >= right_edge - EDGE_TOLERANCE for page in by_page for line in page)
    return {"size": size, "lines": len(xs), "margin": margin, "indent": indent,
            "indent_share": round(share, 2), "line_gap": most_common(gaps),
            "right_edge": right_edge, "full_share": round(full / len(xs), 2)}


def heading_bookmarks(data: dict, stats: dict) -> list[tuple[str, int]]:
    """(title, page_index) of level-1 TOC entries that are a heading on their target page or the first non-blank page after it."""
    pages = data["pages"]
    starts = []
    for level, title, page in data["toc"]:
        if level != 1:
            continue
        i = page - 1  # TOC pages are 1-based
        while 0 <= i < len(pages) and is_blank(pages[i]) and norm(title) not in heading_texts(pages[i], stats):
            i += 1
        if 0 <= i < len(pages) and norm(title) in heading_texts(pages[i], stats):
            starts.append((title, i))
    return starts


def chapter_starts(data: dict, stats: dict) -> list[tuple[str, int]]:
    """The heading bookmarks between the contents and the end of the book."""
    first, last = text_range(data, stats)
    return [(title, i) for title, i in heading_bookmarks(data, stats) if first <= i <= last]


def classify_pages(data: dict, stats: dict) -> list[str]:
    """Return a kind per page: blank, toc, front_matter, body or back_matter."""
    first, last = text_range(data, stats)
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


def tag_line(line: dict, stats: dict) -> str:
    """Tag a line as dropcap, heading or body."""
    if line["size"] >= DROPCAP_FACTOR * stats["size"] and DROPCAP_TEXT.fullmatch("".join(line["text"].split())):
        return "dropcap"
    column_center = (stats["margin"] + stats["right_edge"]) / 2
    centered = abs((line["x0"] + line["x1"]) / 2 - column_center) <= CENTER_TOLERANCE
    if line["bold"] and (line["size"] >= HEADING_FACTOR * stats["size"] or centered):
        return "heading"
    return "body"


def tag_page(page: dict, stats: dict) -> list[dict]:
    """Copies of the page's lines, each with a "tag" key."""
    return [{**line, "tag": tag_line(line, stats)} for line in page["lines"]]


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
    """One page's lines after cleaning: tags, reading order, headings and drop cap joined."""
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


def join_lines(lines: list[dict]) -> str:
    """One paragraph's text: lines joined with spaces, but with none after a "-" at a line end."""
    text = ""
    for line in lines:
        part = line["text"].strip()
        text += part if not text or text.endswith("-") else f" {part}"
    return text


def is_inline_heading(paragraph: list[dict], stats: dict) -> bool:
    """True for a one-line paragraph in the body font, in capitals, without double quotes: MORNING, not “NASTENKA.”"""
    text = paragraph[0]["text"]
    return len(paragraph) == 1 and paragraph[0]["size"] == stats["size"] and text.isupper() and not set(text) & set("“”\"")


def page_blocks(paragraphs: list[list[dict]], stats: dict) -> list[dict]:
    """One {"type": "heading" or "paragraph", "text": ...} per paragraph."""
    return [{"type": "heading" if p[0]["tag"] == "heading" or is_inline_heading(p, stats) else "paragraph",
             "text": join_lines(p)} for p in paragraphs]


def ends_mid_paragraph(line: dict, stats: dict) -> bool:
    """True if a page's last line reaches the right edge or, in a book of uneven lines, has no end punctuation."""
    if stats["full_share"] >= MIN_FULL_SHARE:
        return line["x1"] >= stats["right_edge"] - EDGE_TOLERANCE
    return SENTENCE_END.search(line["text"]) is None


def clean_book(data: dict, stats: dict, kinds: list[str]) -> dict:
    """The clean JSON: book info, and per page its kind, text blocks and removed lines."""
    pages = []
    last_line = None  # last line of the previous body page, None if that page ended on a heading
    for p, kind in zip(data["pages"], kinds):
        paragraphs = split_paragraphs(clean_page(p, stats), stats)
        blocks = page_blocks(paragraphs, stats)
        continues = False
        if kind == "body" and blocks:
            continues = blocks[0]["type"] == "paragraph" and last_line is not None and ends_mid_paragraph(last_line, stats)
            last_line = paragraphs[-1][-1] if blocks[-1]["type"] == "paragraph" else None
        pages.append({"page_index": p["page_index"], "page_label": p["page_label"], "printed_page": p["printed_page"],
                      "kind": kind,
                      "continues_previous": continues, "blocks": blocks,
                      "removed": [line["text"] for line in p["removed"]]})
    chapters = [{"title": title, "page_index": i} for title, i in chapter_starts(data, stats)]
    return {"schema_version": CLEAN_SCHEMA_VERSION, "source": data["source"], "stats": stats, "chapters": chapters,
            "pages": pages}


def clean_raw(raw: dict) -> dict:
    """The clean JSON of a raw book: furniture removed, pages classified, text split into blocks."""
    data = remove_furniture(check_schema(raw))
    stats = book_stats(data)
    return clean_book(data, stats, classify_pages(data, stats))


def print_summary(raw: dict, clean: dict) -> None:
    """Print the book stats, page kinds, chapters, tags and blocks, and check that cleaning keeps every character."""
    data, stats = remove_furniture(raw), clean["stats"]  # the pages and stats clean_raw worked from
    kinds = [page["kind"] for page in clean["pages"]]
    print(data["source"])
    indent = f"{stats['indent']} ({stats['indent_share']:.0%} of lines)" if stats["indent"] else "none"
    print(f"  {'body font:':13} size {stats['size']}, margin {stats['margin']}, indent {indent}, "
          f"line gap {stats['line_gap']}, right edge {stats['right_edge']} ({stats['full_share']:.0%} of lines), "
          f"{stats['lines']} lines")
    if stats["full_share"] < MIN_FULL_SHARE:
        print("  WARNING: most lines stop short of the right edge, so continues_previous goes by punctuation")
    trimmed = [p for p in data["pages"] if p["removed"]]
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
    blocks = Counter(block["type"] for page in clean["pages"] if page["kind"] == "body" for block in page["blocks"])
    print(f"  {'blocks:':13} {dict(blocks.most_common())} (body pages)")
    continued = sum(page["continues_previous"] for page in clean["pages"])
    print(f"  {'continues:':13} {continued} of {len(body)} body pages")
    for p, page in zip(data["pages"], clean["pages"]):
        if chars("".join(block["text"] for block in page["blocks"]) + "".join(page["removed"])) != chars(p["text"]):
            print(f"  WARNING: idx {p['page_index']}: cleaning changed the characters")

