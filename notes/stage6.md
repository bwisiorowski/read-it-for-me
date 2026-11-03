# Stage 6 notes: judging answers

`scripts/judge.py` grades an answer against the expected one. `scripts/check_judge.py` compares it, and a support score, with the hand verdicts in [eval/manual_review.md](../eval/manual_review.md), which has the detail (see "Judge check (Stage 6)"). Run it with `--repeat N` to count verdicts that change between judge runs.

## The judge

- **Refusals are decided in code:** A refusal gets `refused` with no model call.
- **The model only chooses correct, partly or wrong:** A JSON schema at temperature 0, with a one-sentence reason before the verdict.
- **Rubric:** Extra details are fine unless they contradict. Judge by meaning, not wording. A hedge ("not mentioned", "not specified") instead of an answer is wrong.

## Agreement with the manual review

- **Correctness:** 54 of 60 (90%). It was 48 with the first rubric, then 51 after the structural changes (refusals in code, the new rubric, the #5/#7 relabel), then 54 after the ground-truth fixes for #23 and #26. The #1 and #6 relabels cancel out.
- **Support:** 82%, with 0 false "yes".
- **Stability:** 0 flips in 3 repeats.

## Remaining systematic errors

- **An omission read as a contradiction:** run 1 #4, run 2 #23.
- **Polish answers misread, both ways:** #6 in both runs.
- **Extra details still lower a verdict:** run 2 #24.
- **A lower bound graded partly, not wrong:** run 2 #29 ("more than two hundred years old" for 233).

## How to read the numbers

- **Good for comparing runs:** The errors are stable, so they mostly cancel out between two runs.
- **Not exact in absolute terms:** About 1 in 10 verdicts differs from a hand review.
- **Not an independent check:** The rubric and some ground truth were adjusted after seeing these 60 answers. The next independent check is the hand review of the answers that change in the `k` runs.

## Support score's limit

- **Eval questions only:** `supported()` needs the eval's evidence quotes, so it only works on eval questions. Real questions would need an LLM check that each cited excerpt supports its sentence.

## Status

Next is `run_eval.py` and the `k` runs.
