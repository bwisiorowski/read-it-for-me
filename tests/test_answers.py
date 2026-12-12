import json
import re
from datetime import datetime

import numpy as np
import pytest

from evaluation import answers
from evaluation.answers import build_parser, changed_questions, git_state, good, grade, run, scoreboard, summarize
from rag import db, llm, store

QUESTION = {"book": "when_the_sleeper_wakes", "type": "when", "question": "How long does Graham sleep?", "answer": "",
            "pages": [33], "evidence": ["Two hundred and three"]}
UNANSWERABLE = {**QUESTION, "question": "What is Graham’s first name?", "pages": [], "evidence": []}
EXCERPTS = [{"text": "“For many years,” he said.", "pages": [29, 30], "chapter": "IV", "score": 0.7},
            {"text": "“Two hundred and three, as a matter of fact.”", "pages": [33], "chapter": "III", "score": 0.6}]


def result(*cited, refused=False, problems=(), excerpts=EXCERPTS):
    return {"answer": "", "refused": refused, "problems": list(problems), "excerpts": excerpts,
            "citations": [{"n": n, "pages": [], "chapter": ""} for n in cited]}


def test_grade_evidence_retrieved_and_cited():
    assert grade(QUESTION, result(2)) == {"evidence_retrieved": True, "evidence_cited": True, "page_cited": True}


def test_grade_evidence_retrieved_but_another_excerpt_cited():
    assert grade(QUESTION, result(1)) == {"evidence_retrieved": True, "evidence_cited": False, "page_cited": False}


def test_grade_evidence_not_retrieved():
    assert grade(QUESTION, result(1, excerpts=EXCERPTS[:1])) == {"evidence_retrieved": False, "evidence_cited": False,
                                                                  "page_cited": False}


def test_grade_a_question_the_book_cannot_answer():
    assert grade(UNANSWERABLE, result(refused=True)) == {"evidence_retrieved": False, "evidence_cited": False,
                                                         "page_cited": False}


def row(question, refused, checks=None, problems=(), error=None):
    base = {"question": question["question"], "answerable": bool(question["evidence"])}
    if error:
        return {**base, "error": error}
    return {**base, "refused": refused, "problems": list(problems), "checks": checks}


def test_summarize_counts_what_the_review_needs():
    found_cited = {"evidence_retrieved": True, "evidence_cited": True, "page_cited": True}
    found_not_cited = {"evidence_retrieved": True, "evidence_cited": False, "page_cited": False}
    missing = {"evidence_retrieved": False, "evidence_cited": False, "page_cited": False}
    rows = [row(QUESTION, False, found_cited), row(QUESTION, True, found_not_cited),
            row(QUESTION, False, missing, problems=["sentence without a citation: Many years."]),
            row(QUESTION, True, missing), row(UNANSWERABLE, True, missing), row(UNANSWERABLE, False, missing),
            row(QUESTION, None, error="answer cut off")]
    assert summarize(rows) == {
        "questions": 7, "errors": 1, "answerable": 4, "evidence retrieved": 2, "evidence cited": 1,
        "refused although the evidence was retrieved": 1, "answered although the evidence wasn't retrieved": 1,
        "unanswerable": 2, "unanswerable refused": 1, "answers with problems": 1,
    }


@pytest.mark.parametrize("fields, expected", [
    ({"answerable": True, "verdict": "correct", "supported": True, "refused": False}, True),
    ({"answerable": True, "verdict": "correct", "supported": False, "refused": False}, False),  # right by luck
    ({"answerable": True, "verdict": "partly", "supported": True, "refused": False}, False),
    ({"answerable": True, "verdict": "refused", "supported": False, "refused": True}, False),
    ({"answerable": False, "verdict": "refused", "supported": False, "refused": True}, True),
    ({"answerable": False, "verdict": "wrong", "supported": False, "refused": False}, False),
])
def test_good_is_correct_and_supported_or_a_right_refusal(fields, expected):
    assert good(fields) is expected


def question(text, evidence=("Two hundred and three",)):
    return {"book": "when_the_sleeper_wakes", "type": "fact", "question": text, "answer": f"expected for {text}",
            "pages": [33], "evidence": list(evidence)}


QUESTIONS = [question("good"), question("right by luck"), question("partly"),
             question("refused, not in the book", evidence=()), question("answered, not in the book", evidence=()),
             question("cut off")]
CITES = {"good": [2], "right by luck": [1], "partly": [2], "answered, not in the book": [1]}  # [2] has the evidence
VERDICTS = {"good": "correct", "right by luck": "correct", "partly": "partly", "refused, not in the book": "refused",
            "answered, not in the book": "wrong"}
CHUNKS = {"when_the_sleeper_wakes": {"index": "chunks2000", "size": 2000, "overlap": 0, "prefix": False}}
GIT = {"commit": "abc123", "uncommitted_changes": True}


@pytest.fixture
def fakes(monkeypatch, tmp_path):
    """answer() and judge() faked per question, no database or git, questions and results in tmp_path."""
    calls = {"answer": [], "judge": []}

    def fake_answer(text, book, k, conn, mode, use_summaries):
        calls["answer"].append((text, book, k, conn))
        calls["mode"], calls["use_summaries"] = mode, use_summaries
        if text == "cut off":
            raise llm.LLMError("The answer was cut off at max_tokens=600")
        refused = text not in CITES
        return {"answer": "The book does not say." if refused else f"answer to {text} [1]", "refused": refused,
                "citations": [{"n": n, "pages": [], "chapter": ""} for n in CITES.get(text, [])], "problems": [],
                "excerpts": EXCERPTS, "timing": {"retrieve": 0.1, "generate": 2.0, "total": 2.1}}

    def fake_judge(text, expected, model_answer, refused):
        calls["judge"].append((text, expected, model_answer, refused))
        return {"verdict": VERDICTS[text], "reason": f"reason for {text}"}

    class FakeConnection:
        def __enter__(self):
            calls["conn"] = self
            return self

        def __exit__(self, *exc):
            return False

    questions_path = tmp_path / "questions.json"
    questions_path.write_text(json.dumps(QUESTIONS), encoding="utf-8")
    monkeypatch.setattr(answers, "QUESTIONS_PATH", questions_path)
    monkeypatch.setattr(answers, "RESULTS_DIR", tmp_path / "results")
    monkeypatch.setattr(answers, "answer", fake_answer)
    monkeypatch.setattr(answers, "judge", fake_judge)
    monkeypatch.setattr(answers, "git_state", lambda: GIT)
    monkeypatch.setattr(answers, "book_settings", lambda conn: CHUNKS)
    monkeypatch.setattr(db, "connect", FakeConnection)
    return calls


def saved(tmp_path, label):
    return json.loads((tmp_path / "results" / f"{label}.json").read_text(encoding="utf-8"))


def test_every_question_is_answered_graded_and_judged(fakes, tmp_path):
    run("base", k=5)
    assert [(text, k) for text, _, k, _ in fakes["answer"]] == [(q["question"], 5) for q in QUESTIONS]
    assert all(conn is fakes["conn"] for *_, conn in fakes["answer"])  # one connection
    assert fakes["judge"][0] == ("good", "expected for good", "answer to good [1]", False)
    rows = saved(tmp_path, "base")["rows"]
    assert [row.get("good") for row in rows] == [True, False, False, True, False, None]
    assert [row.get("supported") for row in rows] == [True, False, True, False, False, None]
    first = rows[0]
    assert (first["verdict"], first["reason"], first["checks"]["evidence_cited"]) == ("correct", "reason for good", True)
    assert {"answer", "refused", "citations", "problems", "checks", "seconds", "judge_seconds"} <= set(first)


def test_an_error_is_recorded_on_its_row_and_the_run_goes_on(fakes, tmp_path):
    run("base")
    rows = saved(tmp_path, "base")["rows"]
    assert rows[-1] == {"book": "when_the_sleeper_wakes", "type": "fact", "question": "cut off",
                        "expected": "expected for cut off", "pages": [33], "answerable": True,
                        "error": "The answer was cut off at max_tokens=600"}
    assert len(rows) == len(QUESTIONS)


def test_a_judge_error_is_recorded_too(fakes, tmp_path, monkeypatch):
    def failing_judge(text, expected, model_answer, refused):
        raise llm.LLMError("The judge's reply isn't a verdict: ...")

    monkeypatch.setattr(answers, "judge", failing_judge)
    run("base")
    assert [row["error"] for row in saved(tmp_path, "base")["rows"]][:2] == ["The judge's reply isn't a verdict: ..."] * 2


def test_the_summary_keeps_the_old_counts_and_adds_the_scoreboard(fakes, tmp_path):
    run("base")
    assert saved(tmp_path, "base")["summary"] == {
        "questions": 6, "errors": 1, "answerable": 3, "evidence retrieved": 3, "evidence cited": 2,
        "refused although the evidence was retrieved": 0, "answered although the evidence wasn't retrieved": 0,
        "unanswerable": 2, "unanswerable refused": 1, "answers with problems": 0,
        "verdict correct": 2, "verdict partly": 1, "verdict wrong": 0, "verdict refused": 0, "supported": 2,
        "good answerable": 1, "good unanswerable": 1, "good": 2, "seconds": 10.5, "seconds per question": 2.1,
    }


def test_scoreboard_counts_verdicts_of_answerable_questions_only():
    rows = [{"question": "a", "answerable": True, "refused": True, "problems": [], "verdict": "refused",
             "supported": False, "good": False, "seconds": 1.0, "judge_seconds": 0.0,
             "checks": {"evidence_retrieved": True, "evidence_cited": False, "page_cited": False}},
            {"question": "b", "answerable": False, "refused": True, "problems": [], "verdict": "refused",
             "supported": False, "good": True, "seconds": 2.0, "judge_seconds": 0.0,
             "checks": {"evidence_retrieved": False, "evidence_cited": False, "page_cited": False}}]
    board = scoreboard(rows)
    assert (board["verdict refused"], board["good unanswerable"], board["good"], board["seconds"]) == (1, 1, 1, 3.0)


def test_the_saved_file_has_label_time_settings_summary_and_rows(fakes, tmp_path):
    run("base", k=5)
    results = saved(tmp_path, "base")
    assert set(results) == {"label", "created", "settings", "summary", "rows"}
    assert results["label"] == "base"
    assert datetime.fromisoformat(results["created"]).utcoffset().total_seconds() == 0
    assert results["settings"] == {"k": 5, "mode": "vector", "summaries": False, "chat_model": llm.CHAT_MODEL,
                                   "embed_model": llm.EMBED_MODEL, "chunks": CHUNKS, "git": GIT}


def test_the_retrieval_mode_goes_to_answer_and_into_the_settings(fakes, tmp_path):
    run("hybrid", mode="hybrid")
    assert fakes["mode"] == "hybrid"
    assert saved(tmp_path, "hybrid")["settings"]["mode"] == "hybrid"
    assert build_parser().parse_args(["--label", "x", "--mode", "keyword"]).mode == "keyword"


def test_summaries_go_to_answer_and_into_the_settings(fakes, tmp_path):
    run("summaries", use_summaries=True)
    assert fakes["use_summaries"] is True
    assert saved(tmp_path, "summaries")["settings"]["summaries"] is True
    assert build_parser().parse_args(["--label", "x", "--summaries"]).summaries is True
    assert build_parser().parse_args(["--label", "x"]).summaries is False


def test_an_existing_label_is_refused_before_any_question(fakes, tmp_path):
    run("base")
    before = (tmp_path / "results" / "base.json").read_text(encoding="utf-8")
    with pytest.raises(ValueError, match="base.json exists"):
        run("base")
    assert len(fakes["answer"]) == len(QUESTIONS)  # the second run never started
    assert (tmp_path / "results" / "base.json").read_text(encoding="utf-8") == before


def test_force_overwrites_an_existing_label(fakes, tmp_path):
    run("base", k=8)
    run("base", k=5, force=True)
    assert saved(tmp_path, "base")["settings"]["k"] == 5


@pytest.mark.parametrize("label", ["../outside", "a/b", "", "with space"])
def test_a_label_must_be_a_plain_file_name(fakes, label):
    with pytest.raises(ValueError, match="label"):
        run(label)


def test_no_answers_json_is_written(fakes, tmp_path):
    run("base")
    assert sorted(path.name for path in tmp_path.rglob("*.json")) == ["base.json", "questions.json"]


def row_of(text, verdict, supported, good_, refused, answer="an answer"):
    return {"book": "b", "question": text, "verdict": verdict, "supported": supported, "good": good_,
            "refused": refused, "answer": answer}


def results(label, *rows):
    return {"label": label, "created": "", "settings": {}, "summary": {"good": sum(r["good"] for r in rows)},
            "rows": list(rows)}


A = results("base", row_of("same", "correct", True, True, False),
            row_of("new answer, same grades", "correct", True, True, False, answer="first wording"),
            row_of("verdict", "wrong", False, False, False),
            row_of("supported", "correct", False, False, False),
            row_of("refused", "refused", False, False, True),
            row_of("only in base", "correct", True, True, False))
B = results("k5", row_of("same", "correct", True, True, False),
            row_of("new answer, same grades", "correct", True, True, False, answer="second wording"),
            row_of("verdict", "partly", False, False, False),
            row_of("supported", "correct", True, True, False),
            row_of("refused", "wrong", False, False, False),
            row_of("only in k5", "correct", True, True, False))


def test_compare_lists_exactly_the_changed_questions():
    changed = changed_questions(A, B)
    assert [c["question"] for c in changed] == ["verdict", "supported", "refused", "only in base", "only in k5"]
    assert changed[0]["changes"] == {"verdict": ("wrong", "partly")}
    assert changed[1]["changes"] == {"supported": (False, True), "good": (False, True)}
    assert changed[2]["changes"] == {"verdict": ("refused", "wrong"), "refused": (True, False)}


def test_compare_prints_both_summaries_and_shortened_answers(tmp_path, monkeypatch, capsys):
    long_answer = "word " * 40
    a = results("base", row_of("q", "wrong", False, False, False, answer=long_answer))
    b = results("k5", row_of("q", "correct", True, True, False, answer="short"))
    monkeypatch.setattr(answers, "RESULTS_DIR", tmp_path)
    for data in (a, b):
        (tmp_path / f"{data['label']}.json").write_text(json.dumps(data), encoding="utf-8")
    monkeypatch.setattr(db, "connect", lambda: pytest.fail("compare must not touch the database"))
    answers.main(["--compare", "base", "k5"])
    out = capsys.readouterr().out
    assert re.search(r"good:\s+0\s+1", out)
    assert " ".join(long_answer.split())[:100] in out and " ".join(long_answer.split())[:101] not in out
    assert "verdict: wrong -> correct" in out and "short" in out


@pytest.mark.parametrize("argv", [["--label", "a", "--compare", "a", "b"], [], ["--compare", "a"]])
def test_label_and_compare_are_exclusive_and_one_is_needed(argv):
    with pytest.raises(SystemExit) as error:
        build_parser().parse_args(argv)
    assert error.value.code == 2


def test_git_state_of_this_repository():
    state = git_state()
    assert re.fullmatch(r"[0-9a-f]{40}", state["commit"]) and isinstance(state["uncommitted_changes"], bool)


@pytest.mark.db
def test_book_settings_come_from_the_books_table(conn):
    unit = {"book": "a_novel", "text": "t", "pages": [1], "chapter": None, "blocks": [[1, 0]]}
    store.load(conn, [unit], np.ones((1, 1024), dtype=np.float32), "bge-m3-8k", CHUNKS["when_the_sleeper_wakes"])
    assert answers.book_settings(conn) == {"a_novel": CHUNKS["when_the_sleeper_wakes"]}
