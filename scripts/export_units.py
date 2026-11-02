import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CLEAN_DIR = ROOT / "data" / "clean"
OUT_DIR = ROOT / "data" / "units"


def chapter_of(page_index: int, chapters: list[dict]) -> str | None:
    """Title of the last chapter that starts on or before the page, or None before the first one."""
    title = None
    for chapter in chapters:  # clean JSON lists them in page order
        if chapter["page_index"] <= page_index:
            title = chapter["title"]
    return title


def book_units(book: str, data: dict) -> tuple[list[dict], list[dict]]:
    """One unit per paragraph block and one per page, for the body pages of a clean book."""
    paragraphs, pages = [], []
    for page in data["pages"]:
        if page["kind"] != "body" or not page["blocks"]:
            continue
        where = {"pages": [page["page_index"]], "chapter": chapter_of(page["page_index"], data["chapters"])}
        paragraphs += [{"book": book, "text": block["text"], **where}
                       for block in page["blocks"] if block["type"] == "paragraph"]
        pages.append({"book": book, "text": "\n".join(block["text"] for block in page["blocks"]), **where})
    return paragraphs, pages


if __name__ == "__main__":
    units = {"paragraphs": [], "pages": []}
    for path in sorted(CLEAN_DIR.glob("*.json")):
        paragraphs, pages = book_units(path.stem, json.loads(path.read_text(encoding="utf-8")))
        units["paragraphs"] += paragraphs
        units["pages"] += pages
        print(f"{path.stem}: {len(paragraphs)} paragraphs, {len(pages)} pages")
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    for name, items in units.items():
        out_path = OUT_DIR / f"{name}.json"
        out_path.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"saved {len(items)} units to {out_path}")
