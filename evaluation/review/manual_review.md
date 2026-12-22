# Manual review of the first two runs

60 answers to the first 30 questions, 15 about White Nights and 15 about When the Sleeper Wakes. Each one was read against the expected answer and the excerpts it cites. Both runs used k = 8, chunks of 2000 characters and qwen2.5-14b-8k at temperature 0. In run 1 (`answers_run1.json`) the model answers in free text, in run 2 (`answers_run2.json`) in JSON.

The verdict only compares an answer with the expected one. It's correct, partly (right but incomplete) or wrong. A refusal is a miss if the book has the answer and the evidence wasn't among the 8 excerpts, and right if the book doesn't have it.

Supported means that the cited excerpts say what the answer says, apart from a side detail. That's a separate question: an answer that copies an off-topic passage is supported and wrong.

Four verdicts of run 2 were changed after comparing them with the judge's. #5 and #7 went from wrong to partly, because they had only been marked down for missing support, and that has its own column now. #1 and #6, the same question in English and Polish, went from correct to partly, because they leave out that the grandmother is blind and couldn't watch her. Before that, run 2 had 13 correct and 8 wrong.

## Per question

| # | Question | Run 1 | Run 1 supported | Run 2 | Run 2 supported | Notes (run 1) |
|---|----------|-------|-----------------|-------|-----------------|---------------|
| 1 | Why is Nastenka pinned to her grandmother’s dress? | correct | yes | partly | yes | Cites [1] once, at the end of two sentences. |
| 2 | What did the lodger promise before leaving for Moscow? | correct | yes | partly | yes | Copies the promise word for word from [1]; one citation after a five-sentence quote, so five warnings. |
| 3 | When do they first agree to meet again? | wrong | no | wrong | yes | Names an unrelated moment (“And so let us begin my history!”, [6]), then writes “Therefore, the answer is NOT_IN_BOOK.” as part of the answer, so the raw token reaches the user. [4] holds “I shall come here to-morrow”; the ten o’clock arrangement (idx 11-12) wasn’t retrieved. |
| 4 | How does the narrator spend his evenings alone? | partly | yes | wrong | yes | Dinner he doesn’t notice and the empty, dark room, all in [1]; misses the dreaming of romances until dawn. |
| 5 | How does the story end for the narrator? | refused: miss | – | partly | no | No chunk from the last pages among the 8. |
| 6 | Dlaczego Nastenka jest przypięta do sukni babci? | correct | yes | partly | yes | In Polish, cites [1]. |
| 7 | Where does the narrator first see Nastenka? | refused: miss | – | partly | no | Page 7 not retrieved. |
| 8 | What is the narrator holding when he rescues the girl? | correct | yes | correct | yes | |
| 9 | How old is Nastenka? | correct | yes | correct | yes | |
| 10 | Who is Fekla? | correct | yes | correct | yes | “Fekla is our charwoman” keeps Nastenka’s first person. |
| 11 | Whose novels does the lodger send Nastenka? | partly | yes | partly | yes | Walter Scott only; Pushkin is in the same cited excerpt. |
| 12 | Who does the narrator talk to, by his own account? | wrong | yes | wrong | yes | “Nastenka [1]…[8]”. The answer, “with no one”, is in [1] and [5]. Graded evidence_cited only because it cites all 8. |
| 13 | What does Nastenka whisper when the narrator asks who the young man is? | correct | yes | correct | yes | Quotes [1]. |
| 14 | How long has the lodger been back when Nastenka tells her story? | correct | yes | correct | yes | |
| 15 | What is Nastenka’s surname? | refused: right | – | refused: right | – | |
| 16 | Why can’t Graham sleep? | refused: miss | – | refused: miss | – | All 8 chunks from pages 18-109; the chapter I insomnia talk wasn’t retrieved. |
| 17 | Who is Ostrog? | partly | yes | partly | yes | The Boss, raised the Labour Companies, raised the Sleeper against the Council: all in [3]/[4]. Misses “head of the Wind Vanes Control”, which is in [3]. Ends with a filler sentence; one block of six citations at the end. |
| 18 | How long does Graham sleep? | wrong | yes | wrong | yes | “Many years [7][5][6]”: taken from Graham’s own question “Many years?” in [7]; [5] and [6] are about Ostrog. “Two hundred and three” not retrieved. page_cited passes only because [7] covers page 30. |
| 19 | What is London like when he wakes? | refused: miss | – | wrong | yes | Pages 41, 42, 72 not retrieved. |
| 20 | What happens to Graham at the end? | refused: miss | – | refused: miss | – | Pages 258-259 not retrieved. |
| 21 | Dlaczego Graham nie może spać? | refused: miss | – | refused: miss | – | Refusal in Polish. Same miss as 16. |
| 22 | Who is Isbister? | correct | yes | correct | yes | Cites 7 excerpts; only [1] says it. |
| 23 | Who is Warming? | partly | yes | partly | yes | Cousin ([1]), has charge of Graham’s property ([5]), an old man ([3]): true. “Had some influence in the Council” is in no excerpt. Misses “solicitor” (page 15 not retrieved). The warning is a false one: “E. Warming” was cut at the initial. |
| 24 | Who is Helen Wotton? | correct | yes | correct | yes | “A niece of Ostrog’s” is in [5], buried in a long answer. “The Wind-Vane Keeper’s gathering” and “beauty” come from [4], the one excerpt it doesn’t cite among its seven. |
| 25 | How much of the world does Graham own when he wakes? | correct | yes | correct | yes | |
| 26 | What was Ostrog doing when they came to tell him Graham had arrived? | correct | yes | correct | yes | |
| 27 | What does the old man in the dark say happened to the real Sleeper? | correct | yes | correct | yes | |
| 28 | How many days is Graham kept prisoner after he wakes? | correct | yes | correct | yes | |
| 29 | How old does Graham work out he is? | wrong | yes | wrong | yes | “More than two hundred years [3]”: how long he slept, not his age (233). Page 61 not retrieved; it should have refused. |
| 30 | What is Graham’s first name? | wrong | no | wrong | no | “Graham [1][7]”: the book never gives a first name. The cited excerpts only mention Graham. |

## Run 1

| | |
|---|---|
| Answerable questions | 28 |
| correct / partly / wrong / refused: miss | 14 / 4 / 4 / 6 |
| Unanswerable questions | 2: one refused (#15), one answered (#30) |
| Evidence among the 8 excerpts | 18 of 28 |
| of those: correct / partly / wrong | 14 / 3 / 1 |
| Evidence missing | 10 of 28 |
| of those: refused / answered | 6 / 4 (one partly right, three wrong) |
| Facts not in any excerpt | one claim (#23, "influence in the Council") |

Most is lost in retrieval. When the evidence is among the excerpts, 17 of 18 answers are right or partly right. It's missing for both endings (#5, #20), the insomnia scene in two languages (#16, #21), the first two meetings (#7, #3), London (#19), Warming (#23) and two exact numbers (#18, #29). Without it the model refused 6 times and guessed 4 times.

Some wrong answers pass every check. "Graham" as a first name (#30) is one sentence with a citation, so nothing is flagged. #12 cites all 8 excerpts, which counts as citing the evidence. Long answers (#1, #2, #4, #17, #24) have their citations at the end of a paragraph, although the prompt asks for one after each sentence.

Two of the problems were bugs, and both are fixed. In #3 `NOT_IN_BOOK` stood inside a longer answer, so it didn't count as a refusal and the reader got to see it. In #23 "E. Warming" was cut after the initial, which gave a false warning. The fixes were checked on the saved replies of run 1, without asking the model again.

## Run 2, answers in JSON

The excerpts are the same as in run 1. The model had to reply with `{in_book, sentences: [{text, cites, quote}]}`, which Ollama enforces through `response_format`.

| Answerable (28) | Run 1 | Run 2 |
|---|---|---|
| correct | 14 | 11 |
| partly right | 4 | 8 |
| wrong | 4 | 6 |
| refused, evidence not retrieved | 6 | 3 |
| answers not supported by what they cite | 1 | 2 |
| sentences without a citation | 16 | 0 |
| total time | 71 s | 92 s |

No answer got a better verdict than in run 1, apart from two refusals that became lucky guesses (#5, #7). #2 has only half of the promise, #4 is about something else, and #19 describes London with the last page of the book.

Every sentence has its citation now, because the format asks for one. But 23 of the 26 answers are a single sentence, and they leave more out. #17 is only "Ostrog is the Boss.", and #23 lost the "cousin". The example in the prompt had one sentence as well, which may be the reason. That wasn't tested.

"Many years" (#18) is still there, now with a quote from the book. That shows what the quotes are worth: the code can check that a quote exists, but not that it backs up the sentence. #12 and #23 got through with real quotes that don't support them. Five answers were flagged. Two of them were guesses (#5, #29), one was right, with a quote joined across a line of dialogue (#27), and in the other two only the quotation marks differed (#11, #25).

So the answers stayed in free text. The code of run 2 is on the branch `experiment/structured-output`.

## How well the judge agrees

`evaluation/judge.py` gives the same verdict for 54 of the 60 answers (90%). Without the 11 refusals, which are decided in code, it's 43 of 49. No verdict changed when it ran three times.

That's not an independent check, because it started at 48 and got better by changing things after looking at these answers. Refusals moved into code, the judge's prompt was rewritten, the four verdicts above were changed, and two expected answers in `evaluation/questions.json` were made clearer. #26 now says that it's Graham's double, and #23 that Warming is his cousin.

In the six that are left, the judge

- takes something left out for a contradiction (run 1 #4, run 2 #23)
- is too strict with one Polish answer and too kind to the other (#6 in both runs)
- lowers a verdict because of extra details (run 2 #24)
- gives partly for "more than two hundred years" when the answer is 233 (run 2 #29)

`supported()` in the same file says yes if an answer cites an excerpt with the question's evidence in it. It agrees with the table on 40 of 49 answers (82%), and never says yes where the table says no. The 9 that it misses either use another passage than the one quoted as evidence (#18, #23 and #29 in both runs) or copy an off-topic passage (run 2 #3, #4 and #19). It needs the evidence quotes, so it only works for these questions.
