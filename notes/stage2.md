# Stage 2 notes: Ollama, embeddings, llm.py

`scripts/llm.py` is the only code that talks to Ollama. It uses the OpenAI-compatible endpoints `/v1/embeddings` and `/v1/chat/completions`.

Checked on Ollama 0.40.13 with an AMD Radeon RX 9070 XT (16 GB).

## Status

- **Built:** `embed`, `generate` and clear errors in `llm.py`, the two model variants in `ollama/`, faked unit tests, one real integration test, `eval/questions.json` and `scripts/explore_embeddings.py`.
- **Next:** Stage 3, chunking. See First search results below.

## Constraints

Stage 3 and Stage 5 depend on these.

- **Embedding input:** At most 8192 tokens, and `embed()` refuses more than 12000 characters. Chunks of a few hundred tokens are far below that.
- **Chat budget:** Prompt + `max_tokens` ≤ 8192. With `max_tokens = 1024`, retrieved context + question + instructions must stay under about 6500 tokens. For example, 8 chunks × 500 tokens + 1000 tokens of instructions fits comfortably.
- **Speed:** A prompt of about 7800 tokens with an answer capped at 1000 tokens took about 25 s, and `generate` now refuses that pair. Reading a fresh 8000-token prompt takes about 5 s, and answers run at about 50 tokens per second, so a 6500-token prompt with a 750-token answer takes about 20 s. Shorter prompts are faster. That's useful for the eval runtime in Stage 6.
- **Polish:** It fills the chat budget much faster. On the chat model it runs at about 2.6–2.75 characters per token, against 4.2–4.45 for English prose, and its words are longer too, so a Polish book gets about 45% fewer words into the same budget. On `bge-m3` it's 3.63, against 3.7–4.0, so a chunk of the same tokens holds about 19% fewer words. Stage 5 top-k needs the bigger change, and Stage 3 chunk sizes a smaller one. This comes from one 163-word passage, so measure a real Polish book first.

## First search results

From `scripts/explore_embeddings.py` and one throwaway comparison, with the 12 questions in `eval/questions.json`. A hit means a page the question expects is in the top k.

| Searched | Units | Top 1 | Top 3 | Top 10 |
|---|---|---|---|---|
| Listed pages, paragraphs (the script) | 251 | 3 | 6 | 9 |
| Listed pages, paragraphs of 200+ characters | 75 | 6 | 7 | 10 |
| Listed pages, each page one unit | 27 | 6 | 9 | 12 |
| Whole books, paragraphs | 2223 | 2 | 2 | 6 |
| Whole books, paragraphs of 200+ characters | 908 | 1 | 3 | 6 |
| Whole books, each page one unit | 297 | 3 | 5 | 6 |

- **Short lines win:** In whole-book search, 26 of the 36 top-3 results are paragraphs under 60 characters, like `“Yes,” said Graham.`, though those are only 25% of paragraphs. A short line holding a name sits close to a short question, while a long paragraph's vector is spread over many things. Stage 3 chunks should merge short lines with their neighbours.
- **Listed pages flatter the result:** Top 3 falls from 6 to 2 of 12 on whole books, so only whole-book numbers count. The 12 questions are a small sample.
- **Scores aren't confidence:** A wrong paragraph scored 0.703 on "Why can't Graham sleep?", and the right one scored 0.537 on the promise question. No cut-off separates them.
- **Scores sit in a narrow band:** Unrelated paragraphs of one book score about 0.35–0.55, and paragraphs on one topic 0.72–0.76.
- **A page hit can be hollow:** "Who is Ostrog?" hits idx 114 with `“I am Ostrog.”`, which doesn't answer it.
- **Graham questions:** Idx 7 and 8 never use his name, and both "Why can't Graham sleep?" questions missed the top 10 in five of the six runs.
- **Polish:** Polish questions on English text work about as well as English ones. `Dlaczego Graham nie może spać?` got the same top 3 as its English twin, and the other Polish question found the right paragraph at rank 2 where the English one came 5th.
- **Vectors:** 1024 dimensions, and the raw norm is 1.000001, so `bge-m3` already normalizes them. `embed` normalizes anyway.
- **Batches:** 100 paragraphs took 2.31 s as one request each and 1.64 s in batches of 32, so batches are 1.4× faster. That's one run. Both books (2223 paragraphs) take about 36 s.

## Setup

```bash
ollama pull bge-m3
```

```bash
ollama pull qwen2.5:14b
```

```bash
ollama create bge-m3-8k -f ollama/bge-m3-8k.Modelfile
```

```bash
ollama create qwen2.5-14b-8k -f ollama/qwen2.5-14b-8k.Modelfile
```

## Settings

| Env var | Default |
|---|---|
| `LLM_BASE_URL` | `http://127.0.0.1:11434/v1` |
| `EMBED_MODEL` | `bge-m3-8k` |
| `CHAT_MODEL` | `qwen2.5-14b-8k` |
| `LLM_TIMEOUT` | `120` (seconds per request) |

## Chat context

The server gives each model a default context of 4096 here (4k, 32k or 256k depending on VRAM, says `ollama serve --help`), whatever the model supports. `ollama ps` shows it.

Code-word test: "The code word is PELICAN." at the very start, filler text, and the question at the end.

| Real prompt size | `qwen2.5:14b` (4096) | `qwen2.5-14b-8k` (8192) |
|---|---|---|
| 3027 tokens | found | found |
| 4028 tokens | found | found |
| 6745 tokens | lost | found |
| Over 8192 tokens | lost | lost |
| 6733 tokens, code word in the system message | lost | found |

- **The cut:** Past the context, Ollama keeps only about the last half of the prompt. It still returns 200, with no error. The system message goes too, so citation instructions would be lost. The highest uncut count seen is 8191.
- **What `usage` reports:** The count after the cut, not the real size. `prompt_tokens` is exactly 4098 for every prompt over the limit, from just past it to 20000 words, in the user or system message, and on repeats. It's 2050 at a context of 4096, so the count is context / 2 + 2.
- **Repeats:** An exact repeat of a prompt reports the same full count, with the reused part in `cached_tokens`.
- **`max_tokens` doesn't move the cut:** An 8070-token prompt with `max_tokens=1024` wasn't cut. But with almost no room left the answer goes wrong: at 8191 tokens the model got the code word wrong, and it ran on to the full 1024 tokens.
- **Answers aren't capped by the context:** 3906 prompt tokens + 736 answer tokens came back with `finish=stop` on a context of 4096.
- **Long prompts and long answers:** A 7826-token prompt with no `max_tokens` gave no answer in 120 s. With `max_tokens=1000` it took 25 s and stopped at `finish=length`. That's one run of each.

Characters per token on the chat model, which aren't the same as on `bge-m3`:

| Text | Characters per token |
|---|---|
| All caps | 4.32 |
| Sleeper | 4.24 |
| White Nights | 4.21 |
| Polish prose | 2.75 |
| Names | 2.61 |
| Polish verse | 2.58 |
| Punctuation only | 2.15 |
| Numbers | 1.05 |

## Embedding limits

| Model | Cut at |
|---|---|
| `bge-m3` | 2048 tokens |
| `num_ctx 8192` | 2048 tokens |
| `num_ctx 8192` and `num_batch 8192` | 8192 tokens |

The 2048 comes from `num_batch`, not the context, so raising the context alone doesn't move it. `usage.prompt_tokens` stops rising at the cut, and the vector stops changing there. The status is still 200.

Characters per token, measured with `bge-m3`:

| Text | Characters per token |
|---|---|
| Sleeper, whole book | 3.89 |
| White Nights, whole book | 3.61 |
| Polish sample | 3.64 |
| Names | 3.02 |
| All caps | 2.92 |
| Numbers | 2.04 |
| Lowest real paragraph of 20+ tokens | 1.72 |
| Punctuation only | 1.63 |

So 4 characters per token isn't a safe guess: 4 × 8192 could still be cut. `MAX_EMBED_CHARS` is 12000, or 8000 tokens × 1.5 characters, which holds for the densest text measured. That's about 3000 tokens of prose, far above a Stage 3 chunk.

## Other server facts

- **Vectors:** `bge-m3` gives 1024 dimensions, already close to unit length. `embed` normalizes them anyway.
- **Empty strings:** Ollama gives them a normal unit vector, not an error. Such a vector would match random questions, so `embed` refuses them.
- **Missing model:** A 404 with JSON: `{"error":{"message":"model 'x' not found","type":"not_found_error",...}}`.
- **Wrong URL:** A 404 with plain text: `404 page not found`. That's why `post` looks for "model" in the reply before suggesting a command.
- **Speed:** With the model loaded, 64 short texts take about 0.7 s.
- **`localhost` on Windows:** Ollama listens only on `127.0.0.1`, and Windows tries IPv6 (`::1`) first. Each new connection to `localhost` costs 2.04 s, against 0.02 s for `127.0.0.1`. That's why the default is `127.0.0.1`, so a fresh process doesn't pay either. `requests.Session` keeps the connection open between requests.

## Decisions

- **Model variants (Option B):** They're two small files in the repo, they leave the other models alone, and they need no Windows setting. `OLLAMA_CONTEXT_LENGTH` (Option A) only sets the context, so it wouldn't move the embedding limit.
- **Memory:** `qwen2.5-14b-8k` takes 10 GB and `bge-m3-8k` 1.0 GB, both loaded at `100% GPU` at context 8192.
- **Errors:** Everything goes through `LLMError`, whose message says what to do. A missing variant gets `ollama create`, and any other model `ollama pull`.
- **Text checks:** `embed` refuses empty and over-long texts before its first call, so a bad text can't waste earlier batches.
- **`generate` checks:** Before the call, it refuses more than (8192 − `max_tokens`) × 4 characters, 28672 by default. After the call, it refuses the cut count (`CHAT_CONTEXT // 2 + 2`, so 4098), any prompt count + `max_tokens` over 8192, and an answer with `finish_reason=length`.
- **The character limit is a fast filter, not the guard:** A limit safe for digits would be about 7500 characters, which is under 2000 tokens of prose and far below the budget. So it's set for prose, and `usage` catches denser text: on the real server, digits and Polish got past it and were refused after the call.
- **False alarm:** A real prompt of exactly 4098 tokens looks like a cut and is refused too. It's rare, and it fails loudly.
- **Changing the chat context:** Change `num_ctx` in the Modelfile and `CHAT_CONTEXT` in `llm.py`. Everything else follows from `CHAT_CONTEXT`, and `test_real_ollama` fails if the two don't match.
- **Empty input:** `embed([])` returns shape `(0, 0)`, because the dimension isn't known without a call. It makes no HTTP call.
- **Row order:** `embed` sorts each reply by `index` and refuses a reply with the wrong number of vectors, so a vector can't land on the wrong text.
- **Zero vectors:** They stay zero instead of turning into NaN.
- **Batch size:** 32, a constant in `llm.py`.
- **Tests:** `tests/test_llm.py` fakes `SESSION.post`, using the real error bodies above. `test_real_ollama` is marked `ollama` and skips when the server can't be reached. It also runs past both plain-model limits, so a wrong model fails it, and it checks a real cut against `usage`. It can take about 20 s while models load.
