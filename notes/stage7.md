# Stage 7 notes: hybrid retrieval

Stage 7 tried to fix the 10 retrieval failures from the baseline scoreboard by adding keyword search (BM25) to vector search. None of the variants cleared the bar set before measuring, so vector search stays the default. Numbers are evidence hits in the top k, out of the 28 questions with evidence, from `python -m evaluation.search`.

## First attempt (#20)

| | @1 | @3 | @5 | @8 | @10 |
|---|---|---|---|---|---|
| vector | 10 | 16 | 18 | **18** | 19 |
| keyword | 7 | 10 | 12 | 14 | 15 |
| hybrid | 9 | 11 | 13 | 15 | 16 |

Hybrid, with plain reciprocal rank fusion of the vector and keyword top 50, came out at 15 against vector's 18.

- **No stemming:** "sleeping" and "sleep" counted as different words, so the keyword list was weak.
- **Equal-weight RRF let weak keyword hits displace strong vector hits:** A chunk mid-way in both lists beats vector's top hit, for example ranks 15 and 5 score 1/75 + 1/65 ≈ 0.029 against 1/61 ≈ 0.016. At @10, hybrid lost four questions vector found: the narrator's evenings, #18, "how much of the world", and "days kept prisoner". It gained one, #3.
- **Keyword did find two that vector missed:** #3 (when they first agree to meet again) and #23 (who Warming is).

## Experiments

Stemming is Snowball English, applied after stop words. "weighted" is RRF with keyword ranks counting half (1.0 and 0.5). "union" is the vector top k − 2, then up to 2 keyword chunks not already in it. Cells show stemming off / on.

| | @1 | @3 | @5 | @8 | @10 |
|---|---|---|---|---|---|
| vector | 10 | 16 | 18 | **18** | 19 |
| keyword | 7 / 7 | 10 / 9 | 12 / 11 | 14 / 13 | 15 / 13 |
| hybrid | 9 / 9 | 11 / 12 | 13 / 14 | 15 / 17 | 16 / 18 |
| weighted | 9 / 10 | 12 / 14 | 15 / 16 | 16 / 18 | 16 / 18 |
| union, at k = 8 | | | | **19** / 18 | |

- **Stemming cuts both ways:** It makes keyword alone worse (14 → 13 at @8) but helps the fusion modes. With it, weighted ties vector at @8, and is lower at @3, @5 and @10.
- **Union without stemming is the best variant:** 19 at k = 8. It gains #3 and loses nothing, because vector's 18 hits all sit in its top 5, so places 7 and 8 were free to give away. With stemming, union finds 18.

## Decision

Vector stays the default. The threshold was +2 at evid@8, set before measuring; the best variant reached +1.

## Why it didn't help more

- **Narrative novels with paraphrased questions:** A question rarely uses the book's words. "When do they first agree to meet again?" against "I shall come here to-morrow, just here to this place, just at the same hour" shares almost nothing.
- **Irregular word forms Snowball doesn't join:** Snowball strips suffixes by rule, so "slept" stays "slept" and "owner" stays "owner". #18 ("How long does Graham sleep?") and "How much of the world does Graham own" can't gain.
- **The remaining misses are mostly paraphrase and summary questions:** Both endings, what London is like, why Graham can't sleep (in both languages), and where the narrator first sees Nastenka. No word matching finds an ending or a description spread over many pages. The other three are facts the book words differently from the question: who Warming is, Graham's age, and how long he sleeps.

## Where the code is

- **`experiment/hybrid-variants`** (`570b83e`): stemming (`STEM`, with `snowballstemmer` pinned), the `weighted` and `union` modes, and their tests.
- **`main`:** BM25 (`rag/keyword.py`) and the `keyword` and `hybrid` modes stay, as options behind `--mode`. The default is `vector`.

## Lesson

**Evaluate retrieval at the k the system uses.** `evaluation.search` asks for 10 chunks, so its union list was "vector top 8 + 2 keyword", and its @8 column just repeated vector's 18. At the k = 8 that `answer()` uses, union is "vector top 6 + 2 keyword", and found 19. The ranking modes (vector, keyword, hybrid, weighted) don't change with k, so any @k column of theirs holds. Union's does change.

## Ideas not tried

- **Query rewriting:** The LLM turns a question into a search query, or writes a hypothetical answer to embed in its place.
- **A reranker:** It rescores the top candidates against the question.

Both are only worth revisiting if a future eval shows a retrieval gap they'd target.
