# Stage 1 notes: from PDF to clean pages

The two test books, the problems they show, and what the scripts do about them. "Sleeper" means *When the Sleeper Wakes*. A note that names no book is about White Nights.

Extracted with `scripts/extract_pages.py` (PyMuPDF 2.0, `page.get_text()` plus layout lines from `get_text("dict")` (schema 2)), then read by `scripts/clean_pages.py`.

| | White Nights | Sleeper |
|---|---|---|
| Source | `data/pdfs/white_nights.pdf` | `data/pdfs/when_the_sleeper_wakes.pdf` (Project Gutenberg eBook #775) |
| Pages | 57, 50 with text | 271, 270 with text |
| Text lines | 1549 | 8662 |
| Bookmarks | 5 | 28 |
| Images | none | idx 0–1 |
| Body font | Georgia 14.4 | Tahoma 15.0 |
| Margin, indent | 36.0, 64.8 | 77.0, 92.0 |
| Line gap, paragraph gap | 21.6, 28.8 | 18.0, 21.7 |
| Page kinds | 48 body, 7 blank, 1 toc, 1 front matter | 249 body, 11 back matter, 5 blank, 4 front matter, 2 toc |
| Chapters | 4 | 24 |
| Blocks on body pages | 405 paragraphs, 6 headings | 1818 paragraphs, 26 headings |
| Pages continuing the one before | 36 of 48 | 144 of 249 |
| Printed page numbers | none | 270, `k = 0` |

## 1b done

`clean_pages.py` turns `data/raw/<book>.json` into `data/clean/<book>.json`. Both test books give sensible headings and paragraphs. On every page, the blocks plus `removed` hold the same non-whitespace characters as the raw page.

**What works:**

- **Page kinds:** blank, toc, front_matter, body and back_matter, using the Gutenberg markers when a book has them (see 7, 8, 17, 18).
- **Page numbers and headers:** They move to `removed`, and the number is kept as `printed_page` (see 10).
- **Chapters:** Level-1 bookmarks that equal a heading (see 9, 16).
- **Headings:** Bold lines at least 1.1× the body size or centered on the text column, wrapped ones joined, plus the all-caps inline headings (see 6, 14, 15).
- **Paragraphs:** A bigger gap or a change of tag or font size starts one, and drop caps and line ends are joined (see 1, 2, 4, 11).
- **`continues_previous`:** Goes by the right edge, with punctuation as a fallback (see 3).
- **Output:** Per page: `page_index`, `printed_page`, `kind`, `continues_previous`, `blocks` and `removed`. At book level: `source`, `stats`, `chapters` and `pages`.

**Known limits:**

- **Scans:** Out of scope. A PDF with no text stops at `book_stats`, and OCR'd text has no reliable font data.
- **Chapter-title headers:** They repeat on too few pages to count as headers, so they stay in the text (see 10).
- **Footnotes:** There's no rule for them, so a footnote stays in the page's text and can cut a paragraph that goes on to the next page. Neither test book has any.
- **Italics:** Each line keeps one font, so italic words aren't marked. The words themselves stay.
- **Two columns:** `reading_order` reads straight across them (see 5).
- **Books without bookmarks:** No chapters and no contents page. That's for Stage 8 (see 17).
- **Sentences as headings:** Sleeper's two bookmarked sentences end up as `heading` blocks (see 16).
- **Letters:** The paragraphs inside the idx 34 letter stay together (see 2).
- **Closed-up dashes:** A line ending in a dash stuck to its word gets a space after it, as in `word— next`. That's 32 places in Sleeper. The characters don't change.

**For Stage 3:**

- **Page joins:** Join a `continues_previous` page with a space, but with none after a `-` (Sleeper's `fly-` + `catcher`, idx 157 → 158).
- **Heading blocks:** Keep their text in the chunks, because of the two sentences above.
- **`page_label`:** It stays in raw only. Neither test book has labels, and citations use `printed_page`, or idx + 1 when that's None.

## How to read the notes

- **Where:** `idx` = `page_index` (0-based), `p` = page number in a PDF viewer (idx + 1).
- **Snippet:** JSON strings copied from the raw file. `\n` is a line break in the text.
- **Fix:** "Done" means the code does this now. "Stage N" means it belongs to that later stage.

## 1. Line breaks inside paragraphs

- **What:** Every visual line ends with `\n`, so sentences are cut in the middle. Where Sleeper's justified spacing gets wide, PyMuPDF also splits one visual line into one "line" per word.
- **Where:** idx 5 / p 6, idx 20 / p 21. Sleeper's split lines: idx 58 / p 59
- **Snippet:** `“How are you? I am being redecorated to-morrow;” or, “I was almost burnt down\nand had such a fright,” and so on.` Sleeper's split lines, all with the same `y0`: `"Sleeper "`, `"wakes,” "`, `"used "`
- **How often:** Every text page. Sleeper has 58 same-row pairs on body pages.
- **Fix:** Done: `join_lines` strips each line and joins a paragraph's lines with a space, so same-row pieces don't get a double space.
- **Risk:** A line ending in a dash stuck to its word gets a space after it (`word— next`), though spaced dashes like White Nights' `no one —` need that space.

## 2. Paragraph breaks look like line breaks

- **What:** There's no blank line between paragraphs, so a paragraph end is the same `\n` as a wrapped line. Only the layout shows the break: a new paragraph starts at the indent and leaves a bigger gap.
- **Where:** idx 16 / p 17
- **Snippet:** `“Why, do you never talk to any one?”\n“Strictly speaking, with no one.”\n“Who are you then? Explain yourself! Stay, I guess: most likely, like me you\nhave a grandmother.`
- **How often:** Every text page, mostly in dialogue. The gap and the indent agree on 355 breaks in White Nights and 1568 in Sleeper.
- **Fix:** Done: `split_paragraphs` starts a paragraph when the `y0` to `y0` gap is more than 1.2× the line gap, or when the tag or font size changes. It doesn't use the indent, so a book without one works the same way. The gap also finds breaks the indent can't: White Nights' two letters start with no indent (+27.2), and Sleeper has 3 more such breaks.
- **Risk:**
  - **After a letter:** The story resumes after only +24.7 on idx 54 and +24.6 on idx 34, under the 25.92 limit, so only the size change finds these two breaks. On idx 34 the story also resumes at the margin, so the indent would miss it too.
  - **Inside a letter:** The two paragraphs of the idx 34 letter (+21.6) stay together. A line gap per font size would split them, but it isn't built: it's a new stat for 1 break in two books, based on only 10 pairs of letter lines.
  - **Size:** A line's `size` is its largest span, so one bigger span in a line would start a paragraph. Neither book has that on its body pages.
  - **Tight limit:** Sleeper's paragraph gap is only 1.2× its line gap (21.7 against a limit of 21.6; White Nights: 1.33×).
  - **Wrong guesses:** They merge two speakers into one paragraph or split one paragraph in two. No text is lost, but chunk boundaries move.

## 3. Text continues across pages

- **What:** Most body pages end mid-sentence, and the rest is at the top of the next page.
- **Where:** idx 5 / p 6 → idx 6 / p 7, idx 29 / p 30 → idx 30 / p 31
- **Snippet:** `was making\n` + `his way to the bosom of his family`, and `I said good-afternoon,\n` + `too.\n`
- **How often:** 36 of 48 body pages continue a paragraph. Sleeper: 144 of 249.
- **Fix:** Done: `continues_previous` is true when the previous body page's last line reaches the right edge, within 2.0 of the most common `x1`. If fewer than half of a book's lines reach the edge, `ends_mid_paragraph` goes by end punctuation instead. A page that starts with a heading never continues. Text stays per page, so chunking (Stage 3) can join across pages and cite both.
- **Risk:**
  - **Evidence:** The right edge agrees with "the next page starts at the margin" on every join in both books (44 and 225).
  - **Punctuation:** It's only a fallback. It's wrong on 12 of Sleeper's joins: 8 pages end a sentence but not the paragraph, and 4 end a paragraph with no end punctuation, like `heard—”`. Only unit tests cover it, because both books use the right edge.
  - **Full last lines:** A paragraph whose last line happens to fill the line would look like it continues. Neither book has one at the end of a page.
  - **Joining in 1b:** It would break per-page citations.

## 4. Drop caps split from their word

- **What:** The large first letter of each chapter comes out as its own line, 5× the body size. Sleeper has no drop caps.
- **Where:** idx 4 / p 5, idx 15 / p 16, idx 37 / p 38, idx 45 / p 46
- **Snippet:** `I\nt was a wonderful night`, `“W\nell, so you have survived!”`, `T\no-day was a gloomy`, `M\ny God, how it has all ended!`
- **How often:** A few times (4, the first line of each chapter).
- **Fix:** Done: `tag_line` tags a line `dropcap` when it's at least 3× the body size and is one letter after an optional opening quote. `join_drop_cap` joins it to the first line beside it.
- **Risk:**
  - **Title page:** "White Nights" and "Fyodor Dostoyevsky" are 28.8, exactly 2× the body size, so 2× isn't a safe limit.
  - **Beside:** A line is beside the cap when its `y0` is within the cap's `y0`–`y1` **and** its `x0` ≥ the cap's `x1`. On idx 4 the margin line at y 156.2 is inside the y range (up to 159.7) but left of `x1` (64.1), so it isn't beside.
  - **idx 15:** A line beside the cap can start a paragraph. `“I’ve been here…` follows a +28.8 gap, so the gap rule finds it without measuring an indent beside the cap.

## 5. Chapter headings at the end of the page

- **What:** On chapter-start pages the heading is extracted last, after the body text, because extraction follows the PDF's drawing order. On the page it's at the top (y 46.0).
- **Where:** idx 4 / p 5, idx 15 / p 16, idx 37 / p 38, idx 45 / p 46, and the contents page idx 2 / p 3
- **Snippet:** `and I am to have a new storey in May,” or,\nFIRST NIGHT\n`, `First Night\nSecond Night\nThird Night\nFourth Night\nTABLE OF CONTENTS\n`
- **How often:** A few times (5). Lines are also out of order on idx 0, 34 and 54. In Sleeper only the page number is (see 10).
- **Fix:** Done: `reading_order` sorts lines by `(y0, x0)`. The heading comes first, and the drop cap (y 89.6) still comes before "t was" (y 91.4).
- **Risk:** Sorting by y breaks two-column pages and footnotes.

## 6. Section headings inside the text, and look-alikes

- **What:** Two all-caps subheadings sit in the text in the body font, at the indent, with only the capitals to mark them. An all-caps letter signature and an all-caps line of prose in Sleeper look the same. Sleeper has no inline headings.
- **Where:** idx 26 / p 27, idx 53 / p 54. Look-alikes: idx 54 / p 55, Sleeper idx 211 / p 212
- **Snippet:** `“And so let us begin my history!”\nNASTENKA’S HISTORY\n“Half my story you know already`, `vanished from my sight.\nMORNING\nMy night ended with the morning.`, look-alikes `“Forgive me, remember and love your\n“NASTENKA.”\n` and `PROPRAIET’R. WE ASSURE THE PROPRAIET’R.”`
- **How often:** A few times (2, plus 2 look-alikes).
- **Fix:** Done: `is_inline_heading` makes a one-line paragraph in the body font, in capitals and without double quotes a `heading` block. `“NASTENKA.”` fails on the font and the quotes, and the Sleeper line fails on the quotes and isn't a paragraph of its own.
- **Risk:** A one-line all-caps paragraph that isn't a heading, like a sign, would become one. Neither book has one. These headings are not in the bookmark TOC, so Stage 8 can't confirm them there.

## 7. Blank pages

- **What:** 7 pages have no text at all. 5 of Sleeper's pages hold only a page number.
- **Where:** idx 1 / p 2, idx 3 / p 4, idx 14 / p 15, idx 36 / p 37, idx 43 / p 44, idx 44 / p 45, idx 56 / p 57. Sleeper: idx 14, 67, 124, 185, 248
- **Snippet:** `"text": ""`, Sleeper `"text": "14\n"`
- **How often:** A few times (after the title, before chapters, at the end).
- **Fix:** Done: `is_blank` is true for a page without images whose text is empty or only a page number (`12`, `xiv`). A page where a chapter starts is never blank, because a chapter can be titled "IV".
- **Risk:** A page with only a figure or a scan also has empty text, so a page with images never counts as blank. Sleeper's idx 0–1 stay front matter this way.

## 8. Front matter: title page and contents page

- **What:** idx 0 is the title page with a source URL, and idx 2 is the contents page. Neither is story text.
- **Where:** idx 0 / p 1, idx 2 / p 3
- **Snippet:** `Translated by Constance Garnett\nhttps://TheVirtualLibrary.org\n`
- **How often:** Once each.
- **Fix:** Done: `classify_pages` marks idx 0 `front_matter` and idx 2 `toc` (see 17). Pages are marked, not deleted, so answers like "who translated it?" stay possible.
- **Risk:** Everything before the first chapter that isn't contents counts as front matter, which would mislabel a real preface.
  Stage 9: The PDF comes from TheVirtualLibrary.org. Check their terms for redistributing it, and credit them in the README.

## 9. Bookmark TOC points at blank pages

- **What:** `get_toc()` page numbers start at 1, and each chapter points at the blank page before its text. The first entry, "Top", is not a chapter. Sleeper's bookmarks point straight at their chapters.
- **Where:** First Night → idx 3 (blank), text starts at idx 4. Same for idx 14 → 15, 36 → 37, 44 → 45.
- **Snippet:** `[1, "First Night", 4]`
- **How often:** Every chapter (4), plus "Top".
- **Fix:** Done: `chapter_starts` takes idx = page - 1, then steps forward past blank pages. "Top" isn't a heading, so it's no chapter (see 16).
- **Risk:** Using the 1-based number as `page_index` is off by one. A figure page isn't blank, so a bookmark that lands on one before its heading is dropped and shows as `unmatched`.

## 10. Page labels and printed page numbers

- **What:** Neither book has PDF page labels. White Nights has no printed page numbers. Sleeper prints one at the foot of almost every page, centered, in the body font, and it equals `page_index`. It's extracted first, so it starts the page's text.
- **Where:** Every page. Sleeper: idx 1–270, all at y 747.0
- **Snippet:** `"page_label": ""`, Sleeper `6\nCHAPTER I. INSOMNIA\n`
- **How often:** 0 of 328 pages labeled. Sleeper prints a number on 270 of 271 pages.
- **Fix:** Done: `remove_furniture` looks at each page's top and bottom rows. `k` is the most common value of number − `page_index`, so printed number = `page_index` + `k`. Lines that fit move to `removed`, and their number goes to `printed_page` (an int, or None). `page_label` stays as in raw. Repeated header lines move to `removed` too. Stage 5 cites idx + 1 when `printed_page` is None.
- **Risk:**
  - **Citations:** White Nights citations won't match a printed edition.
  - **Limits:** A `k` or a header must cover at least 25% of the pages and at least 3 pages, so a repeated line of dialogue stays.
  - **One `k` per book:** Numbers after unnumbered plates stay in the text.
  - **Chapter-title headers:** They repeat too rarely and stay in the text. Neither book has running headers, so only the unit tests cover header removal.

## 11. Hyphens at line ends are real compounds

- **What:** Some lines end with a hyphen, and all are words that keep their hyphen. None is a word broken by hyphenation.
- **Where:** idx 15 / p 16, idx 20 / p 21, idx 40 / p 41, idx 51 / p 52. Sleeper: idx 33 / p 34, idx 39 / p 40
- **Snippet:** `to-\nmorrow.`, `open-\neyed`, `far-\naway`, Sleeper `flaxen-\nbearded`
- **How often:** 5. Sleeper: 36 on body pages, 2 of them the last line of a page.
- **Fix:** Done: `join_lines` joins `-\n` without a space and keeps the hyphen.
- **Risk:** In a book with real hyphenation this gives "litera-ture". Looking for the joined word elsewhere in the book doesn't settle it, because Sleeper writes some compounds both ways (`wind-vane`, `windvane`).
  Stage 7: A query for "tomorrow" won't match "to-morrow" in BM25. Fold hyphens in `normalize_for_search()`. Same for "to-day" and "any one".

## 12. Ellipses

- **What:** White Nights writes ellipses as `. . .`, sometimes with a space before the closing quote, and a few break across a line. Sleeper writes `...`.
- **Where:** idx 11 / p 12, idx 7 / p 8
- **Snippet:** `particularly happy here. . . . ”\n`, `for the fleeting distraction.\n. . . And you grieve`
- **How often:** Often (177 times on 38 pages; 40 before `”`; 5 across a line). Sleeper: 43 times.
- **Fix:** Stage 7: Keep ellipses unchanged in the clean text, so it matches the PDF and the raw text. In `normalize_for_search()`, replace both forms with `…`. For the spaced form use `\.(?: \.){2,3}`, because a plain `. . .` replacement breaks the four-dot case (`here. . . . ”` → `here… .”`).
- **Risk:** If this isn't done, a sentence splitter cuts at every dot. If it is done, a quote copied from the search text no longer matches the raw text exactly.

## 13. Typographic characters

- **What:** Both books use curly quotes and em dashes, and `’` is both the apostrophe and the closing single quote. There are no straight quotes in either book.
- **Where:** idx 30 / p 31, idx 6 / p 7, idx 54 / p 55, idx 41 / p 42
- **Snippet:** `“‘Aren’t you dull,’ he said, ‘`, `but no one —\nabsolutely no one —`, `dearie ——” Matrona began.`, `answered Nastenka naïvely.`
- **How often:** Every page. White Nights: ’ 337, ‘ 59, — 122, with 11 at a line end and 5 at a line start; é and ï once each. Sleeper: ’ 538, ‘ 12, — 803, no accented letters.
- **Fix:** Stage 7: Keep them in the clean text. All character folding (quotes, ellipses, hyphens) lives in one `normalize_for_search()` function, used for the BM25 index and queries. Stored text is never changed.
- **Risk:** Changing them in the stored text breaks exact quotes. Stripping accents (naïvely → naively) would destroy Polish letters later.

## 14. Layout data (`get_text("dict")`)

- **What:** Line positions and fonts mark paragraphs, drop caps and chapter headings. Block numbers don't: in White Nights almost every line is its own block, with only 3 blocks in the book holding more than one line.
  - **Paragraphs:** A paragraph's first line starts at the indent and the other lines at the margin (White Nights: 363 vs 1144 lines).
  - **Chapter headings:** Bold and centered, in both books (see 5 and 15).
  - **Letters:** `“NASTENKA.”` and the letter on idx 34 use a 10.8 font. Those lines start at x 61.9 with no indent and have their own gaps (+15.8, and +21.6 between letter paragraphs). The final letter on idx 53–54 is in the body font, and only its closing is 10.8.
- **Where:** idx 4 / p 5, idx 16 / p 17, idx 26 / p 27, idx 54 / p 55. Sleeper: idx 6 / p 7
- **Snippet:** Fields of the raw `lines`: x0, y0, font, size, text (cut at 55 characters).
  ```
   64.8   97.9  Georgia 14.4       “Who are you then? Explain yourself! Stay, I guess: mos
   36.0  119.5  Georgia 14.4       have a grandmother. She is blind and will never let me
   36.0   89.6  Georgia 72.0       I
   65.5   91.4  Georgia 14.4       t was a wonderful night, such a night as is only possib
  241.6   46.0  Georgia-Bold 20.2  FIRST NIGHT
   64.8  702.8  Georgia 14.4       NASTENKA’S HISTORY
   61.9  666.6  Georgia 10.8       “NASTENKA.”
  161.0  117.5  Tahoma-Bold 25.0   CHAPTER I. INSOMNIA
   92.0  168.7  Tahoma 15.0        One afternoon, at low water, Mr. Isbister, a young arti
  ```
- **How often:** Every page.
- **Fix:** Done: `book_stats` works out the values per book from all body-font lines: body size = most common size, margin = most common x, indent = most common x clearly right of the margin (on at least 5% of lines), line gap = most common y gap, right edge = most common `x1`. Lines in other sizes, like the letters, don't disturb it. `tag_line` then calls a line a heading if it's bold and either at least 1.1× the body size or centered on the column from the margin to the right edge.
- **Risk:**
  - **Other PDFs:** Other books may use spacing instead of an indent, and margins and font sizes differ, so nothing is hardcoded.
  - **Per page:** Stats must stay per book. On a dialogue-heavy page most lines can be paragraph starts, so that page's most common x could be the indent.
  - **Mirrored margins:** Some books mirror margins on left and right pages. Neither test book does. If a book does, compute the stats separately for even and odd pages.

## 15. Wrapped headings

- **What:** Sleeper's long chapter headings take two lines, so a bookmark title equals neither line alone.
- **Where:** Sleeper idx 27 / p 28, idx 46 / p 47, idx 56 / p 57, and 9 more
- **Snippet:** `CHAPTER IV. THE SOUND OF A\nTUMULT\n`
- **How often:** 12 of 24 chapters.
- **Fix:** Done: `join_wrapped_headings` merges heading lines with less than a line's height between them, in `clean_page` and when bookmarks are matched.
- **Risk:** The bold sentence under a chapter heading (see 16) is only 21.2 away, against a limit of 19.4. If it merged, the chapter's bookmark would stop matching and show as `unmatched`.

## 16. Bookmarks that are not chapters

- **What:** 4 of Sleeper's 28 bookmarks aren't chapters: the book title, two sentences of the story and the licence. The sentences are level-2 bookmarks, bold and centered under a chapter heading.
- **Where:** Sleeper idx 3 / p 4 (title), idx 22 / p 23 and idx 98 / p 99 (sentences), idx 261 / p 262 (licence)
- **Snippet:** `[2, "He was startled by a cough close at hand.", 99]`, `But Warming was wrong in that. An\nawakening came.\n`
- **How often:** 4 of 28. In White Nights only "Top".
- **Fix:** Done: `chapter_starts` keeps level-1 bookmarks that equal a heading, ignoring case and whitespace, after the contents and inside the Gutenberg markers. The report lists the rest as `unmatched`. Two chapters on one page both count.
- **Risk:** The two sentences are real text, but they're bold and big, so they end up as `heading` blocks. Their text is kept. `tag_line` needs bold, so a book with plain headings loses those chapters, and they show as `unmatched`.

## 17. Contents pages

- **What:** Sleeper's `CONTENTS` title is bold but left of center, so it's no heading. Its entries have non-breaking spaces, so they don't equal the bookmark titles, and the book-title bookmark comes before the list.
- **Where:** Sleeper idx 4 / p 5, idx 5 / p 6
- **Snippet:** `CHAPTER I.   INSOMNIA`, `CHAPTER XI.     THE OLD MAN WHO KNEW\nEVERYTHING`
- **How often:** 2 pages, holding all 50 non-breaking spaces in the book.
- **Fix:** Done: `is_contents` goes by structure, not by the word "contents": at least 2 bookmark titles fill whole lines, and they make up at least a third of the page's lines. Whitespace is normalized, and an entry may wrap or end in a page number. Chapters only count after the last contents page.
- **Risk:** A contents page that words its entries differently from the bookmarks isn't found, and neither is one in a book without bookmarks. Chapters for those books are for Stage 8.

## 18. Project Gutenberg wrapper

- **What:** Sleeper's text sits between two Gutenberg markers, with a header page before it and 11 pages of licence after it.
- **Where:** Sleeper START on idx 2 / p 3, END on idx 260 / p 261
- **Snippet:** `*** START OF THE PROJECT GUTENBERG EBOOK WHEN THE\nSLEEPER WAKES ***`, `*** END OF THE PROJECT GUTENBERG EBOOK WHEN THE\nSLEEPER WAKES ***`
- **How often:** Once each.
- **Fix:** Done: `gutenberg_range` finds the markers. Pages before the first chapter are `front_matter`, and pages after the end are `back_matter`. If the END marker is a page's first line, that page is back matter too.
- **Risk:** If the END marker sits below story text, the page stays body, so the lines under the marker stay with it. Older Gutenberg files may word the markers differently.

## Decisions

- **Layout:** Layout is saved in raw JSON (`schema_version` 2: `width`, `height` and `lines` per page). 1b never opens the PDF.
- **One font per line:** `size` is the largest span size, and `font` and `bold` come from the span with the most characters. Italic words inside a line are lost (about 14 lines in White Nights). Store spans if a book needs them.
- **Rounding:** Coordinates are rounded to 1 decimal.
- **Extraction check:** `extract_pages.py` warns if a page's `text` and `lines` don't hold the same non-whitespace characters. Every page of both books matches.
- **Cleaning check:** `clean_pages.py` warns if a page's blocks plus `removed` don't hold the same non-whitespace characters as the raw page. Every page of both books matches.
- **Letters:** They get no rule of their own. Letter lines go through the same paragraph rule as everything else (see 2). The letter font only matters for keeping `“NASTENKA.”` from becoming a heading, and the body-font check in the inline-heading rule does that.
- **1b scope:**
  - **Rules:** Headings, paragraphs (line gap, tag or font size) and the drop-cap join.
  - **Done when:** White Nights and When the Sleeper Wakes both give sensible paragraphs and headings, and the character check passes.
  - **After that:** Move on to Stage 2. Come back only if the Stage 6 eval shows chunk quality is the problem.
- **Scans:** The 1899 scan (`when_the_sleeper_wakes_scan.pdf`) is deferred; scans are out of scope for 1b.

## Not found in these books

- **Odd characters:** No ligatures, soft hyphens or control characters.
- **Running headers:** None in either book.
- **Hyphenation:** No words broken by hyphenation (see 11).
- **Scanned pages:** None. Sleeper's only images are on idx 0–1.
