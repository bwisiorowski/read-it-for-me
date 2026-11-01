# Stage 1a notes: raw text of white_nights.pdf

Source: `data/pdf/white_nights.pdf`, extracted with `scripts/extract_pages.py` (PyMuPDF 2.0, plain `page.get_text()`).
57 pages, 50 with text, 1549 text lines, no images.

- **Where:** `idx` = `page_index` (0-based), `p` = page number in a PDF viewer (idx + 1). The book has no printed page numbers (see 10).
- **Snippet:** JSON strings copied from the output file. `\n` is a line break in the text.

## 1. Line breaks inside paragraphs

- **What:** Every visual line ends with `\n`, so sentences are cut in the middle.
- **Where:** idx 5 / p 6, idx 20 / p 21
- **Snippet:** `“How are you? I am being redecorated to-morrow;” or, “I was almost burnt down\nand had such a fright,” and so on.`
- **How often:** Every text page (1549 lines on 50 pages).
- **Fix idea:** Join lines inside a paragraph with a space (1b step 4).
- **Risk:** Needs paragraph breaks first (see 2). Joining a heading or the contents page would glue them into prose.

## 2. Paragraph breaks look like line breaks

- **What:** No blank line or indent between paragraphs. A paragraph end is the same `\n` as a wrapped line.
- **Where:** idx 16 / p 17
- **Snippet:** `“Why, do you never talk to any one?”\n“Strictly speaking, with no one.”\n“Who are you then? Explain yourself! Stay, I guess: most likely, like me you\nhave a grandmother.`
- **How often:** Every text page, mostly in dialogue.
- **Fix idea:** End a paragraph when a line ends with `.` `?` `!` `”` `’` and is clearly shorter than a full line, or when the next line starts with `“`.
- **Risk:** Wrong guesses merge two speakers into one paragraph or split one paragraph in two. No text is lost, but chunk boundaries move.
- **Superseded by 14:** This is only true of the plain text. Layout gives a reliable signal: the paragraph indent x plus a bigger y gap.

## 3. Text continues across pages

- **What:** Most body pages end mid-sentence, and the rest is at the top of the next page.
- **Where:** idx 5 / p 6 → idx 6 / p 7, idx 29 / p 30 → idx 30 / p 31
- **Snippet:** `was making\n` + `his way to the bosom of his family`, and `I said good-afternoon,\n` + `too.\n`
- **How often:** Most pages (34 of 48 body pages).
- **Fix idea:** Keep text per page in 1b. Only record that the page starts mid-sentence, so chunking (Stage 3) can join across pages and cite both pages.
- **Risk:** Joining pages in 1b would break per-page citations.
- **Better signal (14):** If a page's first body line starts at the margin, not the indent, its paragraph continues from the previous page. That's the boundary chunking needs.

## 4. Drop caps split from their word

- **What:** The large first letter of each chapter comes out as its own line.
- **Where:** idx 4 / p 5, idx 15 / p 16, idx 37 / p 38, idx 45 / p 46
- **Snippet:** `I\nt was a wonderful night`, `“W\nell, so you have survived!”`, `T\no-day was a gloomy`, `M\ny God, how it has all ended!`
- **How often:** A few times (4, the first line of each chapter).
- **Fix idea:** On a chapter's first page, if the first line is one letter (maybe after `“`), join it to the next line without a space.
- **Risk:** A real one-word line like "I" or "A" gets glued to the next word ("Iwent"). Limit the rule to chapter-start pages.
- **Superseded by 14:** Layout gives a reliable signal: the drop cap is 5× the body size, so there's no need to guess from the text or limit the rule to chapter pages.

## 5. Chapter headings at the end of the page

- **What:** On chapter-start pages the heading is the last line, after the body text, because extraction follows the PDF's drawing order.
- **Where:** idx 4 / p 5, idx 15 / p 16, idx 37 / p 38, idx 45 / p 46, and the contents page idx 2 / p 3
- **Snippet:** `and I am to have a new storey in May,” or,\nFIRST NIGHT\n`, `First Night\nSecond Night\nThird Night\nFourth Night\nTABLE OF CONTENTS\n`
- **How often:** A few times (5).
- **Fix idea:** Move a last line that matches a TOC title (ignoring case) to the top of the page. `get_text(sort=True)` also puts the heading first, but I only checked that on idx 4.
- **Risk:** `sort=True` changes the order on every page. On idx 4 it also moved the drop cap "I" away from "t was" and added leading spaces.
- **Superseded by 14:** Sorting the layout lines by `(y0, x0)` puts the heading first (y 46.0), so no TOC-title matching is needed. The drop cap (y 89.6) still comes before "t was" (y 91.4).

## 6. Section headings inside the text, and a look-alike

- **What:** Two all-caps subheadings sit in the text with nothing marking them. An all-caps letter signature looks the same.
- **Where:** idx 26 / p 27, idx 53 / p 54. Look-alike: idx 54 / p 55
- **Snippet:** `“And so let us begin my history!”\nNASTENKA’S HISTORY\n“Half my story you know already`, `vanished from my sight.\nMORNING\nMy night ended with the morning.`, look-alike `“Forgive me, remember and love your\n“NASTENKA.”\n`
- **How often:** A few times (2, plus 1 look-alike).
- **Fix idea:** Keep a short all-caps line as its own paragraph and never join it into prose.
- **Risk:** Treating every all-caps line as a heading turns the signature into a section title. These headings are not in the bookmark TOC, so Stage 8 can't confirm them there.

## 7. Blank pages

- **What:** 7 pages have no text at all.
- **Where:** idx 1 / p 2, idx 3 / p 4, idx 14 / p 15, idx 36 / p 37, idx 43 / p 44, idx 44 / p 45, idx 56 / p 57
- **Snippet:** `"text": ""`
- **How often:** A few times (7: after the title, before each chapter, at the end).
- **Fix idea:** `"kind": "blank"` (1b step 5). None of them have images, so they are not scans.
- **Risk:** In other books, a page with only a figure or a scan also has empty text. Check `has_images` before calling a page blank.

## 8. Front matter: title page and contents page

- **What:** idx 0 is the title page with a source URL, and idx 2 is the contents page. Neither is story text.
- **Where:** idx 0 / p 1, idx 2 / p 3
- **Snippet:** `Translated by Constance Garnett\nhttps://TheVirtualLibrary.org\n`
- **How often:** Once each.
- **Fix idea:** Mark idx 0 `"kind": "front_matter"` and idx 2 `"kind": "toc"`, and keep title, author and translator as book metadata.
- **Risk:** Removing these pages loses answers like "who translated it?", so mark them, don't delete them. A rule like "everything before the first chapter" would mislabel a real preface in a study text.
  The PDF comes from TheVirtualLibrary.org. Check their terms for redistributing it, and credit them in the README.

## 9. Bookmark TOC points at blank pages

- **What:** `get_toc()` page numbers start at 1, and each chapter points at the blank page before its text. The first entry, "Top", is not a chapter.
- **Where:** First Night → idx 3 (blank), text starts at idx 4. Same for idx 14 → 15, 36 → 37, 44 → 45.
- **Snippet:**
  ```
      [
        1,
        "First Night",
        4
      ],
  ```
- **How often:** Every chapter (4), plus "Top".
- **Fix idea:** idx = page - 1, then step forward to the first non-blank page. Skip "Top". Stage 8 needs this.
- **Risk:** Using the 1-based number as `page_index` is off by one. Stepping past a figure-only page would start the chapter too late.

## 10. No page labels and no printed page numbers

- **What:** `page_label` is empty on every page and no line in the text is a page number. Citations can only use the page's position in the PDF.
- **Where:** Every page, e.g. idx 0 / p 1
- **Snippet:** `"page_label": ""`
- **How often:** Every page (0 of 57 labeled).
- **Fix idea:** Use idx + 1 for citations and record that it is a PDF position, not a printed number. 1b steps 2 and 6 have nothing to do for this book.
- **Risk:** Citations won't match a printed edition. A later book with real labels must not get the fallback.

## 11. Hyphens at line ends are real compounds

- **What:** 5 lines end with a hyphen, and all are words that keep their hyphen. None is a word broken by hyphenation.
- **Where:** idx 15 / p 16, idx 20 / p 21, idx 40 / p 41, idx 51 / p 52
- **Snippet:** `to-\nmorrow.`, `open-\neyed`, `far-\naway`
- **How often:** A few times (5).
- **Fix idea:** Join `-\n` without a space and keep the hyphen. The book writes "to-morrow" elsewhere too (idx 5). 1b step 3 isn't needed here.
- **Risk:** In a book with real hyphenation this gives "litera-ture". Checking whether the joined word appears elsewhere without the hyphen handles both cases.
  Search: a query for "tomorrow" won't match "to-morrow" in BM25. Fold hyphens in `normalize_for_search()` (Stage 7). Same for "to-day" and "any one".

## 12. Spaced ellipses

- **What:** Ellipses are written as `. . .`, sometimes with a space before the closing quote, and a few break across a line.
- **Where:** idx 11 / p 12, idx 7 / p 8
- **Snippet:** `particularly happy here. . . . ”\n`, `for the fleeting distraction.\n. . . And you grieve`
- **How often:** Often (177 times on 38 pages; 40 before `”`; 5 across a line).
- **Fix idea:** Keep `. . .` unchanged in the clean text, so it matches the PDF and the raw text. In `normalize_for_search()` (Stage 7), replace 3 or 4 spaced dots (`\.(?: \.){2,3}`) with `…`. A plain `. . .` replacement breaks the four-dot case (`here. . . . ”` → `here… .”`).
- **Risk:** If this isn't done, a sentence splitter cuts at every dot. If it is done, a quote copied from the clean text no longer matches the raw text exactly.

## 13. Typographic characters

- **What:** The book uses curly quotes, em dashes and a few accented letters, and `’` is both the apostrophe and the closing single quote.
- **Where:** idx 30 / p 31, idx 6 / p 7, idx 54 / p 55, idx 41 / p 42
- **Snippet:** `“‘Aren’t you dull,’ he said, ‘`, `but no one —\nabsolutely no one —`, `dearie ——” Matrona began.`, `answered Nastenka naïvely.`
- **How often:** Every page (’ 337, ‘ 59, — 122, with 11 at a line end and 5 at a line start; é and ï once each). There are no straight quotes.
- **Fix idea:** Keep them in the clean text. Fold `’` and `‘` to `'` only when building the BM25 index and for queries.
  All character folding (quotes, ellipses, hyphens) lives in one `normalize_for_search()` function, used for the BM25 index and queries. Stored text is never changed.
- **Risk:** Changing them in the stored text breaks exact quotes. Stripping accents (naïvely → naively) would destroy Polish letters later.

## 14. Layout data (`get_text("dict")`)

- **What:** Line positions and fonts mark paragraphs, drop caps and chapter headings. Block numbers don't: almost every line is its own block, with only 3 blocks in the book holding more than one line.
  - **Paragraphs:** All body text is Georgia 14.4. A paragraph's first line starts at x 64.8 and the other lines at x 36.0 (363 vs 1152 lines). A new paragraph also leaves a bigger gap (y +28.8 instead of +21.6).
  - **Drop caps:** Georgia 72.0, 5× the body size. The 3 lines beside one start at x 65.5.
  - **Chapter headings:** Georgia-Bold small caps (14.1/20.2), centered, at y 46.0, the top of the page, even though they are extracted last.
  - **Inline headings:** NASTENKA’S HISTORY (and MORNING) use the body font and the paragraph indent. Nothing but the capitals sets them apart.
  - **Letters:** `“NASTENKA.”` is not in the body font. It's in the 10.8 letter font, like the letter on idx 34. It is also out of order: its y (650.8) puts it before "I read that letter…" (y 691.3), but it's extracted last.
- **Where:** idx 4 / p 5, idx 16 / p 17, idx 26 / p 27, idx 54 / p 55
- **Snippet:** Output of a `show_lines(idx)` helper. Columns: block, x0, y0, fonts, text (cut at 55 characters).
  ```
    2   64.8   97.9  Georgia/14.4            “Who are you then? Explain yourself! Stay, I guess: mos
    3   36.0  119.5  Georgia/14.4            have a grandmother. She is blind and will never let me
    0   36.0   89.6  Georgia/72.0            I
    1   65.5   91.4  Georgia/14.4            t was a wonderful night, such a night as is only possib
   33  241.6   46.0  Georgia-Bold/14.1,Georgia-Bold/20.2  FIRST NIGHT
   28   64.8  702.8  Georgia/14.4            NASTENKA’S HISTORY
   30   61.9  666.6  Georgia/10.8            “NASTENKA.”
  ```
- **How often:** Every page. 4 drop caps, 5 bold headings (4 chapters plus TABLE OF CONTENTS), 2 letters in 10.8. About 14 lines contain italics (book titles, emphasis), which plain text drops.
- **Fix idea:**
  - **Note 2:** A line at the indent x starts a paragraph, and the bigger y gap confirms it. Layout replaces the text guess.
  - **Note 4:** A span much bigger than the body size is a drop cap. Join it to the next line. The rule no longer needs to be limited to chapter pages.
  - **Note 5:** Find headings by bold font and centering, or sort lines by y. Sorting by y also puts the idx 54 letter ending and the idx 0 URL in their right place.
  - **Note 6:** Layout doesn't help find these headings, so it's still all-caps text. But "all caps and body font" excludes `“NASTENKA.”`.
- **Risk:**
  - **Other PDFs:** Other books may not indent paragraphs (they may use spacing instead), and their margins and font sizes differ. Don't hardcode 36.0/64.8/14.4.
  - **Per-book stats:** Compute the values per book, not per page. On a dialogue-heavy page most lines can be paragraph starts, so that page's most common x could be the indent. From all body-font lines: body size = most common size, margin = most common x, indent = most common x clearly greater than the margin, normal line gap = most common y gap. Sanity-check that the indent is greater than the margin and appears on at least a few percent of lines.
  - **Mirrored margins:** Some books mirror margins on left and right pages. White Nights doesn't. If a book does, compute the stats separately for even and odd pages.
  - **Drop caps:** The lines beside a drop cap start at x 65.5, only 0.7 from the body indent (64.8), so the book margin and indent don't work there.
    - **Beside:** A line is beside the cap when its `y0` is within the cap's `y0`–`y1` **and** its `x0` ≥ the cap's `x1`. On idx 4 the margin line at y 156.2 is inside the y range (up to 159.7) but left of `x1` (64.1), so it isn't beside.
    - **Local margin:** Beside lines get a local margin, the `x0` of the first beside line. The indent there is that margin + 28.8.
  - **idx 15:** A line beside the drop cap can start a paragraph. Its first beside line is at x 137.5 (the cap ends at 135.8), and `“I’ve been here…` starts at 166.3 = 137.5 + 28.8 after a +28.8 gap. So "beside lines never start a paragraph" is wrong.
  - **Title page:** "White Nights" and "Fyodor Dostoyevsky" are 28.8, exactly 2× the body size, so "≥ 2× body" isn't a safe drop-cap rule. Use ≥ 3× (the caps are 5×) plus "one letter after an optional quote", and tag only body pages.
  - **Letters:** The letter lines (size 10.8) don't follow the body indent rule.
    - On idx 34, every letter line starts at x 61.9, with no indent.
    - Each letter paragraph is its own block (24, 25) and starts with `“‘`.
    - A new letter paragraph leaves a bigger gap (y +21.6 instead of +15.8).
    - The idx 34 letter is also extracted out of order, after body text lower on the page, just like the idx 54 signature.

    The final letter on idx 53–54 is in the body font. Only its closing is 10.8. Decision: no separate letter rule (see Decisions).
  - **Sorting by y:** This breaks two-column pages and footnotes.
  - **Scans:** Scanned or OCR'd PDFs have no reliable font data.
  - **Pipeline:** 1b only reads `data/raw/`. Resolved: see Decisions.

## Decisions

- **Layout:** Layout is saved in raw JSON (`schema_version` 2: `width`, `height` and `lines` per page). 1b never opens the PDF.
- **One font per line:** `size` is the largest span size, and `font` and `bold` come from the span with the most characters. Italic words inside a line are lost (about 14 lines in this book). Store spans if a book needs them.
- **Rounding:** Coordinates are rounded to 1 decimal.
- **Check:** `extract_pages.py` warns if a page's `text` and `lines` don't hold the same non-whitespace characters. White Nights: all 57 pages match.
- **Cleaning check:** `clean_pages.py` warns if cleaning changes a body page's non-whitespace characters. White Nights: all 48 body pages match.
- **Blank pages:** A page is blank when it has no images and its text is empty or only a page number (`12`, `xiv`). A page whose text matches a TOC title is never blank.
- **Letters:** They get no rule of their own. Letter lines are treated as ordinary paragraphs (the line-gap rule). The letter font only mattered for keeping `“NASTENKA.”` from becoming a heading, and the body-font check in the inline-heading rule already does that.
- **1b scope:**
  - **Rules:** Headings, paragraphs (falling back to the line-gap rule when a book has no indent) and the drop-cap join.
  - **Done when:** White Nights and one private PDF both give sensible paragraphs and headings, and the character check passes.
  - **After that:** Move on to Stage 2. Come back only if the Stage 6 eval shows chunk quality is the problem.

## Not found in this book

These 1b steps have nothing to fix here:

- **Odd characters:** No ligatures, soft hyphens, non-breaking spaces or control characters (step 1).
- **Headers and footers:** No header, footer or page number repeats on 3 or more pages (step 2).
- **Hyphenation:** No words broken by hyphenation (step 3, see 11).
- **Printed page numbers:** None to record (step 6, see 10).
- **Whitespace and scans:** No leading or trailing spaces on lines, and no image-only pages.
