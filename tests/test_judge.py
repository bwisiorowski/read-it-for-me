import json

import pytest
import requests

import judge as judge_module
import llm
from judge import judge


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


def grade(fake, verdict, reason="Because.", refused=False, answer="Nastenka is seventeen [1]."):
    fake["reply"] = json.dumps({"reason": reason, "verdict": verdict})
    return judge("How old is Nastenka?", "Seventeen.", answer, refused)


def test_judge_returns_the_verdict_and_reason(fake):
    assert grade(fake, "correct", "It says seventeen.") == {"verdict": "correct", "reason": "It says seventeen."}


def test_the_prompt_has_the_question_expected_answer_and_answer(fake):
    grade(fake, "correct")
    prompt = fake["generate"]["prompt"]
    order = [prompt.index(part) for part in ("How old is Nastenka?", "Seventeen.", "Nastenka is seventeen [1].")]
    assert order == sorted(order)
    assert "refused" not in prompt


def test_a_refusal_is_said_in_the_prompt(fake):
    grade(fake, "refused", refused=True, answer="The book does not say.")
    assert "refused" in fake["generate"]["prompt"]


def test_the_rubric_is_in_the_system_prompt_and_the_call_is_deterministic(fake):
    grade(fake, "correct")
    call = fake["generate"]
    assert call["temperature"] == 0.0
    for rule in ("key facts", "contradict", "off-topic", "hedge", "a refusal is correct", "any answer is wrong"):
        assert rule in call["system"]


@pytest.mark.parametrize("refused, verdicts", [(False, ["correct", "partly", "wrong"]), (True, ["correct", "refused"])])
def test_the_schema_offers_only_the_verdicts_that_fit(fake, refused, verdicts):
    grade(fake, verdicts[0], refused=refused)
    schema = fake["generate"]["schema"]
    assert schema["required"] == ["reason", "verdict"]  # the reason first, so the verdict follows from it
    assert schema["properties"]["verdict"]["enum"] == verdicts


@pytest.mark.parametrize("reply", [
    "correct",
    '{"reason": "Because."}',
    '{"reason": "Because.", "verdict": "right"}',
    '{"reason": "Because.", "verdict": "refused"}',  # not one of the verdicts for an answer
    '{"reason": 3, "verdict": "correct"}',
])
def test_a_reply_that_isnt_a_verdict_raises(fake, reply):
    fake["reply"] = reply
    with pytest.raises(llm.LLMError, match="judge"):
        judge("How old is Nastenka?", "Seventeen.", "Nastenka is seventeen [1].", False)


@pytest.fixture
def ollama():
    try:
        llm.SESSION.get(f"{llm.BASE_URL}/models", timeout=5)
    except requests.RequestException:
        pytest.skip("Ollama isn't reachable")


@pytest.mark.ollama
@pytest.mark.parametrize("question, expected, answer, refused, verdict", [
    ("How old is Nastenka?", "Seventeen.", "Nastenka is seventeen [1].", False, "correct"),
    ("Whose novels does the lodger send Nastenka?", "Walter Scott’s, and later Pushkin too.",
     "Walter Scott’s novels [2]", False, "partly"),
    ("How long does Graham sleep?", "Two hundred and three years.", "Many years [7][5][6]", False, "wrong"),
    ("What is Graham’s first name?", "The book never gives it.", "Graham [1][7]", False, "wrong"),
    ("What is Nastenka’s surname?", "The book never gives it.", "The book does not say.", True, "correct"),
    ("Where does the narrator first see Nastenka?",
     "Leaning on the canal railing, as he walks home along the canal embankment after ten at night.",
     "The book does not say.", True, "refused"),
])  # answers from eval/answers_run1.json, verdicts from eval/manual_review.md
def test_real_verdicts_on_clear_cases(ollama, question, expected, answer, refused, verdict):
    assert judge_module.judge(question, expected, answer, refused)["verdict"] == verdict
