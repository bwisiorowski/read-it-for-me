# Restructure notes: rag/ and evaluation/

The flat `scripts/` folder became two packages, in three commits on the `restructure` branch (A: move, B: ingest and CLI, C: scoreboard), now merged into `main`.

## Old → new

| Old (`scripts/`) | New |
|---|---|
| `extract_pages.py` | `rag/pdf.py`, no CLI of its own |
| `clean_pages.py` | `rag/clean.py`: `clean_raw(raw)`, no CLI of its own |
| `chunk_book.py` | `rag/chunk.py`: `DEFAULT_SIZE = 2000`, no CLI of its own |
| `export_units.py` | deleted; `chapter_of` moved to `rag/chunk.py` |
| `build_index.py` | deleted: `ingest` embeds in memory |
| `load_book.py` | `rag/store.py`: `load(conn, units, vectors, model, settings)` |
| `llm.py`, `db.py`, `retrieval.py`, `answer.py` | `rag/` under the same names |
| `ask.py` | `python -m rag ask` (`rag/__main__.py`) |
| (none) | `rag/ingest.py`: `python -m rag ingest` |
| `eval_search.py` | `evaluation/search.py` |
| `judge.py` | `evaluation/judge.py` |
| `run_answers.py` | `evaluation/answers.py`: the scoreboard |
| `check_judge.py`, `explore_embeddings.py` | deleted |

The tests follow: `test_clean`, `test_chunk`, `test_search` and `test_answers` are renamed. `test_ingest` and `test_cli` are new.

## Why

- **Product and evaluation code are split:** `rag/` is what a user runs, to ingest PDFs and ask questions. `evaluation/` measures it against `eval/questions.json`.
- **`rag/` never imports `evaluation/`:** The product has to work without the eval set. Before, `load_book.py` took `load_index` from `eval_search.py`, which is the wrong direction. `evaluation/` may import `rag/` to measure it.
- **Every module sits directly in `rag/` or `evaluation/`:** So paths use `Path(__file__).parents[1]`. Imports keep the `from rag import llm` style, so tests can monkeypatch `llm.generate`.

## Intended behavior changes

- **`python -m rag ingest <pdf> ...` replaces the 5 manual steps:** These were `extract_pages`, `clean_pages`, `chunk_book`, `build_index` and `load_book`. It embeds in memory, so nothing goes to `data/units` or `data/emb` any more. It still writes `data/raw/<book>.json`, and `data/clean/<book>.json`, which `rag/answer.py` reads for page names. The book is named after the PDF file. Chunks are 2000 characters, with no overlap and no prefix. The old files in `data/units` and `data/emb` stay, but nothing reads them.
- **`python -m rag ask "<question>" --book <name>`:** It prints the same output as `ask.py`.
- **`evaluation.search` is database-only:** It takes no arguments, has no numpy indexes, and prints what `eval_search.py --db` printed.
- **`evaluation.answers` is the scoreboard:** `--label <name> [--k N] [--force]` answers, grades and judges every question. It then checks support and marks each answer good or not, where an answerable question is good when it's correct and supported, and an unanswerable one when it's refused. It saves `eval/results/<label>.json` with the settings: k, models, chunk settings and the git commit. `--compare A B` reads two saved runs and lists every question whose verdict, support, good or refusal changed.

## Deleted

- **Scripts:** `explore_embeddings.py`, `export_units.py`, `check_judge.py` and their tests; `build_index.py`; `ask.py` (now the CLI); the `scripts/` folder.
- **The numpy search paths:** `top_rows`, `evaluate`, `load_index`, `chunk_settings`, and `chunk_book.py`'s `--size`, `--overlap` and `--prefix` options.
- **Still at the tag `pre-restructure`** (#18, `b583bb9`): all 16 old scripts and the Stage 3 numpy experiments. The older stage notes name `scripts/...` commands; those run at that tag.

## Verification

- **`evaluation.search`:** Its output was identical to `eval_search.py --db` before the move, after A and after B. After A, the numpy and database rankings also still agreed.
- **`ask`:** "How old is Nastenka?" gives the same answer and sources: "Nastenka is seventeen [1]", pages 27, 28, Second Night.
- **After A:** `pdf`, `clean` and `chunk` wrote the same files as before (raw JSON apart from `extracted_at`). The 30 answers matched run 1 except #3 and #23, the two bug fixes from #15.
- **Tests:** 235 at `pre-restructure`, 223 after A (the deleted scripts' tests went), 236 after B, 262 after C. The suite now includes a real ingest of `white_nights.pdf` into a throwaway schema (66 chunks).

## Baseline scoreboard

`eval/results/baseline.json`: commit `0aef85a`, k = 8, qwen2.5-14b-8k, bge-m3-8k, chunks2000.

| | |
|---|---|
| good | 14 of 30: 13 of 28 answerable, 1 of 2 unanswerable |
| answerable verdicts | 13 correct, 4 partly, 4 wrong, 7 refused |
| supported | 18 of 28 |
| time | 2.9 s per question, 86.8 s in all |
| retrieval failures | 10 of 28: the evidence isn't in the top 8 |

- **The 10 retrieval failures are the Stage 7 target:** 7 of them refused and 3 answered anyway. Every correct answer was also supported, so the good count is capped by retrieval.
- **To compare a new run with this one:** `python -m evaluation.answers --label <new>`, then `--compare baseline <new>`.
