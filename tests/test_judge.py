import json

import pytest
import requests

from evaluation import judge as judge_module
from evaluation.judge import SCHEMA, judge, supported
from rag import llm


@pytest.fixture
def fake(monkeypatch):
    """Fake generate; the test sets calls["reply"]."""
    calls = {}

    def generate(prompt, system=None, temperature=0.0, max_tokens=1024, schema=None):
        calls["generate"] = {"prompt": prompt, "system": system, "temperature": temperature, "max_tokens": max_tokens,
                             "schema": schema}
        return calls["reply"]

    monkeypatch.setattr(llm, "generate", generate)
    return calls


def grade(fake, verdict, reason="Because.", answer="Nastenka is seventeen [1]."):
    fake["reply"] = json.dumps({"reason": reason, "verdict": verdict})
    return judge("How old is Nastenka?", "Seventeen.", answer, False)


def test_judge_returns_the_verdict_and_reason(fake):
    assert grade(fake, "correct", "It says seventeen.") == {"verdict": "correct", "reason": "It says seventeen."}


def test_the_prompt_has_the_question_expected_answer_and_answer(fake):
    grade(fake, "correct")
    prompt = fake["generate"]["prompt"]
    order = [prompt.index(part) for part in ("How old is Nastenka?", "Seventeen.", "Nastenka is seventeen [1].")]
    assert order == sorted(order)


def test_a_refusal_is_decided_in_code_without_the_model(fake):
    result = judge("Where does he first see her?", "On the embankment.", "The book does not say.", True)
    assert result["verdict"] == "refused" and result["reason"]
    assert "generate" not in fake


def test_the_rubric_is_in_the_system_prompt_and_the_call_is_deterministic(fake):
    grade(fake, "correct")
    call = fake["generate"]
    assert call["temperature"] == 0.0
    rules = ("key facts", "contradict", "off-topic", "Extra details don't lower the verdict", "meaning, not wording",
             "quoted", "synonym", "relationship", "not mentioned", "not specified", "Example", "any answer is wrong")
    for rule in rules:
        assert rule in call["system"]


def test_the_schema_asks_for_a_reason_then_one_of_three_verdicts(fake):
    grade(fake, "correct")
    assert fake["generate"]["schema"] == SCHEMA
    assert SCHEMA["required"] == ["reason", "verdict"]  # the reason first, so the verdict follows from it
    assert SCHEMA["properties"]["verdict"]["enum"] == ["correct", "partly", "wrong"]


@pytest.mark.parametrize("reply", [
    "correct",
    '{"reason": "Because."}',
    '{"reason": "Because.", "verdict": "right"}',
    '{"reason": "Because.", "verdict": "refused"}',  # only code says refused
    '{"reason": 3, "verdict": "correct"}',
])
def test_a_reply_that_isnt_a_verdict_raises(fake, reply):
    fake["reply"] = reply
    with pytest.raises(llm.LLMError, match="judge"):
        judge("How old is Nastenka?", "Seventeen.", "Nastenka is seventeen [1].", False)


@pytest.mark.parametrize("checks, expected", [
    ({"evidence_retrieved": True, "evidence_cited": True, "page_cited": True}, True),
    ({"evidence_retrieved": True, "evidence_cited": False, "page_cited": True}, False),
    ({"evidence_retrieved": False, "evidence_cited": False, "page_cited": True}, False),
])
def test_supported_needs_the_evidence_retrieved_and_cited(checks, expected):
    assert supported(checks) is expected


@pytest.fixture
def ollama():
    try:
        llm.SESSION.get(f"{llm.BASE_URL}/models", timeout=5)
    except requests.RequestException:
        pytest.skip("Ollama isn't reachable")


@pytest.mark.ollama
@pytest.mark.parametrize("question, expected, answer, verdict", [
    ("How old is Nastenka?", "Seventeen.", "Nastenka is seventeen [1].", "correct"),
    ("Whose novels does the lodger send Nastenka?", "Walter Scott’s, and later Pushkin too.",
     "Walter Scott’s novels [2]", "partly"),
    ("How long does Graham sleep?", "Two hundred and three years.", "Many years [7][5][6]", "wrong"),
    ("What is Graham’s first name?", "The book never gives it.", "Graham [1][7]", "wrong"),
    ("What was Ostrog doing when they came to tell him Graham had arrived?", "Preparing Graham’s double.",
     "He was preparing Graham's double. [3]", "correct"),
])  # answers from evaluation/review/answers_run1.json and answers_run2.json, verdicts from evaluation/review/manual_review.md
def test_real_verdicts_on_clear_cases(ollama, question, expected, answer, verdict):
    assert judge_module.judge(question, expected, answer, False)["verdict"] == verdict
