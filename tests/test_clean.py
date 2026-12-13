import copy
import json
from pathlib import Path

import pytest

from rag.clean import (book_stats, chapter_starts, chars, classify_pages, clean_book, clean_raw, ends_mid_paragraph,
                       is_blank, is_contents, join_drop_cap, join_lines, join_wrapped_headings, load_raw, page_blocks,
                       print_summary, reading_order, remove_furniture, split_paragraphs, tag_line, text_range)

WHITE_NIGHTS_RAW = Path(__file__).resolve().parents[1] / "data" / "raw" / "white_nights.json"

BODY = "It was a wonderful night, such a night as is only possible"
STATS = {"size": 14.4, "line_gap": 21.6, "margin": 36.0, "right_edge": 559.3, "full_share": 0.76}
COLUMN = {"size": 10.0, "margin": 100.0, "right_edge": 450.0}  # the text column's center, 275, isn't the page's
START = "*** START OF THE PROJECT GUTENBERG EBOOK A NOVEL ***"
END = "*** END OF THE PROJECT GUTENBERG EBOOK A NOVEL ***"


def line(text, x0=36.0, y0=50.0, size=14.4, bold=False, x1=559.3, y1=None):
    return {"text": text, "x0": x0, "y0": y0, "x1": x1, "y1": y0 + 14.0 if y1 is None else y1,
            "size": size, "bold": bold}


def heading(text, **kw):
    return line(text, bold=True, **kw)


def tagged(tag, text, **kw):
    return {**line(text, **kw), "tag": tag}


def text_of(lines):
    return "".join(line["text"] for line in lines)


def page(i, *lines):
    return {"page_index": i, "page_label": "", "has_images": False, "lines": list(lines)}


def numbered(i, k, top=False):
    """Two lines of text plus the printed number i + k, at the top or the bottom of the page."""
    return page(i, line(f"{BODY} {i}", y0=100.0), line(f"Next line {i}", y0=120.0),
                line(str(i + k), y0=50.0 if top else 800.0))


def test_white_nights_layout():
    # bookmarks point at the blank page before each chapter; "Top" is the title page (notes 7-9)
    data = {"toc": [[1, "Top", 1], [1, "First Night", 4], [1, "Second Night", 6]], "pages": [
        page(0, line("White Nights"), line("Fyodor Dostoyevsky")),
        page(1),
        page(2, line("First Night"), line("Second Night"), line("TABLE OF CONTENTS", bold=True)),
        page(3),
        page(4, line(BODY), heading("FIRST NIGHT")),
        page(5, heading("SECOND NIGHT"), line(BODY)),
    ]}
    assert chapter_starts(data, STATS) == [("First Night", 4), ("Second Night", 5)]
    assert classify_pages(data, STATS) == ["front_matter", "blank", "toc", "blank", "body", "body"]


def test_the_word_contents_does_not_make_a_contents_page():
    data = {"toc": [[1, "Introduction", 2]], "pages": [
        page(0, line("Contents", bold=True), line(BODY)),
        page(1, heading("Introduction"), line(BODY)),
        page(2, line("Chapter Contents", bold=True), line(BODY)),
    ]}
    assert classify_pages(data, STATS) == ["front_matter", "body", "body"]


def test_page_with_only_a_page_number_counts_as_blank():
    data = {"toc": [[1, "Chapter One", 3]], "pages": [
        page(0, line("A Novel"), line("Copyright 2020, all rights reserved")),
        page(1, line("Preface"), line(BODY)),
        page(2, line("ii")),
        page(3, heading("Chapter One"), line(BODY)),
    ]}
    assert chapter_starts(data, STATS) == [("Chapter One", 3)]
    assert classify_pages(data, STATS) == ["front_matter", "front_matter", "blank", "body"]


def test_title_only_and_short_text_pages_are_not_blank():
    data = {"toc": [[1, "Part One", 2], [1, "IV", 4]], "pages": [
        page(0, line("A Novel"), line("Copyright 2020, all rights reserved")),
        page(1, heading("PART ONE")),
        page(2, line(BODY)),
        page(3, heading("IV")),  # a chapter title that looks like a page number
        page(4, line(BODY)),
        page(5, line("Good-bye.")),
        page(6, line("12")),
    ]}
    assert chapter_starts(data, STATS) == [("Part One", 1), ("IV", 3)]
    assert classify_pages(data, STATS) == ["front_matter", "body", "body", "body", "body", "body", "blank"]


def test_bookmark_matches_a_wrapped_heading():
    title = "Chapter II. A  Title Too Long for One Line"
    data = {"toc": [[1, title, 1]], "pages": [
        page(0, heading("CHAPTER II. A TITLE TOO LONG", y0=100.0, y1=118.0),
             heading("FOR ONE LINE", y0=118.0, y1=136.0), line(BODY, y0=170.0)),
    ]}
    assert chapter_starts(data, STATS) == [(title, 0)]


def test_bookmark_on_a_body_line_is_no_chapter():
    data = {"toc": [[1, "He sat down.", 1], [1, "Chapter One", 2]], "pages": [
        page(0, line("He sat down."), line(BODY)),
        page(1, heading("Chapter One"), line(BODY)),
    ]}
    assert chapter_starts(data, STATS) == [("Chapter One", 1)]


def test_contents_page_found_by_structure_with_messy_whitespace():
    # no "contents" word, and the book-title bookmark comes before the list
    data = {"toc": [[1, "A Novel", 1], [1, "Chapter I. One", 3], [1, "Chapter II. Two", 4],
                    [1, "Chapter III. A Title Too Long", 5]], "pages": [
        page(0, heading("A NOVEL")),
        page(1, line("  CHAPTER I.   ONE"), line("CHAPTER II. TWO .... 12"),
             line("CHAPTER III. A TITLE"), line("TOO LONG  27")),  # wrapped entry
        page(2, heading("CHAPTER I. ONE"), line(BODY)),
        page(3, heading("CHAPTER II. TWO"), line(BODY)),
        page(4, heading("CHAPTER III. A TITLE TOO LONG"), line(BODY)),
    ]}
    assert classify_pages(data, STATS) == ["front_matter", "toc", "body", "body", "body"]
    assert [i for _, i in chapter_starts(data, STATS)] == [2, 3, 4]  # the book's title is no chapter


def test_level_2_bookmark_is_not_a_chapter():
    # bold centered sentences with their own bookmarks, under a heading and on a later page
    data = {"toc": [[1, "Chapter One", 1], [2, "He sat down.", 1], [2, "She stood up.", 2]], "pages": [
        page(0, heading("Chapter One", y0=50.0), heading("He sat down.", y0=120.0),
             *[line(BODY, y0=150.0) for _ in range(6)]),
        page(1, heading("She stood up."), line(BODY)),
    ]}
    assert chapter_starts(data, STATS) == [("Chapter One", 0)]


def test_two_level_1_chapters_on_one_page_are_both_found():
    data = {"toc": [[1, "Chapter One", 1], [1, "Chapter Two", 1]], "pages": [
        page(0, heading("Chapter One", y0=50.0), *[line(BODY, y0=100.0) for _ in range(3)],
             heading("Chapter Two", y0=300.0), *[line(BODY, y0=350.0) for _ in range(3)]),
    ]}
    assert chapter_starts(data, STATS) == [("Chapter One", 0), ("Chapter Two", 0)]


def test_prose_page_with_two_title_lines_is_not_contents():
    data = {"toc": [[1, "Chapter One", 1], [1, "Morning", 9], [1, "Evening", 9]], "pages": [
        page(0, heading("Chapter One"), *[line(BODY) for _ in range(6)]),
        page(1, line("Morning"), *[line(BODY) for _ in range(6)], line("Evening")),
    ]}
    assert classify_pages(data, STATS) == ["body", "body"]


# a story collection: each story's sections are bookmarked "I", "II", ... (The King in Yellow, idx 197)
STORY_TITLES = ["The Repairer of Reputations", "I", "II", "The Mask", "I", "II", "Rue Barrée", "I", "II"]
STORY_START = page(0, heading("RUE BARRÉE"), line("“A line of verse for an epigraph,", x0=150.0),
                   line("and its poet.”", x0=150.0), heading("I"), line(BODY), line(BODY))
STORY_CONTENTS = page(0, line("CONTENTS", bold=True), line("THE REPAIRER OF REPUTATIONS 1"), line("THE MASK 61"),
                      line("RUE BARRÉE 197"))


@pytest.mark.parametrize("p, titles, expected", [
    (STORY_START, STORY_TITLES, False),  # "I" is a section heading in the text, not a contents entry
    (STORY_START, ["Rue Barrée", "Rue Barrée"], False),  # a title bookmarked twice is still one entry
    (STORY_CONTENTS, STORY_TITLES, True),
])
def test_is_contents_counts_each_distinct_title_once_and_skips_numerals(p, titles, expected):
    assert is_contents(p, titles) == expected


def test_contents_like_page_after_the_first_chapter_does_not_move_the_start():
    data = {"toc": [[1, "Chapter One", 2], [1, "Chapter Two", 4]], "pages": [
        page(0, line("Chapter One 1"), line("Chapter Two 9")),
        page(1, heading("Chapter One"), line(BODY)),
        page(2, line("Chapter One"), line("Chapter Two"), line(BODY)),  # looks like contents, but it's in the story
        page(3, heading("Chapter Two"), line(BODY)),
    ]}
    assert text_range(data, STATS) == (1, 3)
    assert chapter_starts(data, STATS) == [("Chapter One", 1), ("Chapter Two", 3)]


def test_gutenberg_markers_set_front_and_back_matter():
    data = {"toc": [[1, "Chapter One", 3], [1, "The License", 6]], "pages": [
        page(0, line("The Project Gutenberg eBook of A Novel"), line(BODY)),
        page(1, line(START), line("A Novel")),
        page(2, heading("Chapter One"), line(BODY)),
        page(3, line(BODY)),
        page(4, line(END), line(BODY)),
        page(5, heading("The License"), line(BODY)),
    ]}
    assert chapter_starts(data, STATS) == [("Chapter One", 2)]
    assert classify_pages(data, STATS) == ["front_matter", "front_matter", "body", "body", "back_matter", "back_matter"]


def test_end_marker_below_the_last_lines_keeps_the_page_as_body():
    data = {"toc": [[1, "Chapter One", 1]], "pages": [
        page(0, heading("Chapter One"), line(BODY)),
        page(1, line(BODY, y0=50.0), line(END, y0=100.0)),
        page(2, line(BODY)),
    ]}
    assert classify_pages(data, STATS) == ["body", "body", "back_matter"]


def test_gutenberg_markers_without_bookmarks():
    data = {"toc": [], "pages": [
        page(0, line(BODY)),
        page(1, line(START), line(BODY)),
        page(2, line(BODY)),
        page(3, line(END)),
    ]}
    assert classify_pages(data, STATS) == ["front_matter", "body", "body", "back_matter"]


def test_book_stats_finds_margin_indent_and_gap():
    # two paragraphs with indented first lines, plus a smaller letter line that must not disturb them (note 14)
    xs = [64.8, 36.0, 36.0, 64.8, 36.0, 36.0]
    ys = [40.2, 61.8, 83.4, 112.2, 133.8, 155.4]
    lines = [line(BODY, x0=x, y0=y) for x, y in zip(xs, ys)]
    lines.append(line("“NASTENKA.”", x0=61.9, y0=200.0, size=10.8))
    stats = book_stats({"pages": [page(0, *lines)]})
    assert (stats["size"], stats["margin"], stats["indent"], stats["line_gap"]) == (14.4, 36.0, 64.8, 21.6)


def test_book_stats_finds_right_edge_and_share_of_full_lines():
    x1s = [558.9, 558.9, 559.2, 557.0, 300.0]
    stats = book_stats({"pages": [page(0, *[line(BODY, y0=40.0 + 21.6 * i, x1=x) for i, x in enumerate(x1s)])]})
    assert (stats["right_edge"], stats["full_share"]) == (558.9, 0.8)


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
    (line("CHAPTER ONE", x0=36.0, x1=200.0, size=24.0, bold=True), STATS, "heading"),  # bigger, left-aligned
    (line("Just over", x0=36.0, x1=150.0, size=15.9, bold=True), STATS, "heading"),  # 1.1x body is 15.84
    (line("Just under", x0=36.0, x1=150.0, size=15.8, bold=True), STATS, "body"),
    (line("Not bold", x0=36.0, x1=200.0, size=24.0), STATS, "body"),
    (line("On the column", x0=200.0, x1=350.0, size=10.0, bold=True), COLUMN, "heading"),
    (line("On the page center", x0=220.0, x1=375.0, size=10.0, bold=True), COLUMN, "body"),
    (line("I", size=72.0, bold=True), STATS, "dropcap"),  # a bold drop cap is not a heading
])
def test_tag_line(ln, stats, expected):
    assert tag_line(ln, stats) == expected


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


def test_join_drop_cap_idx15():
    result = join_drop_cap(IDX15)
    assert result[0]["text"] == "“Well, so you have survived!” she said"
    assert len(result) == 3


def test_join_drop_cap_without_cap_or_beside_lines():
    plain = IDX4[1:]
    assert join_drop_cap(plain) == plain
    lonely_cap = IDX4[:1] + IDX4[4:]  # nothing beside the cap
    assert [r["tag"] for r in join_drop_cap(lonely_cap)] == ["body", "body"]


@pytest.mark.parametrize("lines", [IDX4, IDX15])
def test_join_drop_cap_keeps_characters(lines):
    assert chars(text_of(join_drop_cap(lines))) == chars(text_of(lines))


WRAPPED = [
    tagged("heading", "CHAPTER II. A TITLE TOO LONG", x0=90.0, x1=505.0, y0=100.0, y1=118.0),
    tagged("heading", "AND STILL TOO LONG", x0=150.0, x1=445.0, y0=118.0, y1=136.0),
    tagged("heading", "FOR ONE LINE", x0=220.0, x1=375.0, y0=136.0, y1=154.0),
    tagged("body", BODY, y0=170.0),
]


def test_wrapped_heading_becomes_one_line():
    before = copy.deepcopy(WRAPPED)
    result = join_wrapped_headings(WRAPPED)
    assert WRAPPED == before  # input lines are not changed
    assert [r["text"] for r in result] == ["CHAPTER II. A TITLE TOO LONG AND STILL TOO LONG FOR ONE LINE", BODY]
    assert (result[0]["x0"], result[0]["x1"], result[0]["y1"]) == (90.0, 505.0, 154.0)
    assert chars(text_of(result)) == chars(text_of(WRAPPED))


def test_headings_far_apart_stay_separate():
    lines = [tagged("heading", "PART ONE", y0=100.0, y1=118.0), tagged("heading", "CHAPTER I", y0=300.0, y1=318.0)]
    assert join_wrapped_headings(lines) == lines


def sizes(paragraphs):
    return [len(paragraph) for paragraph in paragraphs]


@pytest.mark.parametrize("line_gap, gap, parts", [
    (21.6, 21.7, 1),  # White Nights
    (21.6, 28.8, 2),
    (18.0, 18.0, 1),  # Sleeper, whose paragraph gap only just clears the limit
    (18.0, 21.7, 2),
    (20.0, 24.0, 1),  # exactly 1.2x is not greater
])
def test_split_paragraphs_by_gap(line_gap, gap, parts):
    lines = [tagged("body", "One", y0=100.0), tagged("body", "Two", y0=100.0 + gap)]
    assert len(split_paragraphs(lines, {"line_gap": line_gap})) == parts


def test_split_paragraphs_on_a_tag_change():
    lines = [tagged("heading", "CHAPTER I", y0=100.0), tagged("body", BODY, y0=110.0), tagged("body", BODY, y0=131.6)]
    assert sizes(split_paragraphs(lines, STATS)) == [1, 2]


def test_split_paragraphs_keeps_same_row_pieces_and_every_line():
    # Sleeper splits some justified lines into one "line" per word
    lines = [tagged("body", "Sleeper ", y0=100.0), tagged("body", "wakes ", x0=143.0, y0=100.0),
             tagged("body", BODY, y0=121.6), tagged("body", BODY, y0=150.4)]
    result = split_paragraphs(lines, STATS)
    assert sizes(result) == [3, 1]
    assert [line for paragraph in result for line in paragraph] == lines


def test_split_paragraphs_on_an_empty_page():
    assert split_paragraphs([], STATS) == []


def test_split_paragraphs_finds_a_new_paragraph_beside_a_drop_cap():
    result = split_paragraphs(join_drop_cap(IDX15), STATS)
    assert [paragraph[0]["text"][:6] for paragraph in result] == ["“Well,", "“I’ve "]


# letter endings as extracted (numbers from the raw JSON)
# the gap misses both story breaks, and on idx 34 the indent misses it too, so only the size change finds them
IDX54 = [
    tagged("body", "with him; you will like him, won’t you?", x0=36.0, y0=623.6),
    tagged("body", "“Forgive me, remember and love your", x0=61.9, y0=650.8, size=10.8),
    tagged("body", "“NASTENKA.”", x0=61.9, y0=666.6, size=10.8),
    tagged("body", "I read that letter over and over again for a long time; tears", x0=64.8, y0=691.3),
    tagged("body", "At last it fell from my hands and I hid my face.", x0=36.0, y0=712.9),
]
IDX34 = [
    tagged("body", "insulting, even in thought, her who so loved and so loves you.’”", x0=61.9, y0=410.3, size=10.8),
    tagged("body", "“Yes, yes; that’s exactly what I was thinking!” cried Nastenka, and he", x0=36.0, y0=434.9),
    tagged("body", "beamed with delight.", x0=36.0, y0=456.5),
]


def test_split_paragraphs_idx54_where_gap_and_indent_disagree():
    # the letter has no indent, but +27.2 starts a paragraph
    # the story resumes at the indent after only +24.7, under the 25.92 limit, in a bigger font
    result = split_paragraphs(IDX54, STATS)
    assert sizes(result) == [1, 2, 2]
    assert [paragraph[0]["text"][:6] for paragraph in result] == ["with h", "“Forgi", "I read"]


def test_split_paragraphs_idx34_story_resumes_after_a_letter():
    # at the margin after +24.6, so only the bigger font marks the break
    result = split_paragraphs(IDX34, STATS)
    assert sizes(result) == [1, 2]
    assert result[1][0]["text"].startswith("“Yes, yes")


@pytest.mark.parametrize("texts, joined", [
    (["was a", "night"], "was a night"),
    (["Sleeper ", "wakes,” ", "used"], "Sleeper wakes,” used"),  # same-row pieces already end in a space
    (["dear to-", "morrow."], "dear to-morrow."),
    (["no one —", "absolutely"], "no one — absolutely"),  # only a hyphen joins with no space
])
def test_join_lines(texts, joined):
    assert join_lines([tagged("body", text) for text in texts]) == joined


@pytest.mark.parametrize("paragraph, expected", [
    ([tagged("body", "NASTENKA’S HISTORY")], "heading"),  # idx 26
    ([tagged("body", "MORNING")], "heading"),  # idx 53
    ([tagged("heading", "CHAPTER I. INSOMNIA")], "heading"),
    ([tagged("body", "“NASTENKA.”", size=10.8)], "paragraph"),  # a small font and quotes
    ([tagged("body", "“NASTENKA.”")], "paragraph"),
    ([tagged("body", "NASTENKA", size=10.8)], "paragraph"),
    ([tagged("body", "WE ASSURE"), tagged("body", "THE PROPRIETOR")], "paragraph"),  # not one line
    ([tagged("body", "Good-bye.")], "paragraph"),
])
def test_page_blocks_types(paragraph, expected):
    assert page_blocks([paragraph], STATS) == [{"type": expected, "text": join_lines(paragraph)}]


@pytest.mark.parametrize("x1, text, share, expected", [
    (558.9, "of the wind blowing up past him. It occurred", 0.76, True),
    (557.4, "just inside the tolerance", 0.76, True),
    (559.3, "a sentence can end at the edge.", 0.76, True),  # 12 of Sleeper's page joins need the edge, not punctuation
    (422.1, "the hair will go on growing—”", 0.76, False),
    (287.9, "Those days for not altogether", 0.76, False),
    (300.0, "and then he went", 0.4, True),  # punctuation, in a book whose lines mostly stop short
    (559.3, "and then he went.", 0.4, False),
    (300.0, "“Who are you?”", 0.4, False),
    (300.0, "particularly happy here. . . . ”", 0.4, False),
])
def test_ends_mid_paragraph(x1, text, share, expected):
    assert ends_mid_paragraph(line(text, x1=x1), {**STATS, "full_share": share}) == expected


def short(text, y0=100.0):
    return line(text, y0=y0, x1=300.0)


def clean(*pages, toc=()):
    data = remove_furniture({"source": "a_novel.pdf", "toc": list(toc), "pages": list(pages)})
    return clean_book(data, STATS, classify_pages(data, STATS))


def test_clean_book_writes_book_and_page_fields():
    pages = [page(i, *lines, line(str(i + 1), y0=800.0)) for i, lines in enumerate([
        [short("A Novel")],
        [heading("Chapter One", y0=50.0), line("It was a long night and", y0=100.0), line("dear to-", y0=121.6)],
        [short("morrow it ended.")],
        [],
        [heading("Chapter Two", y0=50.0), line("A line that reaches the edge.", y0=100.0)],
        [heading("Chapter Three", y0=50.0), short("A new chapter, not a continuation.")],
    ])]
    book = clean(*pages, toc=[[1, "Chapter One", 2], [1, "Chapter Two", 5], [1, "Chapter Three", 6]])
    assert (book["schema_version"], book["source"], book["stats"]) == (1, "a_novel.pdf", STATS)
    assert book["chapters"][0] == {"title": "Chapter One", "page_index": 1}
    assert book["pages"][1] == {
        "page_index": 1, "page_label": "", "printed_page": 2, "kind": "body", "continues_previous": False,
        "blocks": [{"type": "heading", "text": "Chapter One"},
                   {"type": "paragraph", "text": "It was a long night and dear to-"}],
        "removed": ["2"],
    }
    assert [p["kind"] for p in book["pages"]] == ["front_matter", "body", "body", "blank", "body", "body"]
    assert [p["continues_previous"] for p in book["pages"]] == [False, False, True, False, False, False]
    assert book["pages"][3]["blocks"] == []
    assert json.loads(json.dumps(book, ensure_ascii=False)) == book


def test_continues_previous_looks_past_blank_and_image_pages():
    book = clean(page(0, heading("Chapter One", y0=50.0), line(BODY, y0=100.0)),
                 page(1),
                 {**page(2), "has_images": True},
                 page(3, short("the rest of the sentence.")),
                 toc=[[1, "Chapter One", 1]])
    assert [p["kind"] for p in book["pages"]] == ["body", "blank", "body", "body"]
    assert [p["continues_previous"] for p in book["pages"]] == [False, False, False, True]


def test_clean_book_keeps_every_character_on_every_page():
    pages = [page(0, short("A Novel"), line("1", y0=800.0)),
             page(1, line("I", y0=89.6, y1=159.7, x1=64.1, size=72.0), line("t was to-", x0=65.5, y0=91.4),
                  line("morrow.", y0=113.0), line("2", y0=800.0)),
             page(2, short("ii"), line("3", y0=800.0)),
             page(3, short("the end."), line("4", y0=800.0))]
    book = clean(*pages)
    for raw, cleaned in zip(pages, book["pages"]):
        text = "".join(block["text"] for block in cleaned["blocks"]) + "".join(cleaned["removed"])
        assert chars(text) == chars(text_of(raw["lines"]))


@pytest.mark.parametrize("k", [0, 1])
def test_page_numbers_move_to_printed_page(k):
    pages = [numbered(i, k) for i in range(8)]
    pages[2]["page_label"] = "iii"
    data = remove_furniture({"pages": pages})
    assert data["page_offset"] == k
    assert [p["printed_page"] for p in data["pages"]] == [i + k for i in range(8)]
    assert [p["page_label"] for p in data["pages"]] == ["", "", "iii", "", "", "", "", ""]  # raw labels stay
    assert [text_of(p["removed"]) for p in data["pages"]] == [str(i + k) for i in range(8)]
    assert all(len(p["lines"]) == 2 for p in data["pages"])


@pytest.mark.parametrize("k", [0, 1])
def test_number_that_does_not_fit_k_stays(k):
    pages = [numbered(i, k) for i in range(8)]
    pages[3]["lines"][2]["text"] = "1899"
    data = remove_furniture({"pages": pages})
    assert data["page_offset"] == k
    assert data["pages"][3]["removed"] == []
    assert data["pages"][3]["printed_page"] is None


@pytest.mark.parametrize("k", [0, 1])
def test_page_numbers_can_sit_at_top_or_bottom(k):
    data = remove_furniture({"pages": [numbered(i, k, top=i % 4 != 0) for i in range(8)]})
    assert [text_of(p["removed"]) for p in data["pages"]] == [str(i + k) for i in range(8)]


def test_book_without_page_numbers_keeps_its_lines_and_labels():
    pages = [page(i, line(f"{BODY} {i}", y0=100.0), line(f"Last line {i}", y0=800.0)) for i in range(8)]
    pages[2]["page_label"] = "iii"
    pages[5]["lines"].append(line("6", y0=900.0))  # a number on one page is no numbering
    data = remove_furniture({"pages": pages})
    assert data["page_offset"] is None
    assert all(p["removed"] == [] and p["printed_page"] is None for p in data["pages"])
    assert data["pages"][2]["page_label"] == "iii"


def with_header(p, x0=36.0):
    return {**p, "lines": [*p["lines"], line("A   Novel", x0=x0, y0=50.0)]}


def test_repeated_header_goes_wherever_it_sits():
    # mirrored margins, and the number shares the header's row
    pages = [with_header(numbered(i, 1, top=True), x0=400.0 if i % 2 else 36.0) for i in range(8)]
    pages[4]["lines"][-1]["text"] = "A Novel"  # whitespace differs between pages
    data = remove_furniture({"pages": pages})
    assert all(len(p["lines"]) == 2 for p in data["pages"])
    assert [len(p["removed"]) for p in data["pages"]] == [2] * 8


def test_line_repeated_on_a_few_pages_stays():
    pages = [numbered(i, 1) for i in range(12)]
    for p in pages[:2]:
        p["lines"].append(line("“No.”", y0=50.0))
    data = remove_furniture({"pages": pages})
    assert all("“No.”" in text_of(p["lines"]) for p in data["pages"][:2])


def test_page_with_only_a_header_and_number_is_blank():
    pages = [with_header(numbered(i, 1)) for i in range(8)]
    pages[3]["lines"] = pages[3]["lines"][2:]
    assert not is_blank(pages[3])
    assert is_blank(remove_furniture({"pages": pages})["pages"][3])


def test_remove_furniture_keeps_every_character_and_its_input():
    pages = [with_header(numbered(i, 1)) for i in range(8)]
    before = copy.deepcopy(pages)
    data = remove_furniture({"pages": pages})
    assert pages == before
    for p, raw in zip(data["pages"], before):
        assert chars(text_of(p["lines"] + p["removed"])) == chars(text_of(raw["lines"]))


def test_load_raw_rejects_old_schema(tmp_path):
    path = tmp_path / "old.json"
    path.write_text(json.dumps({"schema_version": 1}), encoding="utf-8")
    with pytest.raises(ValueError, match="schema_version 1"):
        load_raw(path)


def test_clean_raw_rejects_old_schema():
    with pytest.raises(ValueError, match="schema_version 1"):
        clean_raw({"schema_version": 1, "pages": []})


@pytest.fixture
def white_nights_raw():
    if not WHITE_NIGHTS_RAW.is_file():
        pytest.skip("data/raw/white_nights.json isn't there")
    return load_raw(WHITE_NIGHTS_RAW)


def test_clean_raw_runs_every_cleaning_step(white_nights_raw):
    data = remove_furniture(white_nights_raw)
    stats = book_stats(data)
    assert clean_raw(white_nights_raw) == clean_book(data, stats, classify_pages(data, stats))


def test_print_summary_needs_only_the_raw_and_clean_book(white_nights_raw, capsys):
    print_summary(white_nights_raw, clean_raw(white_nights_raw))
    out = capsys.readouterr().out
    assert out.startswith("white_nights.pdf\n")
    for label in ("body font:", "furniture:", "body:", "chapters:", "blocks:", "continues:"):
        assert label in out
    assert "cleaning changed the characters" not in out
