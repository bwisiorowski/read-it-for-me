from evaluation.answers import grade, summarize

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
