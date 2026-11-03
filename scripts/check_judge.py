import argparse
import json
import sys
from collections import Counter
from pathlib import Path

import llm
from eval_search import QUESTIONS_PATH
from judge import judge, supported

EVAL_DIR = Path(__file__).resolve().parents[1] / "eval"
REVIEW_PATH = EVAL_DIR / "manual_review.md"
RUNS = {"Run 1": "answers_run1.json", "Run 2": "answers_run2.json"}  # the review table's columns
VERDICTS = ("correct", "partly", "wrong", "refused")
SUPPORT = {"yes": True, "no": False, "–": None}  # – is a refusal: nothing to support


def cells(line: str) -> list[str]:
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def manual_verdicts(review: str) -> dict[str, dict[int, tuple[str, bool | None]]]:
    """{"Run 1": {question number: (verdict, supported)}, "Run 2": ...} from the review's per-question table.

    Both kinds of refusal become "refused", as the judge says for any refusal.
    """
    lines = review.splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith("| # |"))
    header = cells(lines[start])
    manual = {run: {} for run in RUNS}
    for line in lines[start + 2:]:
        if not line.startswith("|"):
            break
        row = dict(zip(header, cells(line)))
        for run in RUNS:
            verdict = "refused" if row[run].startswith("refused") else row[run]
            manual[run][int(row["#"])] = (verdict, SUPPORT[row[f"{run} supported"]])
    return manual


def agreement(pairs: list[tuple[str, str]]) -> float:
    return sum(a == b for a, b in pairs) / len(pairs)


def confusion(pairs: list[tuple[str, str]], labels: tuple[str, ...], corner: str) -> str:
    """Counts of pairs: the manual value down, the other across."""
    counts = Counter(pairs)
    lines = [f"  {corner:16}" + "".join(f"{label:>9}" for label in labels)]
    lines += [f"  {a:16}" + "".join(f"{counts[a, b]:>9}" for b in labels) for a in labels]
    return "\n".join(lines)


def agreement_lines(results: list[dict], key: str) -> str:
    """Agreement per run and for both, of the (manual, other) pairs under key."""
    lines = []
    for run in [*RUNS, "both"]:
        pairs = [r[key] for r in results if run in (r["run"], "both")]
        lines.append(f"  {run}: {agreement(pairs):.0%} agreement ({sum(a == b for a, b in pairs)} of {len(pairs)})")
    return "\n".join(lines)


def yes_no(value: bool) -> str:
    return "yes" if value else "no"


def main(repeat: int) -> None:
    manual = manual_verdicts(REVIEW_PATH.read_text(encoding="utf-8"))
    # the current ground truth: the answers files keep the expected answer as it was when they were run
    expected = {q["question"]: q["answer"] for q in json.loads(QUESTIONS_PATH.read_text(encoding="utf-8"))}
    results = []
    for run, name in RUNS.items():
        rows = json.loads((EVAL_DIR / name).read_text(encoding="utf-8"))
        for n, row in enumerate(rows, 1):
            if "error" in row:  # no answer to judge
                continue
            judged = [judge(row["question"], expected[row["question"]], row["answer"], row["refused"])
                      for _ in range(repeat)]
            verdict, manual_support = manual[run][n]
            result = {"run": run, "n": n, "row": row, "judged": judged, "verdict": (verdict, judged[0]["verdict"])}
            if manual_support is not None:  # a refusal has no support to compare
                result["support"] = (yes_no(manual_support), yes_no(supported(row["checks"])))
            results.append(result)
            print(f"{run} {n:2}. manual {verdict:8} judge {' '.join(j['verdict'] for j in judged):8} {row['question']}")

    print("\n== correctness: the manual verdict against the judge's (its first run)\n")
    print(agreement_lines(results, "verdict") + "\n")
    print(confusion([r["verdict"] for r in results], VERDICTS, "manual \\ judge"))
    disagreements = [r for r in results if r["verdict"][0] != r["verdict"][1]]
    print(f"\n  disagreements ({len(disagreements)}):")
    for r in disagreements:
        print(f"    {r['run']} #{r['n']} {r['row']['question']}")
        print(f"        manual {r['verdict'][0]}, judge {r['verdict'][1]}: {r['judged'][0]['reason']}")
        print(f"        answer: {' '.join(r['row']['answer'].split())[:150]}")

    answered = [r for r in results if "support" in r]
    print("\n== support: manual against the score from grade() (evidence retrieved and cited), answers only\n")
    print(agreement_lines(answered, "support") + "\n")
    print(confusion([r["support"] for r in answered], ("yes", "no"), "manual \\ score"))
    disagreements = [r for r in answered if r["support"][0] != r["support"][1]]
    print(f"\n  disagreements ({len(disagreements)}):")
    for r in disagreements:
        print(f"    {r['run']} #{r['n']} manual {r['support'][0]}, score {r['support'][1]}: {r['row']['question']}")
        print(f"        answer: {' '.join(r['row']['answer'].split())[:150]}")

    if repeat > 1:
        changed = [r for r in results if len({j["verdict"] for j in r["judged"]}) > 1]
        print(f"\n== verdicts that changed between {repeat} judge runs: {len(changed)} of {len(results)}")
        for r in changed:
            print(f"    {r['run']} #{r['n']} {' / '.join(j['verdict'] for j in r['judged'])}: {r['row']['question']}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Compare judge() and the support score with eval/manual_review.md.")
    parser.add_argument("--repeat", type=int, default=1, help="judge each answer N times and count changed verdicts")
    args = parser.parse_args()
    if args.repeat < 1:
        parser.error("--repeat must be at least 1")
    try:
        main(args.repeat)
    except llm.LLMError as e:  # Ollama down, or a reply that isn't a verdict
        sys.exit(str(e))
