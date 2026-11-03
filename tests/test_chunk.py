import pytest

from rag.chunk import DEFAULT_SIZE, chapter_of, chunk_units, same_text, split_text


def para(text):
    return {"type": "paragraph", "text": text}


def head(text):
    return {"type": "heading", "text": text}


def page(i, *blocks, kind="body"):
    return {"page_index": i, "kind": kind, "blocks": list(blocks)}


CHAPTERS = [{"title": "Chapter One", "page_index": 2}, {"title": "Chapter Two", "page_index": 4},
            {"title": "Chapter Three", "page_index": 4}]


def test_chapter_of_is_the_last_chapter_started_by_that_page():
    assert chapter_of(1, CHAPTERS) is None
    assert chapter_of(2, CHAPTERS) == "Chapter One"
    assert chapter_of(3, CHAPTERS) == "Chapter One"
    assert chapter_of(9, CHAPTERS) == "Chapter Three"  # two chapters start on idx 4: the later one


def test_the_default_size_is_2000():
    assert DEFAULT_SIZE == 2000
    assert chunk_units("a_novel", NOVEL) == chunk_units("a_novel", NOVEL, size=2000)


def book(*pages):
    return {"chapters": [{"title": "One", "page_index": 1}, {"title": "Two", "page_index": 3}], "pages": list(pages)}


NOVEL = book(
    page(0, para("Front matter."), kind="front_matter"),
    page(1, head("ONE"), para("aaaa."), para("bbbb.")),
    page(2, para("cccc."), para("dddd.")),
    page(3, head("TWO"), para("eeee.")),
    page(4, kind="blank"),
    page(5, para("License."), kind="back_matter"),
)


def texts(units):
    return [unit["text"] for unit in units]


def test_split_text_leaves_a_short_paragraph_alone():
    assert split_text("He went. She stayed.", 100) == ["He went. She stayed."]


def test_split_text_cuts_at_sentence_ends():
    text = "He went home. “Did she stay?” he asked. She stayed . . . and waited!"
    pieces = split_text(text, 30)
    assert pieces == ["He went home.", "“Did she stay?” he asked.", "She stayed . . . and waited!"]
    assert all(len(piece) <= 30 for piece in pieces)


def test_split_text_cuts_a_sentence_longer_than_the_size_at_spaces():
    pieces = split_text("one two three four five six seven eight nine ten.", 15)
    assert all(len(piece) <= 15 for piece in pieces)
    assert " ".join(pieces) == "one two three four five six seven eight nine ten."


def test_merges_paragraphs_up_to_the_size():
    assert texts(chunk_units("a_novel", NOVEL, size=20)) == ["ONE\naaaa.\nbbbb.", "cccc.\ndddd.", "TWO\neeee."]


def test_crosses_pages_and_records_them():
    first = chunk_units("a_novel", NOVEL, size=30)[0]
    assert first == {"book": "a_novel", "id": "a_novel-0", "text": "ONE\naaaa.\nbbbb.\ncccc.\ndddd.", "pages": [1, 2],
                     "chapter": "One", "blocks": [[1, 0], [1, 1], [1, 2], [2, 0], [2, 1]]}


def test_never_crosses_a_chapter_boundary():
    units = chunk_units("a_novel", NOVEL, size=1000)
    assert texts(units) == ["ONE\naaaa.\nbbbb.\ncccc.\ndddd.", "TWO\neeee."]
    assert [unit["chapter"] for unit in units] == ["One", "Two"]


def test_a_heading_starts_a_chunk_and_headings_in_a_row_stay_together():
    data = book(page(1, head("ONE"), para("aaaa."), head("MORNING"), para("bbbb.")),
                page(3, head("TWO"), head("A bold sentence."), para("cccc.")))
    assert texts(chunk_units("a_novel", data, size=1000)) == ["ONE\naaaa.", "MORNING\nbbbb.",
                                                              "TWO\nA bold sentence.\ncccc."]


def test_a_long_paragraph_is_split_across_chunks():
    data = book(page(1, para("First sentence here. Second sentence here. Third one."), para("Next.")))
    units = chunk_units("a_novel", data, size=25)
    assert texts(units) == ["First sentence here.", "Second sentence here.", "Third one.\nNext."]
    assert [unit["blocks"] for unit in units] == [[[1, 0]], [[1, 0]], [[1, 0], [1, 1]]]


def test_overlap_repeats_trailing_paragraphs():
    data = book(page(1, para("aaaa."), para("bbbb."), para("cccc."), para("dddd.")))
    assert texts(chunk_units("a_novel", data, size=11, overlap=1)) == ["aaaa.\nbbbb.", "bbbb.\ncccc.", "cccc.\ndddd."]
    assert texts(chunk_units("a_novel", data, size=11)) == ["aaaa.\nbbbb.", "cccc.\ndddd."]


def test_overlap_is_dropped_when_it_leaves_no_room():
    data = book(page(1, para("aaaa."), para("bbbb."), para("cccc.")))
    assert texts(chunk_units("a_novel", data, size=9, overlap=1)) == ["aaaa.", "bbbb.", "cccc."]


def test_overlap_never_crosses_a_heading_or_a_chapter():
    data = book(page(1, para("aaaa."), head("MORNING"), para("bbbb.")), page(3, para("cccc.")))
    assert texts(chunk_units("a_novel", data, size=14, overlap=2)) == ["aaaa.", "MORNING\nbbbb.", "cccc."]


def test_prefix_goes_only_into_the_text_to_embed():
    plain, prefixed = chunk_units("a_novel", NOVEL, size=1000), chunk_units("a_novel", NOVEL, size=1000, title="A Novel")
    assert "embed_text" not in plain[0]
    assert prefixed[0]["embed_text"] == "A Novel — One\nONE\naaaa.\nbbbb.\ncccc.\ndddd."
    assert texts(prefixed) == texts(plain)


def test_prefix_without_a_chapter_is_the_title_alone():
    data = {"chapters": [], "pages": [page(1, para("aaaa."))]}
    assert chunk_units("a_novel", data, size=100, title="A Novel")[0]["embed_text"] == "A Novel\naaaa."


LONG = ("It was a wonderful night, such a night as is only possible when we are young. The sky was so starry! "
        "One could not help asking oneself whether ill-humoured people could live under such a sky? “Yes,” he said. ")
MIXED = book(
    page(0, para("Front matter."), kind="front_matter"),
    page(1, head("FIRST NIGHT"), para(LONG * 3), para("Short line."), para("“Who is it?”")),
    page(2, para(LONG), head("NASTENKA’S HISTORY"), para("Another paragraph.")),
    page(3, head("SECOND NIGHT"), head("A bold sentence."), para(LONG * 2), para("The end.")),
)


@pytest.mark.parametrize("size", [40, 120, 300, 1000, 5000])
def test_invariant_every_block_once_nothing_lost_or_added(size):
    units = chunk_units("a_novel", MIXED, size=size)
    assert same_text(MIXED, units)
    for text in ("Short line.", "“Who is it?”", "Another paragraph.", "The end."):
        assert sum(text in unit["text"] for unit in units) == 1
    assert all(len(unit["text"]) <= size for unit in units)


def test_same_text_notices_a_lost_or_repeated_paragraph():
    units = chunk_units("a_novel", NOVEL, size=20)
    assert not same_text(NOVEL, units[1:])
    assert not same_text(NOVEL, units + units[-1:])
