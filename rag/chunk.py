import argparse
import json
import re
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CLEAN_DIR = ROOT / "data" / "clean"
OUT_DIR = ROOT / "data" / "units"
SENTENCE_END = re.compile(r"[.?!…][”’\"')\]]*\s+")  # went. “Who?” here. . . . ”


def chapter_of(page_index: int, chapters: list[dict]) -> str | None:
    """Title of the last chapter that starts on or before the page, or None before the first one."""
    title = None
    for chapter in chapters:  # clean JSON lists them in page order
        if chapter["page_index"] <= page_index:
            title = chapter["title"]
    return title


def sentence_cuts(text: str) -> list[int]:
    """Positions just after each sentence end: ., ?, ! or …, any closing quotes and spaces."""
    # a sentence end needs a capital after it, so “Stay?” he asked and spaced ellipses stay whole
    return [m.end() for m in SENTENCE_END.finditer(text) if text[m.end():].lstrip("“‘\"'([")[:1].isupper()]


def split_text(text: str, size: int) -> list[str]:
    """Cut text into pieces of at most size characters at sentence ends, or at spaces inside a longer sentence."""
    if len(text) <= size:
        return [text]
    cuts = sentence_cuts(text)
    sentences = [text[a:b].strip() for a, b in zip([0, *cuts], [*cuts, len(text)])]
    words = [word for s in sentences if s for word in ([s] if len(s) <= size else s.split())]
    pieces = []
    for word in words:
        if pieces and len(pieces[-1]) + 1 + len(word) <= size:
            pieces[-1] += " " + word
        else:
            pieces.append(word)
    return pieces


def book_items(data: dict, size: int) -> list[dict]:
    """The blocks of the body pages in reading order, with paragraphs over size split into pieces."""
    items = []
    for page in data["pages"]:
        if page["kind"] != "body":
            continue
        chapter = chapter_of(page["page_index"], data["chapters"])
        for i, block in enumerate(page["blocks"]):
            heading = block["type"] == "heading"
            for text in [block["text"]] if heading else split_text(block["text"], size):
                items.append({"text": text, "page": page["page_index"], "block": i, "heading": heading,
                              "chapter": chapter})
    return items


def length(items: list[dict]) -> int:
    return len("\n".join(item["text"] for item in items))


def group_items(items: list[dict], size: int, overlap: int) -> list[list[dict]]:
    """Consecutive items up to size characters; a new chapter or a heading after text starts a new group."""
    groups = []
    for item in items:
        group = groups[-1] if groups else []
        starts = (not group or item["chapter"] != group[-1]["chapter"]
                  or item["heading"] and not all(x["heading"] for x in group))
        if not starts and length(group + [item]) <= size:
            group.append(item)
            continue
        tail = [] if starts or not overlap else [x for x in group[-overlap:] if not x["heading"]]
        if length(tail + [item]) > size:  # repeating the tail would leave no room
            tail = []
        groups.append(tail + [item])
    return groups


def chunk_units(book: str, data: dict, size: int, overlap: int = 0, title: str | None = None) -> list[dict]:
    """Chunks of one clean book in the units format, with embed_text = "title — chapter" + text if title is given."""
    units = []
    for n, group in enumerate(group_items(book_items(data, size), size, overlap)):
        text = "\n".join(item["text"] for item in group)
        chapter = group[0]["chapter"]
        unit = {"book": book, "id": f"{book}-{n}", "text": text, "pages": sorted({item["page"] for item in group}),
                "chapter": chapter, "blocks": [list(b) for b in dict.fromkeys((x["page"], x["block"]) for x in group)]}
        if title:
            unit["embed_text"] = f"{title} — {chapter}\n{text}" if chapter else f"{title}\n{text}"
        units.append(unit)
    return units


def book_title(name: str) -> str:
    """A title made from the file name: when_the_sleeper_wakes becomes When The Sleeper Wakes."""
    # shortcut: the title comes from the file name, read it from the title page if a name says too little
    return name.replace("_", " ").title()


def same_text(data: dict, units: list[dict]) -> bool:
    """True if the chunks hold the body blocks' text in order, with nothing lost, added or repeated."""
    def squeeze(texts):
        return "".join("".join(text.split()) for text in texts)
    blocks = [block["text"] for page in data["pages"] if page["kind"] == "body" for block in page["blocks"]]
    return squeeze(blocks) == squeeze(unit["text"] for unit in units)


def main() -> None:
    parser = argparse.ArgumentParser(description="Chunk clean books into data/units/<name>.json.")
    parser.add_argument("books", nargs="*", type=Path, help="clean book JSON files, default: all in data/clean")
    # 2000 was the most even in both books; 3200 ties it but fits the Stage 5 budget worse and cites more pages
    parser.add_argument("--size", type=int, default=2000, help="target chunk size in characters, default 2000")
    parser.add_argument("--overlap", type=int, default=0, help="trailing paragraphs repeated in the next chunk")
    parser.add_argument("--prefix", action="store_true", help="embed “<book title> — <chapter title>” before the text")
    args = parser.parse_args()
    if args.size < 1 or args.overlap < 0:
        parser.error("--size must be at least 1 and --overlap at least 0")
    name = f"chunks{args.size}" + (f"-o{args.overlap}" if args.overlap else "") + ("-prefix" if args.prefix else "")
    units = []
    for path in args.books or sorted(CLEAN_DIR.glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        title = book_title(path.stem) if args.prefix else None
        book = chunk_units(path.stem, data, args.size, args.overlap, title)
        sizes = [len(unit["text"]) for unit in book]
        split = sum(n > 1 for n in Counter((p, b) for unit in book for p, b in unit["blocks"]).values())
        check = "not run with overlap" if args.overlap else "ok" if same_text(data, book) else "FAILED"
        print(f"{path.stem}: {len(book)} chunks, {sum(sizes) // len(sizes)} characters on average, max {max(sizes)}, "
              f"{split} blocks in more than one chunk, text check {check}")
        units += book
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out_path = OUT_DIR / f"{name}.json"
    out_path.write_text(json.dumps(units, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"saved {len(units)} chunks to {out_path}")


if __name__ == "__main__":
    main()
