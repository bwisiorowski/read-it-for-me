# Stage 8 notes: chapter and book summaries

Stage 8 added chapter and book summaries, for questions no single passage answers: how a book ends, or what a place is like across many pages. They answered some of those questions but made detail answers worse, so they stay off by default.

## How summaries are made

| Step | Prompt asks for | max_tokens |
|---|---|---|
| chunk | 2-3 sentences | 240 |
| chapter, from its chunk summaries | at most 6 sentences, in order, and how the chapter ends | 480 |
| part, from about 8 consecutive chapter summaries | at most 2 sentences for each chapter | 160 per chapter |
| book, from the part retellings | at most 2 sentences for each part, then one on how the book ends | 160 per part, plus 80 |

- **Limits:** Each is about twice the longest answer its prompt allows, at 40 tokens for a long sentence. The part and book limits grow with how much they're given.
- **Storage:** The `summaries` table holds the book, level (chunk, chapter or book), chapter title, first and last `page_index`, text, embedding and chat model. Parts are only a step: they aren't stored. Each run replaces a book's summaries in one transaction, after every model call, so a failure keeps the old ones.
- **Embeddings:** Only chapter and book summaries are embedded. A chapter summary is embedded as "Chapter N of M", plus " (the last chapter)" for the last one, then its text. The stored and shown text has no prefix.
- **Commands:**
  - `python -m rag summarize <book>`: all levels.
  - `python -m rag summarize <book> --from chapter`: keeps the stored chunk summaries and redoes the chapters, parts and book.
  - `python -m rag summarize <book> --from book`: keeps chunks and chapters and redoes the parts and book.
  - `python -m rag summary --book <name> [--chapter <title>]`: prints a stored summary with its pages, the book's without `--chapter`.
  - `python -m rag ask "<question>" --book <name> --summaries` and `python -m evaluation.answers --label <name> --summaries` use them for answers.
- **Time:** From the chapter level, White Nights took 27 s (4 chapters and the book). Sleeper's 24 chapter summaries took 111 s, about 4.6 s each. Full runs from the chunk level (66 and 281 chunks) weren't timed in these runs.

## Problems found and fixed

- **v1 book summaries read well but each had a factual error and a wrong or missing ending:** White Nights gave Nastenka's letter to "another person" and left out her return to the lodger. Sleeper began with "a sleep-deprived man contemplating suicide, leading to the discovery of Graham", splitting Graham into two people, and had no ending.
- **Causes:**
  - Details get lost at each level.
  - A person described before being named looks like two people: Graham is the sleepless stranger in chapter I, and Nastenka is named only on the second night.
  - With little specific left, the top level filled space with themes ("The narrative explores themes of social change…").
- **Fixes, in the prompts:**
  - Retell in order.
  - Keep track of who each person is: one name per person, including someone described before the text names them.
  - Always give the ending, and no themes.
  - Write your own sentences, not "The chapter ends with…".
  - An explicit length at every level.
- **Context overflow:** Sleeper's 24 new, longer chapter summaries made a book prompt of 31,035 characters, against a limit of 26,768. Fix: a two-step book level, with parts of about 8 chapters and then the book from their retellings. A part that wouldn't fit becomes smaller parts.
- **A cut-off answer:** The part step was cut at max_tokens=800. Fix: lengths stated in the prompts, and limits at about twice the expected length. A step that still hits its limit now names the step, the book and the chapters. `generate()` raising instead of truncating worked as designed: nothing half-written was stored.

## Measurement

30 questions, the same judge, k = 8, vector search. Verdicts and supported count the 28 answerable questions.

| | baseline | summaries | summaries2 |
|---|---|---|---|
| what the 8 places hold | chunks only | chunks and summaries competing | the same 8 chunks, plus up to 2 summaries |
| good (of 30) | **14** | 12 | 13 |
| correct | 13 | 12 | 14 |
| partly | 4 | 8 | 1 |
| wrong | 4 | 5 | 9 |
| refused | 7 | 3 | 4 |
| supported | 18 | 17 | 16 |
| seconds per question | 2.9 | 3.3 | 3.4 |

summaries2 against baseline:

- **#19, London:** refused → correct.
- **#17, Ostrog:** partly → correct, and good.
- **#20, Sleeper's ending:** refused → wrong. "Graham becomes Master of the World" is a middle-of-the-book event.
- **#5, White Nights' ending:** refused → wrong. "The narrator's continued longing and unrequited love" is a vague, invented ending.
- **#1, pinned to the dress:** correct → wrong.
- **#6, the same question in Polish:** partly → wrong.
- **#23, Warming:** partly → wrong.
- **#4 and #24:** lost support; #24 lost its good mark too.

Both summary runs ran at commit `9e03b1c` with uncommitted changes, and their settings both say `"summaries": true`. Whether summaries competed or were added isn't recorded in the result files.

## Findings

- **Competing summaries push out detail:** Competing for the 8 places, summaries push out the chunks that detail questions need.
- **Even as additions, summaries made detail answers worse:** With exactly the same 8 chunks as baseline, #1 went from correct to wrong. The model trusts the smooth, model-written summary over the book's own text, so summary errors pass into answers.
- **Ending questions still find the wrong chapters:** "How does it end" questions retrieve the wrong chapters, even with chapter positions in the embeddings.
- **The support score can't credit answers based on summaries:** A summary has no verbatim quote, so "good" undercounts them. That's why correct and the changed questions were read too.

## Decision

The rule was set before the summaries2 run: endings better, and no detail losses. It wasn't met: both endings got answers, but wrong ones, and #1, #6 and #23 got worse. So summaries stay off by default for answering. `--summaries` keeps them available, and `python -m rag summary` is a user feature on its own.

## Ideas for v2

- **Route whole-book questions directly:** Send "how does it end" and "what is the book about" questions to the last chapter's and the book's summaries, instead of searching.
- **Check summaries against the text** before using them.

## Third book: The King in Yellow

The new book is a collection of 10 stories. Ingesting and summarizing it showed a cleaning bug, a summary limit that was too low, and a limit of the summary prompts.

### Contents detection (`rag/clean.py`)

- **The bug:** Each story's sections are bookmarked "I", "II", "III", so the bookmark list has many duplicate titles ("I" 8 times, "II" 8 times). Each duplicate counted as its own contents entry, so idx 197 was taken for a contents page. That page is the start of "RUE BARRÉE": its title, an epigraph and the section heading "I".
- **Effect:** The text starts after the last contents page, so pages 4-196 became front matter, no chapters were found, and only 32 chunks were stored.
- **Fix:**
  - Each distinct title counts once.
  - Titles that are only a roman numeral or a number are ignored.
  - A contents-like page after the first chapter doesn't move the start of the text.
- **Result:** contents [3], front matter [0, 1, 2, 4], body 216 pages (5-220), back matter 221-231, 10 chapters (the stories), 286 chunks. White Nights and When the Sleeper Wakes give identical clean JSON before and after the fix.
- **Known limit:** idx 4 is "Cassilda's Song", the book's epigraph poem. It comes before the first story, so it's front matter and isn't searched.
- **Page numbers:** The PDF has no printed page numbers, so citations show the PDF page.

### Book summary length

- **The failure:** "The answer was cut off at max_tokens=400". The book's length and limit were based on the number of parts (2 here), but a collection of 10 stories needs about one sentence per story.
- **Fix:** The book's length and max_tokens now scale with the number of chapters. The prompt asks for about one sentence per chapter, then one on how the book ends. The limit is 80 tokens per chapter plus 80, and at least 480. This replaces the book row in the table above.
- **Time:** Summarizing the book took about 8 minutes for 286 chunks.

### Summary quality, read by hand

- **Good:** Each of the 10 stories is summarized separately and in order, with the right characters.
- **Error 1, "The Mask":** The summary says Geneviève and Boris die. In the book Boris dies, but Geneviève is turned to marble and comes back to life. The summary itself mentions her statue coming to life.
- **Error 2, the ending:** The last sentence, "The book ends with the narrator's descent into madness", is invented. The book ends with "Rue Barrée" (Selby and the rose), which the summary describes just before.
- **Finding:** The rule "always say how the book ends" works for novels. A story collection has no single ending, so the rule pushes the model to invent one.
- **Idea for v2:** Recognize story collections and summarize them as a list of stories.

### A test question

- **"Who is Mr. Wilde?":** The answer is accurate: the repairer of reputations, his artificial ears and maimed hand, the manuscript of the Imperial Dynasty of America, and Vance. It cites pages 15-39 of "The Repairer of Reputations".
- **Citations:** It puts all its citations at the end, which gives 4 "sentence without a citation" warnings. This is the known weakness from Stage 5.
