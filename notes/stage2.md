# Stage 2 notes: Ollama, embeddings, llm.py

`scripts/llm.py` is the only code that talks to Ollama. It uses the OpenAI-compatible endpoints `/v1/embeddings` and `/v1/chat/completions`.

Checked on Ollama 0.40.13 with an AMD Radeon RX 9070 XT (16 GB).

## Status

- **Built:** `embed`, `generate` and clear errors in `llm.py`, the two model variants in `ollama/`, faked unit tests and one real integration test.
- **To do in Stage 2:** Embed a book, compute cosine similarity with numpy and try a few searches.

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

- **The cut:** Past the context, Ollama keeps only about the last half: `prompt_tokens` falls to 2050 at 4096 and 4098 at 8192. It still returns 200, with no error. The system message goes too, so citation instructions would be lost.
- **Answers aren't capped by the context:** 3906 prompt tokens + 736 answer tokens came back with `finish=stop` on a context of 4096.
- **Long prompts and long answers:** A 7826-token prompt with no `max_tokens` gave no answer in 120 s. With `max_tokens=1000` it took 25 s and stopped at `finish=length`. A 5975-token prompt finished normally with 756 answer tokens. That's one run of each.
- **Stage 5:** The planned 2500–3000 token prompt fits. Keep prompts under about 6000 tokens and set `max_tokens`. `generate` doesn't pass it yet.
- **Still silent:** `generate` has no guard, so a prompt over 8192 tokens is cut without an error.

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
- **Empty input:** `embed([])` returns shape `(0, 0)`, because the dimension isn't known without a call. It makes no HTTP call.
- **Row order:** `embed` sorts each reply by `index` and refuses a reply with the wrong number of vectors, so a vector can't land on the wrong text.
- **Zero vectors:** They stay zero instead of turning into NaN.
- **Batch size:** 32, a constant in `llm.py`.
- **Tests:** `tests/test_llm.py` fakes `SESSION.post`, using the real error bodies above. `test_real_ollama` is marked `ollama` and skips when the server can't be reached. It also runs past both plain-model limits, so a wrong model fails it. It can take about 20 s while models load.
