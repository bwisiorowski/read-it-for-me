import json
import sys
from collections import Counter
from pathlib import Path

import llm
from judge import judge

EVAL_DIR = Path(__file__).resolve().parents[1] / "eval"
REVIEW_PATH = EVAL_DIR / "manual_review.md"
RUNS = {"Run 1": "answers_run1.json", "Run 2": "answers_run2.json"}  # the review table's columns
VERDICTS = ("correct", "partly", "wrong", "refused")
AS_JUDGE = {"refused: miss": "refused", "refused: right": "correct"}  # the review splits refusals, the judge doesn't


def cells(line: str) -> list[str]:
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def manual_verdicts(review: str) -> dict[str, dict[int, str]]:
    """{"Run 1": {question number: verdict}, "Run 2": ...} from the review's per-question table, in the judge's words."""
    lines = review.splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith("| # |"))
    header = cells(lines[start])
    verdicts = {run: {} for run in RUNS}
    for line in lines[start + 2:]:
        if not line.startswith("|"):
            break
        row = dict(zip(header, cells(line)))
        for run in RUNS:
            verdicts[run][int(row["#"])] = AS_JUDGE.get(row[run], row[run])
    return verdicts


def agreement(pairs: list[tuple[str, str]]) -> float:
    return sum(manual == judged for manual, judged in pairs) / len(pairs)


def confusion(pairs: list[tuple[str, str]]) -> str:
    """Counts of (manual, judge) pairs: manual verdicts down, the judge's across."""
    counts = Counter(pairs)
    corner = "manual \\ judge"
    lines = [f"  {corner:16}" + "".join(f"{v:>9}" for v in VERDICTS)]
    lines += [f"  {m:16}" + "".join(f"{counts[m, j]:>9}" for j in VERDICTS) for m in VERDICTS]
    return "\n".join(lines)


def main() -> None:
    manual = manual_verdicts(REVIEW_PATH.read_text(encoding="utf-8"))
    results = []  # (run, number, row, manual verdict, judge's result)
    for run, name in RUNS.items():
        rows = json.loads((EVAL_DIR / name).read_text(encoding="utf-8"))
        for n, row in enumerate(rows, 1):
            if "error" in row:  # no answer to judge
                continue
            result = judge(row["question"], row["expected"], row["answer"], row["refused"])
            results.append((run, n, row, manual[run][n], result))
            print(f"{run} {n:2}. manual {manual[run][n]:8} judge {result['verdict']:8} {row['question']}")
    print()
    for run in RUNS:
        pairs = [(m, r["verdict"]) for name, _, _, m, r in results if name == run]
        print(f"  {run}: {agreement(pairs):.0%} agreement ({sum(m == j for m, j in pairs)} of {len(pairs)})")
    pairs = [(m, r["verdict"]) for *_, m, r in results]
    print(f"  both: {agreement(pairs):.0%} agreement ({sum(m == j for m, j in pairs)} of {len(pairs)})\n")
    print(confusion(pairs))
    disagreements = [(run, n, row, m, r) for run, n, row, m, r in results if m != r["verdict"]]
    print(f"\n  disagreements ({len(disagreements)}):")
    for run, n, row, m, r in disagreements:
        print(f"    {run} #{n} {row['question']}\n        manual {m}, judge {r['verdict']}: {r['reason']}")
        print(f"        answer: {' '.join(row['answer'].split())[:150]}")


if __name__ == "__main__":
    try:
        main()
    except llm.LLMError as e:  # Ollama down, or a reply that isn't a verdict
        sys.exit(str(e))
