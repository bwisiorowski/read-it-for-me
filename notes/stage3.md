# Stage 3 notes: chunking

`scripts/chunk_book.py` turns the clean books into chunks in the units format of `export_units.py`, so `build_index.py` and `eval_search.py` work on them unchanged.

```bash
.venv\Scripts\python scripts/chunk_book.py
```

With no book files given, it chunks every book in `data/clean/` into one file, `data/units/chunks<size>[-o<overlap>][-prefix].json`. `eval_search.py` needs both books in one index. `--size` defaults to 2000 (see Decision).

## Status

- **Built:** `chunk_book.py` and its tests. `build_index.py` embeds `embed_text` when a chunk has one.
- **Done:** The experiments below, compared with the paragraph and page baselines from `notes/stage2.md`.
- **Next:** Stage 4, Postgres + pgvector, with `chunks2000`.

## A chunk

`{book, id, text, pages, chapter, blocks}`, plus `embed_text` with `--prefix`. `blocks` lists every `[page_index, block index]` the chunk covers.

## Rules

- **Size:** Consecutive blocks of body pages are merged until the next one would take the text, joined with newlines, over `--size` characters.
- **Chapters:** A chunk never crosses a chapter boundary, but it does cross pages and records each one.
- **Headings:** A heading starts a new chunk and goes into its text. Headings in a row stay together, so Sleeper's chapter heading and the bold sentence under it make one start.
- **Long paragraphs:** A paragraph over `--size` is split at sentence ends, and a sentence over `--size` at spaces.
- **Sentence ends:** `.` `?` `!` or `…`, with any closing quotes, followed by a capital letter. So `“Did she stay?” he asked` and spaced `. . .` ellipses stay whole. `str.isupper()` makes this work for Polish capitals too.
- **`--overlap N`:** The next chunk starts with the last N paragraphs of the one before. It never carries over a heading or a chapter boundary, and it's dropped if it would leave no room for the next block.
- **`--prefix`:** `embed_text` is "<book title> — <chapter title>" plus the text, and `text` stays as it is, so evidence matching never sees the prefix. The book title comes from the file name, as in "When The Sleeper Wakes".

## First run

| Size | White Nights | Sleeper | Average characters | Blocks in more than one chunk |
|---|---|---|---|---|
| 200 | 682 | 3073 | 151–157 | 902 |
| 1000 | 135 | 603 | 776–800 | 64 |
| 1500 | 90 | 389 | 1201–1204 | 16 |
| 2000 | 66 | 281 | 1638–1668 | 8 |
| 1500, overlap 1 | 101 | 454 | 1250 | 447 |

- **Text check:** With overlap 0 every chunk set holds the body blocks' text in order, with nothing lost, added or repeated, in both books and at every size. The script prints this check each time it runs.
- **Page spans:** At 1500, 31 of White Nights' 90 chunks and 168 of Sleeper's 389 span two pages.
- **Roadmap estimate:** The roadmap expected 100–120 chunks for White Nights, which lies between sizes 1000 and 1500.

## Experiments

Evidence hits from `eval_search.py`: 28 questions with evidence, 14 per book, each searching only its own book.

| Index | White Nights @1 | @3 | @10 | Sleeper @1 | @3 | @10 | Both @1 | @3 | @10 | Pages per chunk |
|---|---|---|---|---|---|---|---|---|---|---|
| Paragraphs (baseline) | 0 | 0 | 4 | 0 | 1 | 1 | 0 | 1 | 5 | 1.00 |
| Pages (baseline) | 4 | 8 | 11 | 3 | 4 | 6 | 7 | 12 | 17 | 1.00 |
| 1000 | 2 | 6 | 9 | 1 | 7 | 9 | 3 | 13 | 18 | 1.21 |
| **2000** | 8 | 10 | 11 | 2 | 6 | 8 | 10 | 16 | 19 | 1.59 |
| 3200 | 7 | 11 | 13 | 3 | 5 | 8 | 10 | 16 | 21 | 2.14 |
| 2000, overlap 1 | 6 | 10 | 12 | 2 | 2 | 6 | 8 | 12 | 18 | 1.62 |
| 2000, prefix | 7 | 11 | 12 | 2 | 5 | 6 | 9 | 16 | 18 | 1.59 |

## Decision

2000 characters, no overlap, no prefix: `chunk_book.py`'s default and the index `chunks2000`.

- **Even in both books:** Only 2000 and 3200 stay within 2 hits of the best in every @3 and @10 column. 1000 trails by 5 on White Nights @3, overlap 1 by 5 on Sleeper @3, and the prefix by 3 on Sleeper @10.
- **Tie rule:** 3200 leads @10 overall, 21 to 19. That's within 1–2 hits, so the smaller size wins.
- **Budget:** 8 × 2000 characters is about 4,400 tokens, which fits the 6,500-token Stage 5 budget. 8 × 3200 is about 6,900 tokens, which doesn't.
- **Citation precision:** A 2000 chunk covers 1.59 pages on average, and a 3200 chunk 2.14.
- **Margin:** A judgement call within a 1–2 hit margin. Recheck 3200 in Stage 6/7.

## Why overlap and the prefix didn't help

These are likely explanations, not proven ones.

- **Overlap:** Neighbouring chunks share text, so near-duplicates fill several top-k places, leaving fewer distinct candidates.
- **Prefix:** Within one book the book title is the same on every chunk, so it adds no information and only blurs the vectors. The prefixed vectors had a mean cosine of 0.898 with the plain ones. The chapter titles rarely contain the names that questions use: "INSOMNIA" doesn't contain "Graham". So the prefix couldn't fix the name problem.

## Still failing

- **Endings, for Stage 8 summaries:** "How does the story end for the narrator?" and "What happens to Graham at the end?" have no evidence in the top 10 in any index, except 3200 for White Nights (rank 8). With `chunks2000` their evidence chunks rank 47th of 66 and 202nd of 281. The questions match passages that talk about endings, not the last pages.
- **"Why can't Graham sleep?":** Larger chunks didn't help. It misses the top 10 in every index, in English and in Polish. Its first evidence chunk ranks 174th of 281 with `chunks2000` and 93rd of 168 with 3200: in the middle of the book either way, as it was with paragraphs (715th of 1818). The answer pages call him "the stranger", never "Graham".
