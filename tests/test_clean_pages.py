import json

import pytest

from clean_pages import book_stats, chapter_starts, classify_pages, load_raw, reading_order

BODY = "It was a wonderful night, such a night as is only possible"


def line(text, x0=36.0, y0=50.0, size=14.4, bold=False):
    return {"text": text, "x0": x0, "y0": y0, "size": size, "bold": bold}


def page(i, *lines):
    return {"page_index": i, "has_images": False, "lines": list(lines)}


def test_white_nights_layout():
    # bookmarks point at the blank page before each chapter; "Top" is the title page (notes 7-9)
    data = {"toc": [[1, "Top", 1], [1, "First Night", 4]], "pages": [
        page(0, line("White Nights"), line("Fyodor Dostoyevsky")),
        page(1),
        page(2, line("First Night"), line("Second Night"), line("TABLE OF CONTENTS", bold=True)),
        page(3),
        page(4, line(BODY), line("FIRST NIGHT", bold=True)),
    ]}
    assert chapter_starts(data) == [("First Night", 4)]
    assert classify_pages(data) == ["front_matter", "blank", "toc", "blank", "body"]


def test_contents_box_inside_a_chapter_stays_body():
    data = {"toc": [[1, "Introduction", 1]], "pages": [
        page(0, line("Introduction"), line(BODY)),
        page(1, line("Chapter Contents", bold=True), line(BODY)),
    ]}
    assert classify_pages(data) == ["body", "body"]


def test_page_with_only_a_page_number_counts_as_blank():
    data = {"toc": [[1, "Chapter One", 3]], "pages": [
        page(0, line("A Study Text"), line("Copyright 2020, all rights reserved")),
        page(1, line("Preface"), line(BODY)),
        page(2, line("ii")),
        page(3, line("Chapter One"), line(BODY)),
    ]}
    assert chapter_starts(data) == [("Chapter One", 3)]
    assert classify_pages(data) == ["front_matter", "front_matter", "blank", "body"]


def test_title_only_and_short_text_pages_are_not_blank():
    data = {"toc": [[1, "Part One", 2], [1, "IV", 4]], "pages": [
        page(0, line("A Study Text"), line("Copyright 2020, all rights reserved")),
        page(1, line("PART ONE")),
        page(2, line(BODY)),
        page(3, line("IV")),  # a chapter title that looks like a page number
        page(4, line(BODY)),
        page(5, line("Good-bye.")),
        page(6, line("12")),
    ]}
    assert chapter_starts(data) == [("Part One", 1), ("IV", 3)]
    assert classify_pages(data) == ["front_matter", "body", "body", "body", "body", "body", "blank"]


def test_book_stats_finds_margin_indent_and_gap():
    # two paragraphs with indented first lines, plus a letter line (numbers from note 14)
    xs = [64.8, 36.0, 36.0, 64.8, 36.0, 36.0]
    ys = [40.2, 61.8, 83.4, 112.2, 133.8, 155.4]
    lines = [line(BODY, x0=x, y0=y) for x, y in zip(xs, ys)]
    lines.append(line("“NASTENKA.”", x0=61.9, y0=200.0, size=10.8))
    stats = book_stats({"pages": [page(0, *lines)]})
    assert (stats["body"]["margin"], stats["body"]["indent"], stats["body"]["line_gap"]) == (36.0, 64.8, 21.6)
    assert stats["letter"]["size"] == 10.8


def test_reading_order_puts_heading_and_drop_cap_first():
    # idx 4 as extracted: drop cap, body, heading last (note 14)
    lines = [line("I", y0=89.6, size=72.0), line("t was a wonderful night", x0=65.5, y0=91.4),
             line("FIRST NIGHT", x0=241.6, y0=46.0, bold=True)]
    assert [l["text"] for l in reading_order(lines)] == ["FIRST NIGHT", "I", "t was a wonderful night"]


def test_load_raw_rejects_old_schema(tmp_path):
    path = tmp_path / "old.json"
    path.write_text(json.dumps({"schema_version": 1}), encoding="utf-8")
    with pytest.raises(ValueError, match="schema_version 1"):
        load_raw(path)
