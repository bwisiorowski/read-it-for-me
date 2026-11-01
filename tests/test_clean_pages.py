import copy
import json

import pytest

from clean_pages import (book_stats, chapter_starts, chars, classify_pages, join_drop_cap, load_raw,
                         reading_order, tag_line)

BODY = "It was a wonderful night, such a night as is only possible"
STATS = {"size": 14.4}


def line(text, x0=36.0, y0=50.0, size=14.4, bold=False, x1=559.3, y1=None):
    return {"text": text, "x0": x0, "y0": y0, "x1": x1, "y1": y0 + 14.0 if y1 is None else y1,
            "size": size, "bold": bold}


def tagged(tag, text, **kw):
    return {**line(text, **kw), "tag": tag}


def text_of(lines):
    return "".join(line["text"] for line in lines)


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
    # two paragraphs with indented first lines, plus a smaller letter line that must not disturb them (note 14)
    xs = [64.8, 36.0, 36.0, 64.8, 36.0, 36.0]
    ys = [40.2, 61.8, 83.4, 112.2, 133.8, 155.4]
    lines = [line(BODY, x0=x, y0=y) for x, y in zip(xs, ys)]
    lines.append(line("“NASTENKA.”", x0=61.9, y0=200.0, size=10.8))
    stats = book_stats({"pages": [page(0, *lines)]})
    assert (stats["size"], stats["margin"], stats["indent"], stats["line_gap"]) == (14.4, 36.0, 64.8, 21.6)


def test_reading_order_puts_heading_and_drop_cap_first():
    # idx 4 as extracted: drop cap, body, heading last (note 14)
    lines = [line("I", y0=89.6, size=72.0), line("t was a wonderful night", x0=65.5, y0=91.4),
             line("FIRST NIGHT", x0=241.6, y0=46.0, bold=True)]
    assert [l["text"] for l in reading_order(lines)] == ["FIRST NIGHT", "I", "t was a wonderful night"]


@pytest.mark.parametrize("ln, stats, expected", [
    (line("FIRST NIGHT", x0=241.6, x1=353.7, size=20.2, bold=True), STATS, "heading"),
    (line("Bold words", x0=36.0, x1=150.0, bold=True), STATS, "body"),
    (line("I", size=72.0), STATS, "dropcap"),
    (line("“W", size=72.0), STATS, "dropcap"),
    (line("White Nights", size=28.8), STATS, "body"),  # title page: 2x body size, not a drop cap
    (line("“NASTENKA.”", size=10.8), STATS, "body"),  # letters have no rule of their own
])
def test_tag_line(ln, stats, expected):
    assert tag_line(ln, stats, 595.3) == expected


# drop cap pages as extracted (numbers from the raw JSON, idx 4 and idx 15)
IDX4 = [
    tagged("dropcap", "I", x0=36.0, x1=64.1, y0=89.6, y1=159.7, size=72.0),
    tagged("body", "t was a wonderful night, such a night", x0=65.5, y0=91.4),
    tagged("body", "dear reader. The sky was so starry", x0=65.5, y0=113.0),
    tagged("body", "help asking oneself whether", x0=65.5, y0=134.6),
    tagged("body", "under such a sky. That is a youthful question", x0=36.0, y0=156.2),
]
IDX15 = [
    tagged("dropcap", "“W", x0=36.0, x1=135.8, y0=89.6, y1=159.7, size=72.0),
    tagged("body", "ell, so you have survived!” she said", x0=137.5, y0=91.4),
    tagged("body", "“I’ve been here for the last two hours;", x0=166.3, y0=120.2),  # new paragraph beside the cap
    tagged("body", "state I have been in all day.”", x0=137.5, y0=141.8),
]


def test_join_drop_cap_idx4():
    before = copy.deepcopy(IDX4)
    result = join_drop_cap(IDX4)
    assert IDX4 == before  # input lines are not changed
    assert len(result) == 4
    assert result[0]["text"] == "It was a wonderful night, such a night"
    assert result[0]["x0"] == 36.0
    assert [r.get("margin") for r in result] == [65.5, 65.5, 65.5, None]


def test_join_drop_cap_idx15_gives_local_margin():
    result = join_drop_cap(IDX15)
    assert result[0]["text"] == "“Well, so you have survived!” she said"
    assert [r["margin"] for r in result] == [137.5, 137.5, 137.5]


def test_join_drop_cap_without_cap_or_beside_lines():
    plain = IDX4[1:]
    assert join_drop_cap(plain) == plain
    lonely_cap = IDX4[:1] + IDX4[4:]  # nothing beside the cap
    assert [r["tag"] for r in join_drop_cap(lonely_cap)] == ["body", "body"]


@pytest.mark.parametrize("lines", [IDX4, IDX15])
def test_join_drop_cap_keeps_characters(lines):
    assert chars(text_of(join_drop_cap(lines))) == chars(text_of(lines))


def test_load_raw_rejects_old_schema(tmp_path):
    path = tmp_path / "old.json"
    path.write_text(json.dumps({"schema_version": 1}), encoding="utf-8")
    with pytest.raises(ValueError, match="schema_version 1"):
        load_raw(path)
