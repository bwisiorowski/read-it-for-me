import time
from pathlib import Path

import psycopg

from rag import chunk, clean, db, llm, pdf, store

ROOT = Path(__file__).resolve().parents[1]
RAW_DIR = ROOT / "data" / "raw"
CLEAN_DIR = ROOT / "data" / "clean"  # rag/answer.py reads the page names from here
SETTINGS = {"index": f"chunks{chunk.DEFAULT_SIZE}", "size": chunk.DEFAULT_SIZE, "overlap": 0, "prefix": False}


def ingest(pdf_path: Path, conn: psycopg.Connection | None = None) -> dict:
    """Extract, clean, chunk, embed and store one PDF, named after its file: {book, pages, chunks, seconds}.

    Writes data/raw/<book>.json and data/clean/<book>.json on the way. Opens a connection unless given one.
    """
    if not pdf_path.is_file():
        raise FileNotFoundError(f"file not found: {pdf_path}")
    if conn is None:
        with db.connect() as conn:
            return ingest(pdf_path, conn)
    start = time.perf_counter()
    book = pdf_path.stem
    raw = pdf.extract_pages(pdf_path)
    pdf.save_json(raw, RAW_DIR / f"{book}.json")
    pdf.print_report(raw)
    cleaned = clean.clean_raw(raw)
    pdf.save_json(cleaned, CLEAN_DIR / f"{book}.json")
    clean.print_summary(raw, cleaned)
    units = chunk.chunk_units(book, cleaned, chunk.DEFAULT_SIZE)
    if not chunk.same_text(cleaned, units):
        raise ValueError(f"{book}: the chunks don't hold the book's text exactly once, nothing was stored")
    vectors = llm.embed([u.get("embed_text") or u["text"] for u in units])
    store.load(conn, units, vectors, llm.EMBED_MODEL, SETTINGS)
    return {"book": book, "pages": len(raw["pages"]), "chunks": len(units), "seconds": time.perf_counter() - start}
