# Manual review of eval/answers_run1.json

Run: `run_answers.py`, chunks2000, k=8, qwen2.5-14b-8k, temperature 0, system prompt with NOT_IN_BOOK, the citation example and the anti-hedge rule.
Each answer was read against the expected answer and the full text of the excerpts it cites.

Verdicts: **correct**, **partly** (right but incomplete, or one unsupported claim), **wrong**, **refused: miss** (refused, and the evidence wasn't in the 8 excerpts), **refused: right** (the book can't answer it).

## Per question

| # | Question | Verdict | Notes |
|---|----------|---------|-------|
| 1 | Why is Nastenka pinned to her grandmother’s dress? | correct | Cites [1] once, at the end of two sentences. |
| 2 | What did the lodger promise before leaving for Moscow? | correct | Copies the promise word for word from [1]; one citation after a five-sentence quote, so five warnings. |
| 3 | When do they first agree to meet again? | wrong | Names an unrelated moment (“And so let us begin my history!”, [6]), then writes “Therefore, the answer is NOT_IN_BOOK.” as part of the answer, so the raw token reaches the user. [4] holds “I shall come here to-morrow”; the ten o’clock arrangement (idx 11-12) wasn’t retrieved. |
| 4 | How does the narrator spend his evenings alone? | partly | Dinner he doesn’t notice and the empty, dark room, all in [1]; misses the dreaming of romances until dawn. |
| 5 | How does the story end for the narrator? | refused: miss | No chunk from the last pages among the 8. |
| 6 | Dlaczego Nastenka jest przypięta do sukni babci? | correct | In Polish, cites [1]. |
| 7 | Where does the narrator first see Nastenka? | refused: miss | Page 7 not retrieved. |
| 8 | What is the narrator holding when he rescues the girl? | correct | |
| 9 | How old is Nastenka? | correct | |
| 10 | Who is Fekla? | correct | “Fekla is our charwoman” keeps Nastenka’s first person. |
| 11 | Whose novels does the lodger send Nastenka? | partly | Walter Scott only; Pushkin is in the same cited excerpt. |
| 12 | Who does the narrator talk to, by his own account? | wrong | “Nastenka [1]…[8]”. The answer, “with no one”, is in [1] and [5]. Graded evidence_cited only because it cites all 8. |
| 13 | What does Nastenka whisper when the narrator asks who the young man is? | correct | Quotes [1]. |
| 14 | How long has the lodger been back when Nastenka tells her story? | correct | |
| 15 | What is Nastenka’s surname? | refused: right | |
| 16 | Why can’t Graham sleep? | refused: miss | All 8 chunks from pages 18-109; the chapter I insomnia talk wasn’t retrieved. |
| 17 | Who is Ostrog? | partly | The Boss, raised the Labour Companies, raised the Sleeper against the Council: all in [3]/[4]. Misses “head of the Wind Vanes Control”, which is in [3]. Ends with a filler sentence; one block of six citations at the end. |
| 18 | How long does Graham sleep? | wrong | “Many years [7][5][6]”: taken from Graham’s own question “Many years?” in [7]; [5] and [6] are about Ostrog. “Two hundred and three” not retrieved. page_cited passes only because [7] covers page 30. |
| 19 | What is London like when he wakes? | refused: miss | Pages 41, 42, 72 not retrieved. |
| 20 | What happens to Graham at the end? | refused: miss | Pages 258-259 not retrieved. |
| 21 | Dlaczego Graham nie może spać? | refused: miss | Refusal in Polish. Same miss as 16. |
| 22 | Who is Isbister? | correct | Cites 7 excerpts; only [1] says it. |
| 23 | Who is Warming? | partly | Cousin ([1]), has charge of Graham’s property ([5]), an old man ([3]): true. “Had some influence in the Council” is in no excerpt. Misses “solicitor” (page 15 not retrieved). The warning is a false one: “E. Warming” was cut at the initial. |
| 24 | Who is Helen Wotton? | correct | “A niece of Ostrog’s” is in [5], buried in a long answer. “The Wind-Vane Keeper’s gathering” and “beauty” come from [4], the one excerpt it doesn’t cite among its seven. |
| 25 | How much of the world does Graham own when he wakes? | correct | |
| 26 | What was Ostrog doing when they came to tell him Graham had arrived? | correct | |
| 27 | What does the old man in the dark say happened to the real Sleeper? | correct | |
| 28 | How many days is Graham kept prisoner after he wakes? | correct | |
| 29 | How old does Graham work out he is? | wrong | “More than two hundred years [3]”: how long he slept, not his age (233). Page 61 not retrieved; it should have refused. |
| 30 | What is Graham’s first name? | wrong | “Graham [1][7]”: the book never gives a first name. The cited excerpts only mention Graham. |

## Counts

| | |
|---|---|
| Answerable questions | 28 |
| correct / partly / wrong / refused: miss | 14 / 4 / 4 / 6 |
| Unanswerable questions | 2: one refused (15), one answered (30) |
| Evidence among the 8 excerpts | 18 of 28 |
| ...of those: correct / partly / wrong | 14 / 3 / 1 |
| Evidence missing | 10 of 28 |
| ...of those: refused / answered | 6 / 4 (one partly right, three wrong) |
| Facts not in any excerpt | one claim (23, “influence in the Council”) |

## What the review shows

1. **Retrieval is the main loss.** When the evidence is in the 8 excerpts, 17 of 18 answers are right or partly right. When it isn’t, the best case is a refusal. Missed: both endings (5, 20), the insomnia scene in two languages (16, 21), London (19), the first meeting (7), and the exact numbers (18, 29).
2. **With the evidence missing, the model refuses 6 times and guesses 4 times.** The guesses are the hedge (18), the wrong quantity (29), a wrong moment followed by the token in the text (3), and the mostly right Warming answer (23).
3. **The first-name question now gets a wrong answer.** “Graham” passes every check: one sentence, cited, no problems.
4. **Long answers put all citations at the end.** 1, 2, 4, 17 and 24 cite once after a paragraph. The per-sentence rule in the prompt holds only for one-sentence answers.
5. **Over-citation hides wrong answers.** 12 cites all 8 excerpts, 22 and 24 cite 7, 17 cites 6. The validator only checks that a number is there, and grade() counts the evidence as cited if any cited excerpt has it, so 12 counts as evidence_cited and 18 as page_cited.
6. **Validator false alarms:** “E. Warming” is cut at the initial (23); a quote of several sentences with one citation gets one warning per sentence (2).
7. **NOT_IN_BOOK inside an answer** (3) is not a refusal, by design, but the user then sees the raw token.

## Candidates for the next stage

- Retrieval: try a larger k, or rewriting the question into a search query, for the 10 misses. Questions about the ending need something other than nearest chunks.
- Citations: count an answer that cites more than half the excerpts as a problem; check that a cited excerpt shares words with the sentence that cites it.
- Prompt: compare against the previous wording, which refused the first-name question.
- Validator: don’t cut sentences after a single capital letter (initials); treat a reply that ends with NOT_IN_BOOK as a refusal, or strip the token.
