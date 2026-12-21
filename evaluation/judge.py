import json

from rag import llm

SYSTEM = (
    "You grade an answer to a question about a book against the expected answer.\n"
    "- correct: the answer has the expected answer's key facts and nothing that contradicts them.\n"
    "- partly: some key facts are missing, and none is contradicted.\n"
    "- wrong: a key fact is contradicted, or the answer is off-topic, or it is a hedge instead of an answer.\n"
    "Extra details don't lower the verdict unless they contradict the expected answer.\n"
    "Judge by meaning, not wording: a quoted expected answer, a synonym or a relationship that names the same "
    "fact in other words counts as that fact.\n"
    "A hedge such as \"not mentioned\" or \"not specified\" instead of an answer is wrong. Example: expected "
    "\"In 1848.\", answer \"Many years ago; the year is not specified.\": wrong.\n"
    "If the expected answer says the book doesn't give it, any answer is wrong.\n"
    "Ignore citation marks such as [2]. Give the reason in one short sentence, then the verdict."
)
SCHEMA = {"type": "object",
          "properties": {"reason": {"type": "string"},
                         "verdict": {"type": "string", "enum": ["correct", "partly", "wrong"]}},
          "required": ["reason", "verdict"]}  # the reason first, so the verdict follows from it


def judge(question: str, expected_answer: str, model_answer: str, refused: bool) -> dict:
    """Grade an answer against the expected one: {verdict: correct|partly|wrong|refused, reason}.

    A refusal is decided in code, with no model call: whether refusing was right depends on the question, not the text.
    """
    if refused:
        return {"verdict": "refused", "reason": "The system refused to answer."}
    prompt = f"Question: {question}\nExpected answer: {expected_answer}\nAnswer: {model_answer}"
    reply = llm.generate(prompt, system=SYSTEM, temperature=0.0, max_tokens=200, schema=SCHEMA)
    try:
        data = json.loads(reply)
    except json.JSONDecodeError:
        data = None
    if not (isinstance(data, dict) and isinstance(data.get("reason"), str)
            and data.get("verdict") in SCHEMA["properties"]["verdict"]["enum"]):
        raise llm.LLMError(f"The judge's reply isn't a verdict: {reply[:200]}")
    return {"verdict": data["verdict"], "reason": data["reason"]}


def supported(checks: dict) -> bool:
    """Whether the answer cites an excerpt holding the question's evidence, from grade()'s checks: no model involved."""
    # shortcut: needs the eval's evidence quotes, so only eval questions get it; real questions need an LLM check
    # that each cited excerpt supports its sentence
    return checks["evidence_retrieved"] and checks["evidence_cited"]
