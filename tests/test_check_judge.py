from collections import Counter

from check_judge import REVIEW_PATH, agreement, confusion, manual_verdicts

REVIEW = """# Review

| # | Question | Run 1 | Run 2 | Notes (run 1) |
|---|----------|-------|-------|---------------|
| 1 | How old is Nastenka? | correct | partly | Cites [1]. |
| 2 | What is her surname? | refused: right | wrong | |
| 3 | Where does he first see her? | refused: miss | refused: miss | Page 7 not retrieved. |

## Counts

| | Run 1 | Run 2 |
|---|---|---|
| correct | 1 | 0 |
"""


def test_manual_verdicts_reads_both_runs_in_the_judges_words():
    assert manual_verdicts(REVIEW) == {"Run 1": {1: "correct", 2: "correct", 3: "refused"},
                                       "Run 2": {1: "partly", 2: "wrong", 3: "refused"}}


def test_manual_verdicts_of_the_real_review_match_its_counts():
    verdicts = manual_verdicts(REVIEW_PATH.read_text(encoding="utf-8"))
    # the review's counts, plus the two not-in-book questions: #15 refused (correct), #30 answered (wrong)
    assert Counter(verdicts["Run 1"].values()) == {"correct": 15, "partly": 4, "wrong": 5, "refused": 6}
    assert Counter(verdicts["Run 2"].values()) == {"correct": 14, "partly": 4, "wrong": 9, "refused": 3}
    assert sorted(verdicts["Run 1"]) == sorted(verdicts["Run 2"]) == list(range(1, 31))


def test_agreement_is_the_share_of_equal_pairs():
    assert agreement([("correct", "correct"), ("partly", "correct"), ("wrong", "wrong"), ("refused", "refused")]) == 0.75


def test_confusion_has_manual_verdicts_down_and_the_judges_across():
    table = confusion([("correct", "correct"), ("partly", "correct"), ("partly", "correct"), ("wrong", "partly")])
    assert [line.split() for line in table.splitlines()[1:]] == [["correct", "1", "0", "0", "0"],
                                                                  ["partly", "2", "0", "0", "0"],
                                                                  ["wrong", "0", "1", "0", "0"],
                                                                  ["refused", "0", "0", "0", "0"]]
