import json

import llm

SYSTEM = (
    "You grade an answer to a question about a book against the expected answer.\n"
    "- correct: the answer has the expected answer's key facts and nothing that contradicts them.\n"
    "- partly: some key facts are missing, and none is contradicted.\n"
    "- wrong: a key fact is contradicted, or the answer is off-topic, or it is a hedge instead of an answer "
    "(\"many years\", \"the exact number is not given\").\n"
    "- refused: the answer says the book doesn't say, but the expected answer has the facts.\n"
    "If the expected answer says the book doesn't give it, the question is not in the book: "
    "a refusal is correct and any answer is wrong.\n"
    "Ignore citation marks such as [2]. Give the reason in one short sentence, then the verdict."
)


def schema(refused: bool) -> dict:
    """A reason, then a verdict: correct or refused for a refusal, correct, partly or wrong for an answer."""
    verdicts = ["correct", "refused"] if refused else ["correct", "partly", "wrong"]
    return {"type": "object", "properties": {"reason": {"type": "string"}, "verdict": {"type": "string", "enum": verdicts}},
            "required": ["reason", "verdict"]}


def judge(question: str, expected_answer: str, model_answer: str, refused: bool) -> dict:
    """Grade an answer against the expected one: {verdict: correct|partly|wrong|refused, reason}."""
    prompt = f"Question: {question}\nExpected answer: {expected_answer}\nAnswer: {model_answer}"
    if refused:
        prompt += "\nThe system refused to answer."
    allowed = schema(refused)
    reply = llm.generate(prompt, system=SYSTEM, temperature=0.0, max_tokens=200, schema=allowed)
    try:
        data = json.loads(reply)
    except json.JSONDecodeError:
        data = None
    if not (isinstance(data, dict) and isinstance(data.get("reason"), str)
            and data.get("verdict") in allowed["properties"]["verdict"]["enum"]):
        raise llm.LLMError(f"The judge's reply isn't a verdict: {reply[:200]}")
    return {"verdict": data["verdict"], "reason": data["reason"]}
