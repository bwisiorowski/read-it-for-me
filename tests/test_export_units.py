from export_units import book_units, chapter_of

CHAPTERS = [{"title": "Chapter One", "page_index": 2}, {"title": "Chapter Two", "page_index": 4},
            {"title": "Chapter Three", "page_index": 4}]


def block(text, kind="paragraph"):
    return {"type": kind, "text": text}


def page(i, kind, *blocks):
    return {"page_index": i, "kind": kind, "blocks": list(blocks)}


def test_chapter_of_is_the_last_chapter_started_by_that_page():
    assert chapter_of(1, CHAPTERS) is None
    assert chapter_of(2, CHAPTERS) == "Chapter One"
    assert chapter_of(3, CHAPTERS) == "Chapter One"
    assert chapter_of(9, CHAPTERS) == "Chapter Three"  # two chapters start on idx 4: the later one


def test_book_units_take_body_pages_only():
    data = {"chapters": CHAPTERS, "pages": [
        page(0, "front_matter", block("A Novel")),
        page(2, "body", block("CHAPTER ONE", "heading"), block("First paragraph."), block("Second paragraph.")),
        page(3, "blank"),
        page(4, "body"),  # a body page with no text, such as a picture
        page(5, "back_matter", block("License")),
    ]}
    paragraphs, pages = book_units("a_novel", data)
    assert paragraphs == [
        {"book": "a_novel", "text": "First paragraph.", "pages": [2], "chapter": "Chapter One"},
        {"book": "a_novel", "text": "Second paragraph.", "pages": [2], "chapter": "Chapter One"},
    ]
    assert pages == [{"book": "a_novel", "text": "CHAPTER ONE\nFirst paragraph.\nSecond paragraph.", "pages": [2],
                      "chapter": "Chapter One"}]
