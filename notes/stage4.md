# Stage 4 notes: Postgres and pgvector

The chunks live in Postgres with pgvector, in Docker. `scripts/db.py` connects and creates the schema, `scripts/load_book.py` loads an index, and `scripts/retrieval.py` searches it. `eval_search.py --db` scores the database the same way it scores a numpy index.

## Setup

Copy `.env.example` to `.env` and set a password. `.env` is gitignored.

```bash
cp .env.example .env
```

Start the database. Data goes to the named volume `pgdata`, and the port is bound to `127.0.0.1:5432`, so only this machine can reach it.

```bash
docker compose up -d
```

Load the chunks. `load_book.py` needs `data/emb/chunks2000.*` from `chunk_book.py` and `build_index.py` (Stage 3).

```bash
.venv\Scripts\python scripts/load_book.py chunks2000
```

- **The password is fixed at the first start:** The Postgres image only reads `POSTGRES_PASSWORD` when the `pgdata` volume is empty. Changing it in `.env` later does nothing. To change it, either use `ALTER USER`, or start over with `docker compose down -v`, which deletes all the data.
- **Connection settings:** `db.py` reads `.env` itself, with no `python-dotenv`, and `POSTGRES_*` environment variables override it. Host and port default to `127.0.0.1:5432`. Use `127.0.0.1`, not `localhost`, which costs about 2 s per new connection on this machine (see `notes/stage2.md`).
- **Reloading:** `load_book.py` replaces a book's rows in one transaction, so loading again doesn't duplicate anything, and a failed load leaves the old rows in place. It refuses an index built with another embedding model.

## Schema

`db.create_schema()` is idempotent: `CREATE EXTENSION IF NOT EXISTS vector`, then two tables.

| Table | Columns |
|---|---|
| `books` | `id`, `name` (unique, such as `white_nights`), `title`, `embed_model`, `chunk_settings` (jsonb) |
| `chunks` | `id`, `book_id` (rows go when their book is deleted), `chunk_index`, `chapter`, `text`, `embed_text`, `pages` (int[]), `blocks` (jsonb), `embedding` (`vector(1024)`) |

- **`vector(1024)`:** `bge-m3`'s dimension. A vector of any other length is refused, and that refusal is how a failed load is tested.
- **Inner product:** `embed()` L2-normalizes every vector, so the inner product equals the cosine similarity and is cheaper to compute.
- **`<#>`:** pgvector's `<#>` is the negative inner product, so ascending order is best first. `retrieve()` returns `-(embedding <#> query)` as `score`.
- **No ANN index:** Search is exact, a scan of one book's chunks.

## Cross-check

`eval_search.py chunks2000` (numpy) and `eval_search.py --db` (Postgres) agree completely:

- **Hits:** Every one of the 28 questions has the same page rank and evidence rank.
- **Top 10:** The same chunks in the same order for all 28 questions.
- **Scores:** numpy and pgvector differ by at most 1.19e-07.
- **Ties:** `retrieve()` orders equal scores by `chunk_index`, as numpy's stable sort keeps row order. That's why even ties come out the same.

## Query time

One `retrieve()` call, k = 10, with the model loaded and the connection already open. These are medians of 20 runs, in milliseconds.

| Book | Chunks | Embed the question | SQL from Python | Postgres execution | Whole `retrieve()` |
|---|---|---|---|---|---|
| When the Sleeper Wakes | 281 | 16.8 | 1.9 | 1.27 (seq scan) | 20.5 |
| White Nights | 66 | 16.5 | 1.0 | 0.34 (index scan) | 19.6 |

- **Embedding dominates:** It takes about 80% of a call, and the SQL takes a millisecond or two.
- **Connections:** `retrieve()` without a connection opens its own, which doubles the time to 41 ms, since `db.connect()` alone takes 23.5 ms. Stage 5 should open one connection and pass it in.
- **First call:** The first call after Ollama loads `bge-m3` is slower. These numbers are with the model in memory.

## Known limit

- **`--db` embeds one question at a time:** `retrieve()` embeds each question in its own request, while the numpy path embeds all 28 in one batch. That's fine at this size.

## Tests

The 9 db tests run against a throwaway schema in the real database and skip when it’s unreachable. With docker compose up -d: 9 passed. Full suite: start Docker and Ollama first; pytest -rs lists any skips.