import json
import statistics
import sys
from datetime import datetime, timezone
from pathlib import Path

import pymupdf

OUT_DIR = Path(__file__).resolve().parents[1] / "data" / "raw"
SCHEMA_VERSION = 2  # 2: pages have width, height and layout lines
EMPTY_THRESHOLD = 20  # fewer stripped chars = empty page (blank, or only a page number)


def page_lines(page: pymupdf.Page) -> list[dict]:
    """Return one dict per text line: text, block, position and main font."""
    lines = []
    for block in page.get_text("dict")["blocks"]:
        for line in block.get("lines", []):
            spans = [s for s in line["spans"] if s["text"].strip()]
            if not spans:
                continue
            # one font per line: italic words inside a line are lost
            main = max(spans, key=lambda s: len(s["text"]))
            x0, y0, x1, y1 = line["bbox"]
            lines.append({
                "text": "".join(s["text"] for s in line["spans"]),
                "block": block["number"],
                "x0": round(x0, 1),
                "y0": round(y0, 1),
                "x1": round(x1, 1),
                "y1": round(y1, 1),
                "size": round(max(s["size"] for s in spans), 1),
                "font": main["font"],
                "bold": bool(main["flags"] & pymupdf.TEXT_FONT_BOLD),
            })
    return lines


def extract_pages(pdf_path: Path) -> dict:
    """Return the book dict: metadata, TOC, and raw text plus layout lines of every page."""
    with pymupdf.open(pdf_path) as doc:
        pages = [
            {
                "page_index": i,
                "page_label": page.get_label(),
                "has_images": bool(page.get_images()),
                "width": round(page.rect.width, 1),
                "height": round(page.rect.height, 1),
                "text": page.get_text(),
                "lines": page_lines(page),
            }
            for i, page in enumerate(doc)
        ]
        toc = doc.get_toc()  # [level, title, page] with 1-based page numbers
    return {
        "schema_version": SCHEMA_VERSION,
        "source": pdf_path.name,
        "page_count": len(pages),
        "pymupdf_version": pymupdf.__version__,
        "extracted_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "toc": toc,
        "pages": pages,
    }


def same_chars(page: dict) -> bool:
    """True if text and lines hold the same non-whitespace characters."""
    def chars(s):
        return sorted("".join(s.split()))
    return chars(page["text"]) == chars("".join(line["text"] for line in page["lines"]))


def save_json(data: dict, out_path: Path) -> None:
    """Write data as UTF-8 JSON, creating the folder if needed."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def print_report(data: dict) -> None:
    """Print a short summary of what the extraction found."""
    pages = data["pages"]
    lengths = {p["page_index"]: len(p["text"].strip()) for p in pages}
    empty = [i for i, n in lengths.items() if n < EMPTY_THRESHOLD]
    empty_with_images = [i for i in empty if pages[i]["has_images"]]
    by_length = sorted((n, i) for i, n in lengths.items() if n >= EMPTY_THRESHOLD)
    labeled = [(p["page_index"], p["page_label"]) for p in pages if p["page_label"]]

    print(data["source"])
    print(f"  pages:            {data['page_count']}")
    print(f"  empty (<{EMPTY_THRESHOLD} chars): {len(empty)} {empty}")
    print(f"  ...with images:   {len(empty_with_images)} {empty_with_images} (maybe scanned, would need OCR)")
    print(f"  TOC entries:      {len(data['toc'])}")
    print(f"  pages with label: {len(labeled)}/{len(pages)}")
    if labeled:
        one = next((i for i, label in labeled if label == "1"), None)
        trivial = all(label == str(i + 1) for i, label in labeled)
        print(f"  first labels:     {labeled[:5]}, label '1' at index {one}")
        if trivial:
            print("  labels are trivial (label == index + 1), not printed page numbers")
    if by_length:
        median = statistics.median(n for n, _ in by_length)
        print(f"  chars per page:   median {median}, total {sum(lengths.values())}")
        print(f"  shortest pages:   {[(i, n) for n, i in by_length[:5]]}")
        print(f"  longest pages:    {[(i, n) for n, i in by_length[:-6:-1]]}")
    print(f"  layout lines:     {sum(len(p['lines']) for p in pages)}")
    for p in pages:
        if not same_chars(p):
            print(f"  WARNING: idx {p['page_index']}: text and lines have different characters")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit("usage: python scripts/extract_pages.py file.pdf [file.pdf ...]")
    for arg in sys.argv[1:]:
        pdf_path = Path(arg)
        if not pdf_path.is_file():
            print(f"skipped, file not found: {pdf_path}")
            continue
        data = extract_pages(pdf_path)
        out_path = OUT_DIR / f"{pdf_path.stem}.json"  # same file name in two folders writes the same JSON
        save_json(data, out_path)
        print_report(data)
        print(f"  saved to:         {out_path}")
