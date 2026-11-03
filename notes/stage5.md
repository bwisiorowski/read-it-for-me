# Stage 5 notes: grounded answers

`scripts/answer.py` answers a question from a book's 8 best chunks with `qwen2.5-14b-8k`, and `scripts/ask.py` runs it from the command line. `scripts/run_answers.py` answers the 30 eval questions and saves the answers. The first run is `eval/answers_run1.json`, reviewed by hand in `eval/manual_review.md`.

## Design

- **Excerpt numbers:** The prompt lists the retrieved chunks as `[1]`..`[8]`, each with its chapter and pages, and the model cites those numbers, never pages. The code maps each number to its chunk's pages, so an answer can't cite a page that wasn't retrieved. A page is named by its PDF label, else its printed number, else its position in the PDF. For that, `clean_pages.py` now keeps `page_label` from the raw file and writes a `schema_version`.
- **`NOT_IN_BOOK`:** When the excerpts don't hold the answer, the model must reply with exactly `NOT_IN_BOOK`. A fixed marker is easy to detect whatever the question's language, and a refusal sentence written by the model isn't. A reply with the marker anywhere counts as a refusal, so a hedge that ends in the marker becomes one, and the raw marker never reaches the user. The prompt also forbids hedges such as "the exact number is not given".
- **Localized refusal:** The code replaces the marker with "The book does not say." or "Książka o tym nie mówi.", in the question's language. A question with Polish letters (ą, ć, ę, …) gets the Polish sentence. A Polish question typed without them gets the English one.
- **Validation:** Every `[n]` must be within 1..8, every sentence needs a citation, and an answer that isn't a refusal must cite at least one excerpt. A citation after a full stop counts for the sentence before it, and "Mr.", "Mrs.", "Dr.", "St." and initials such as "E." don't end a sentence. Problems are returned with the answer, not raised, and `ask.py` prints them as warnings.
- **Settings:** k = 8, temperature 0, `max_tokens` 600, and one database connection for each `answer()` call or for the whole run.

## Results

First run, 30 questions:

| Answerable (28) | |
|---|---|
| correct | 14 |
| partly right | 4 |
| wrong | 4 (#3, #12, #18, #29) |
| refused, evidence not retrieved | 6 |

Of the 2 unanswerable questions, the surname was refused and the first name was answered wrongly.

## Findings

1. **Retrieval is the main loss.** When the evidence is among the 8 excerpts, 17 of 18 answers are right or partly right. The misses are both endings, the insomnia scene (in English and Polish), London, the first meeting and the exact numbers.
2. **With the evidence missing, the model refuses 6 times and guesses 4 times.** The guesses are a hedge ("Many years", #18), the wrong quantity (how long he slept instead of his age, #29), a wrong moment (#3) and a mostly right answer about Warming (#23).
3. **The first-name question now gets a wrong answer.** "Graham [1][7]" passes every check: one sentence, cited, no problems. The prompt before `NOT_IN_BOOK` and the anti-hedge rule refused it.
4. **Long answers put all citations at the end.** #1, #2, #4, #17 and #24 cite once after a paragraph. The per-sentence rule in the prompt holds only for one-sentence answers.

## Bugs (fixed after run 2)

- **`NOT_IN_BOOK` inside a longer answer showed the raw marker:** #3 ended with "Therefore, the answer is NOT_IN_BOOK." Since that wasn't the whole reply, it wasn't a refusal, and the user saw the marker. Fix: the marker anywhere makes the reply a refusal.
- **The sentence splitter cut at initials:** In #23, "Graham asked if his cousin E. Warming had been wired [1]." was cut after "E.", so "Graham asked if his cousin E." was flagged as a sentence without a citation. Fix: a single capital letter with a full stop doesn't end a sentence.

Both fixes were checked on run 1's saved replies: #3 now refuses, and #23 has no problems. The 30 questions were not run again.

## Structured output: tried and dropped

Run 2 asked for JSON, `{in_book, sentences: [{text, cites, quote}]}`, enforced by Ollama through `response_format` on `/v1`, and checked that each quote appears in one of its cited excerpts. The answers are in `eval/answers_run2.json`, compared with run 1 in `eval/manual_review.md`.

- **Citations at the end:** Gone, since each sentence carries its cites. But 23 of 26 answers were a single sentence.
- **Hedges:** Not turned into refusals. #18 still said "many years", with a verbatim quote. Refusals when retrieval missed fell from 6 to 3.
- **Quote check:** It missed #12 and #23, whose quotes are verbatim but don't support the answer. It flagged 5 answers: two guesses, a right answer whose quote skipped words, and two false alarms caused by quote marks.
- **Quality:** Worse. 13 correct and 8 wrong, against 14 and 4 in run 1.
- **Code:** Kept on the branch `experiment/structured-output` (commit 299cecf, based on #14).
- **Open question:** The prompt's one-sentence JSON example may be what made 23 of 26 answers a single sentence. Untested; check that first if structured output is ever revisited.

So run 1's free-text approach stays, with the two bugs fixed.

Correction (Stage 6, 2026-11-03): After separating correctness from support, run 2 is 11 correct, 8 partly, 6 wrong. #5 and #7 were relabeled from wrong to partly, with support = no; #1 and #6 from correct to partly, after seeing the judge. The conclusion (run 2 is worse) stands.

## k

evid@5 = evid@8 = 18, evid@10 = 19 (only #18, at rank 9–10). The other 9 misses aren't in the top 10, so they need better ranking (Stage 7), not a larger k. k stays 8; k=5 vs 8 vs 10 is tested end to end on the Stage 6 scoreboard.
