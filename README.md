# read-it-for-me

Ask a question about a book PDF and get an answer with the pages it comes from. It also writes chapter and book summaries and refuses to answer questions the book doesn't cover instead of hallucinating (well, mostly). Everything runs locally on Ollama and PostgreSQL with pgvector, so there are no API keys.

## Why I built this

The main idea behind this project was to learn how RAGs work in practice and how to build one. I also wanted to create a tool that would be useful for me, and hopefully to someone else, instead of another forgotten GitHub repo.

## Example

One real answer from the v1 evaluation ([evaluation/results/v1.json](evaluation/results/v1.json)) on When the Sleeper Wakes, shown the way `python -m rag ask` prints it. Any book PDF works the same way.

```
python -m rag ask "What does the old man in the dark say happened to the real Sleeper?" --book when_the_sleeper_wakes
```

```
The old man in the dark said the real Sleeper died years ago [3].

Sources:
  [3] pages 99, 100, CHAPTER XI. THE OLD MAN WHO KNEW EVERYTHING
```

The model cites excerpt numbers, never pages. The code maps each number to its excerpt's pages and chapter, so a citation can't name a page the excerpt doesn't come from.

## How it works

1. Read every text line of the PDF with its position and font, plus the bookmarks (`rag/pdf.py`).
2. Clean the pages and find the chapters and paragraphs (`rag/clean.py`).
3. Cut the text into chunks of up to 2000 characters, never across a chapter (`rag/chunk.py`).
4. Embed each chunk with bge-m3 through Ollama (`rag/llm.py`).
5. Store the chunks and their vectors in PostgreSQL with pgvector (`rag/store.py`, `rag/db.py`).
6. For a question, find the 8 closest chunks by exact vector search (`rag/retrieval.py`).
7. Let qwen2.5:14b answer from those excerpts, citing them as [n], and turn each citation into page numbers (`rag/answer.py`).

Steps 1 to 5 are `python -m rag ingest` (`rag/ingest.py`). Cleaning sorts pages into blank, contents, front matter, body and back matter, takes the chapters from the PDF's bookmarks, and removes running headers and page numbers while keeping the printed number for citations.

Summaries are built bottom-up (`rag/summarize.py`): each chunk, then each chapter, then parts of about 8 chapters, then the whole book.

## Quick start

You need Python 3.12, Docker and Ollama.

1. Clone the repository:

   ```
   git clone https://github.com/bwisiorowski/read-it-for-me
   cd read-it-for-me
   ```

2. Create a virtual environment and install the dependencies.

   Windows (PowerShell):

   ```powershell
   py -3.12 -m venv .venv
   .venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   ```

   macOS and Linux:

   ```bash
   python3.12 -m venv .venv
   source .venv/bin/activate
   pip install -r requirements.txt
   ```

3. Copy `.env.example` to `.env` and set `POSTGRES_PASSWORD`:

   ```powershell
   Copy-Item .env.example .env
   ```

   ```bash
   cp .env.example .env
   ```

4. Start PostgreSQL with pgvector. It listens on 127.0.0.1:5432 only.

   ```
   docker compose up -d
   ```

5. Get the models and create the two variants with an 8192-token context:

   ```
   ollama pull bge-m3
   ollama pull qwen2.5:14b
   ollama create bge-m3-8k -f ollama/bge-m3-8k.Modelfile
   ollama create qwen2.5-14b-8k -f ollama/qwen2.5-14b-8k.Modelfile
   ```

   Ollama is expected at `http://127.0.0.1:11434/v1`. To change that, set the environment variable `LLM_BASE_URL`; it isn't read from `.env`.

6. Create a `data/pdfs/` folder in the project root (a fresh clone doesn't have one) and put a book PDF in it. The file name becomes the book's name, so `data/pdfs/my_book.pdf` is `my_book`. [Limitations](#limitations) says what the PDF needs.

7. Ingest, ask, summarize:

   ```
   python -m rag ingest data/pdfs/my_book.pdf
   python -m rag ask "Who is the main character?" --book my_book
   python -m rag summarize my_book
   python -m rag summary --book my_book
   python -m rag summary --book my_book --chapter "<chapter title>"
   ```

   `ask` also takes `--mode vector|keyword|hybrid` and `--summaries`, from the experiments [below](#what-i-tried-that-didnt-work).

### Running the tests

```
pip install -r requirements-dev.txt
pytest
```

Tests marked `db` and `ollama` are skipped when PostgreSQL or Ollama isn't reachable, and a few that need the White Nights files in `data/` are skipped without them.

## Results

I test the app on 47 questions about three books, 4 of which ask for something the book doesn't say. The v1 run used k = 8, vector search and no summaries:

| | correct | partly | wrong | refused | good |
|---|---|---|---|---|---|
| v1 | 25 | 4 | 5 | 9 | 23 of 47 |

The verdicts count the 43 questions the book answers. A judge (`evaluation/judge.py`, the same local model) compares each answer with the expected one and gives its verdict in a fixed JSON format, while refusals are detected in code. An answer is good when it's correct and cites the excerpt with the evidence, or, for a question the book doesn't answer, when it's refused.

I chose the settings on the first two books and added The King in Yellow afterwards; it did as well or better than the other two. The numbers per book are in [notes/v1.md](notes/v1.md).

No books are included. To reproduce the results, get the three test books and save them under these names:

| Book | Source | File name used by the evaluation |
|---|---|---|
| White Nights, in Constance Garnett's translation | PDF from TheVirtualLibrary.org | `white_nights.pdf` |
| When the Sleeper Wakes | [Project Gutenberg eBook #775](https://www.gutenberg.org/ebooks/775) | `when_the_sleeper_wakes.pdf` |
| The King in Yellow | [Project Gutenberg eBook #8492](https://www.gutenberg.org/ebooks/8492) | `the_king_in_yellow.pdf` |

Then ingest them and run:

```
python -m evaluation.search
python -m evaluation.answers --label my-run
python -m evaluation.answers --compare v1 my-run
```

`evaluation.search` checks retrieval only. `evaluation.answers --label` answers and judges every question and saves the run in `evaluation/results/`, and `--compare` shows what changed between two runs. Only compare runs made on the same model setup: between my baseline and v1, 8 of the 30 older questions changed, most likely after an Ollama update ([notes/v1.md](notes/v1.md)).

## What I tried that didn't work

- I tried overlapping chunks, and putting the book title in front of each chunk before embedding it. Neither found more evidence than plain 2000-character chunks (18 against 19 questions in the top 10), so I dropped both ([notes/stage3.md](notes/stage3.md)).
- I tried making the model answer in JSON, with citations and a supporting quote for each sentence. 23 of 26 answers shrank to one sentence, and my first hand review found 13 correct and 8 wrong against 14 and 4 for free text, so I kept free text ([notes/stage5.md](notes/stage5.md), branch `experiment/structured-output`).
- I added BM25 keyword search and hybrid search. Hybrid found the evidence for 15 of 28 questions in the top 8 against 18 for vector search, and the best variant reached 19, short of the +2 I had set as the bar, so vector search stays the default and keyword and hybrid are only `--mode` options ([notes/stage7.md](notes/stage7.md), branch `experiment/hybrid-variants`).
- I tried adding chapter and book summaries to the excerpts. Good answers went from 14 to 13 of 30, and questions about the ending got answered but wrongly, so summaries are off unless you pass `--summaries` ([notes/stage8.md](notes/stage8.md)).

The details behind every decision are in my development log, [notes/](notes/).

## Limitations

- Questions about how a story ends are often refused, like both such questions on The King in Yellow.
- Polish answers can drift into other languages: "Jak umiera Boris?" was answered in Polish mixed with Russian, and the judge still rated it correct.
- Some answers put all their citations at the end or cite nothing, which gave 9 of the 47 v1 answers validation problems.
- Some questions the book doesn't answer still get an answer, such as "What is Graham’s first name?" answered with "Graham".
- Only text PDFs work, because there's no OCR.
- Citations read their page names from `data/clean/`, so `data/` has to stay with the database.
- The tables are only created when they don't exist, so a schema change needs `docker compose down -v`, which deletes the database, and a new ingest.
- I have only tested it on English books.
- The PDF needs bookmarks whose titles match the chapter headings, which an EPUB converted to PDF with calibre has. Without those bookmarks, answers still work but have no chapter names, and summarizing a longer book will most likely fail because the whole book becomes one chapter that doesn't fit one prompt.

## Roadmap (v2)

- A FastAPI backend and a web frontend.
- Polish books and questions.

## License

AGPL-3.0, see [LICENSE](LICENSE). The project uses PyMuPDF, which is licensed under AGPL-3.0.

The models are downloaded separately and come under their own licenses: Qwen2.5-14B under Apache 2.0, and bge-m3 under MIT. No books are included.
