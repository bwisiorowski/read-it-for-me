from collections import Counter

from check_judge import REVIEW_PATH, VERDICTS, agreement, confusion, manual_verdicts

REVIEW = """# Review

| # | Question | Run 1 | Run 1 supported | Run 2 | Run 2 supported | Notes (run 1) |
|---|---|---|---|---|---|---|
| 1 | How old is Nastenka? | correct | yes | partly | no | Cites [1]. |
| 2 | What is her surname? | refused: right | – | wrong | no | |
| 3 | Where does he first see her? | refused: miss | – | refused: miss | – | Page 7 not retrieved. |

## Counts

| | Run 1 | Run 2 |
|---|---|---|
| correct | 1 | 0 |
"""


def test_manual_verdicts_reads_verdict_and_support_for_both_runs():
    assert manual_verdicts(REVIEW) == {"Run 1": {1: ("correct", True), 2: ("refused", None), 3: ("refused", None)},
                                       "Run 2": {1: ("partly", False), 2: ("wrong", False), 3: ("refused", None)}}


def test_manual_verdicts_of_the_real_review_match_its_counts():
    manual = manual_verdicts(REVIEW_PATH.read_text(encoding="utf-8"))
    run1, run2 = manual["Run 1"].values(), manual["Run 2"].values()
    # the review's counts, plus the two not-in-book questions: #15 refused, #30 answered (wrong)
    assert Counter(v for v, _ in run1) == {"correct": 14, "partly": 4, "wrong": 5, "refused": 7}
    assert Counter(v for v, _ in run2) == {"correct": 11, "partly": 8, "wrong": 7, "refused": 4}
    assert Counter(s for _, s in run1) == {True: 21, False: 2, None: 7}  # unsupported: #3, #30
    assert Counter(s for _, s in run2) == {True: 23, False: 3, None: 4}  # unsupported: #5, #7, #30
    assert all((v == "refused") == (s is None) for v, s in [*run1, *run2])
    assert sorted(manual["Run 1"]) == sorted(manual["Run 2"]) == list(range(1, 31))


def test_agreement_is_the_share_of_equal_pairs():
    assert agreement([("correct", "correct"), ("partly", "correct"), ("wrong", "wrong"), ("refused", "refused")]) == 0.75


def test_confusion_has_manual_down_and_the_other_across():
    table = confusion([("correct", "correct"), ("partly", "correct"), ("partly", "correct"), ("wrong", "partly")],
                      VERDICTS, "manual \\ judge")
    assert [line.split() for line in table.splitlines()[1:]] == [["correct", "1", "0", "0", "0"],
                                                                  ["partly", "2", "0", "0", "0"],
                                                                  ["wrong", "0", "1", "0", "0"],
                                                                  ["refused", "0", "0", "0", "0"]]


def test_confusion_of_support():
    table = confusion([("yes", "yes"), ("yes", "no"), ("no", "no")], ("yes", "no"), "manual \\ score")
    assert [line.split() for line in table.splitlines()[1:]] == [["yes", "1", "1"], ["no", "0", "1"]]
