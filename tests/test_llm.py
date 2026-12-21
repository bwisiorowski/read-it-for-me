import importlib
import json
import re

import numpy as np
import pytest
import requests

from rag import llm

# what Ollama really returns (0.40.13)
MODEL_NOT_FOUND = '{"error":{"message":"model \'x\' not found","type":"not_found_error","param":null,"code":null}}'
PAGE_NOT_FOUND = "404 page not found"


class FakeResponse:
    def __init__(self, payload=None, status_code=200, text=""):
        self.payload = payload
        self.status_code = status_code
        self.text = text

    def json(self):
        return self.payload


def chat_reply(prompt_tokens=30, finish_reason="stop"):
    message = {"role": "assistant", "content": "Blue"}
    return FakeResponse({"choices": [{"message": message, "finish_reason": finish_reason}],
                         "usage": {"prompt_tokens": prompt_tokens}})


@pytest.fixture
def posts(monkeypatch):
    """Fake the HTTP call: record each one and answer with a [3, 4] vector per text, or one chat reply."""
    calls = []

    def post(url, json, timeout):
        calls.append({"url": url, "json": json, "timeout": timeout})
        if "input" in json:
            return FakeResponse({"data": [{"index": i, "embedding": [3.0, 4.0]} for i in range(len(json["input"]))]})
        return chat_reply()

    monkeypatch.setattr(llm.SESSION, "post", post)
    return calls


def answer_with(monkeypatch, response):
    """Fake the HTTP call: return this response, or raise it if it's an exception."""
    def post(url, json, timeout):
        if isinstance(response, Exception):
            raise response
        return response

    monkeypatch.setattr(llm.SESSION, "post", post)


def embedded(*vectors):
    return FakeResponse({"data": [{"index": i, "embedding": v} for i, v in vectors]})


def test_embed_returns_a_float32_matrix(posts):
    vectors = llm.embed(["one", "two", "three"])
    assert vectors.shape == (3, 2)
    assert vectors.dtype == np.float32


def test_embed_normalizes_rows(posts):
    vectors = llm.embed(["one", "two"])
    assert np.allclose(vectors, [[0.6, 0.8], [0.6, 0.8]])
    assert np.allclose(np.linalg.norm(vectors, axis=1), 1.0)


def test_embed_leaves_a_zero_vector_at_zero(monkeypatch):
    answer_with(monkeypatch, embedded((0, [0.0, 0.0])))
    assert llm.embed(["one"]).tolist() == [[0.0, 0.0]]


def test_embed_sends_batches(posts, monkeypatch):
    monkeypatch.setattr(llm, "BATCH_SIZE", 2)
    vectors = llm.embed(["a", "b", "c", "d", "e"])
    assert [call["json"]["input"] for call in posts] == [["a", "b"], ["c", "d"], ["e"]]
    assert vectors.shape == (5, 2)


def test_embed_call_uses_the_settings(posts):
    llm.embed(["a"])
    assert posts == [{"url": f"{llm.BASE_URL}/embeddings", "json": {"model": llm.EMBED_MODEL, "input": ["a"]},
                      "timeout": llm.TIMEOUT}]


def test_embed_orders_rows_by_index(monkeypatch):
    answer_with(monkeypatch, embedded((1, [0.0, 1.0]), (0, [1.0, 0.0])))
    assert llm.embed(["first", "second"]).tolist() == [[1.0, 0.0], [0.0, 1.0]]


def test_embed_of_an_empty_list_makes_no_call(posts):
    vectors = llm.embed([])
    assert posts == []
    assert vectors.shape == (0, 0)
    assert vectors.dtype == np.float32


@pytest.mark.parametrize("text", ["", "   ", "\n\t "])
def test_embed_rejects_empty_text_before_any_call(posts, text):
    with pytest.raises(llm.LLMError, match="Text 1 is empty"):
        llm.embed(["fine", text])
    assert posts == []


def test_embed_rejects_a_text_ollama_would_cut_before_any_call(posts):
    with pytest.raises(llm.LLMError, match=f"Text 1 has {llm.MAX_EMBED_CHARS + 1} characters"):
        llm.embed(["fine", "x" * (llm.MAX_EMBED_CHARS + 1)])
    assert posts == []


def test_embed_accepts_a_text_at_the_limit(posts):
    assert llm.embed(["x" * llm.MAX_EMBED_CHARS]).shape == (1, 2)


def test_embed_rejects_a_reply_with_too_few_vectors(monkeypatch):
    answer_with(monkeypatch, embedded((0, [1.0, 0.0])))
    with pytest.raises(llm.LLMError, match="1 vectors for 2 texts"):
        llm.embed(["one", "two"])


def test_generate_sends_the_prompt_and_returns_the_reply(posts):
    assert llm.generate("What colour is the sky?") == "Blue"
    assert posts == [{"url": f"{llm.BASE_URL}/chat/completions", "timeout": llm.TIMEOUT, "json": {
        "model": llm.CHAT_MODEL, "temperature": 0.0, "max_tokens": 1024,
        "messages": [{"role": "user", "content": "What colour is the sky?"}],
    }}]


def test_generate_sends_system_temperature_and_max_tokens(posts):
    llm.generate("Hello", system="Answer in one word.", temperature=0.7, max_tokens=64)
    assert posts[0]["json"]["temperature"] == 0.7
    assert posts[0]["json"]["max_tokens"] == 64
    assert posts[0]["json"]["messages"] == [{"role": "system", "content": "Answer in one word."},
                                            {"role": "user", "content": "Hello"}]


def test_generate_asks_for_json_matching_a_schema(posts):
    schema = {"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"]}
    llm.generate("Is the sky blue?", schema=schema)
    assert posts[0]["json"]["response_format"] == {"type": "json_schema",
                                                   "json_schema": {"name": "reply", "schema": schema}}


LONGEST_PROMPT = (llm.CHAT_CONTEXT - 1024) * llm.CHARS_PER_TOKEN


def test_generate_refuses_a_long_prompt_before_any_call(posts):
    with pytest.raises(llm.LLMError, match=f"{LONGEST_PROMPT + 1} characters"):
        llm.generate("x" * (LONGEST_PROMPT + 1))
    assert posts == []


def test_generate_limit_counts_the_system_message_and_max_tokens(posts):
    with pytest.raises(llm.LLMError, match="characters"):
        llm.generate("x" * (LONGEST_PROMPT - 9), system="y" * 10)
    with pytest.raises(llm.LLMError, match="characters"):
        llm.generate("x" * LONGEST_PROMPT, max_tokens=1025)
    assert posts == []


def test_generate_accepts_the_longest_prompt_and_the_stage_5_budget(posts):
    assert llm.generate("x" * LONGEST_PROMPT) == "Blue"
    assert LONGEST_PROMPT >= 27300  # 6500 tokens of book prose, at 4.2 characters per token


def test_generate_sees_a_cut_in_usage(monkeypatch):
    answer_with(monkeypatch, chat_reply(llm.CUT_TOKENS))  # what Ollama reports after a cut, whatever the real size
    with pytest.raises(llm.LLMError, match="cut"):
        llm.generate("a")


def test_generate_refuses_a_prompt_that_leaves_too_little_room(monkeypatch):
    tokens = llm.CHAT_CONTEXT - 1024 + 1
    answer_with(monkeypatch, chat_reply(tokens))
    with pytest.raises(llm.LLMError, match=f"{tokens} tokens"):
        llm.generate("a")
    assert llm.generate("a", max_tokens=1023) == "Blue"


@pytest.mark.parametrize("prompt_tokens", [llm.CUT_TOKENS - 1, llm.CUT_TOKENS + 1, llm.CHAT_CONTEXT - 1024])
def test_generate_accepts_a_count_that_fits(monkeypatch, prompt_tokens):
    answer_with(monkeypatch, chat_reply(prompt_tokens))
    assert llm.generate("a") == "Blue"


def test_generate_refuses_an_answer_cut_by_max_tokens(monkeypatch):
    answer_with(monkeypatch, chat_reply(finish_reason="length"))
    with pytest.raises(llm.LLMError, match="max_tokens=20"):
        llm.generate("a", max_tokens=20)


@pytest.mark.parametrize("call", [lambda: llm.embed(["a"]), lambda: llm.generate("a")])
def test_error_when_ollama_is_not_reachable(monkeypatch, call):
    answer_with(monkeypatch, requests.ConnectionError("refused"))
    with pytest.raises(llm.LLMError, match="not reachable.*ollama serve"):
        call()


@pytest.mark.parametrize("call, setting", [(lambda: llm.embed(["a"]), "EMBED_MODEL"),
                                           (lambda: llm.generate("a"), "CHAT_MODEL")])
@pytest.mark.parametrize("model, command", [
    ("llama3", "run: ollama pull llama3"),
    ("qwen2.5:14b", "run: ollama pull qwen2.5:14b"),
    ("bge-m3-8k","run: ollama create bge-m3-8k -f ollama/bge-m3-8k.Modelfile"),  # our variants are built, not pulled
])
def test_error_when_the_model_is_missing(monkeypatch, call, setting, model, command):
    monkeypatch.setattr(llm, setting, model)
    answer_with(monkeypatch, FakeResponse(status_code=404, text=MODEL_NOT_FOUND))
    with pytest.raises(llm.LLMError, match=re.escape(command)):
        call()


@pytest.mark.parametrize("error, message", [
    (requests.ReadTimeout("slow"), "LLM_TIMEOUT"),
    (FakeResponse(status_code=404, text=PAGE_NOT_FOUND), "404.*page not found"),  # a wrong LLM_BASE_URL, no pull hint
    (FakeResponse(status_code=500, text="out of memory"), "500.*out of memory"),
])
def test_other_errors_say_what_went_wrong(monkeypatch, error, message):
    answer_with(monkeypatch, error)
    with pytest.raises(llm.LLMError, match=message) as caught:
        llm.embed(["a"])
    assert "pull" not in str(caught.value)


@pytest.mark.parametrize("env, expected", [
    ({}, ("http://127.0.0.1:11434/v1", "bge-m3-8k", "qwen2.5-14b-8k", 120.0)),
    ({"LLM_BASE_URL": "http://ollama:1234/v1", "EMBED_MODEL": "e", "CHAT_MODEL": "c", "LLM_TIMEOUT": "5"},
     ("http://ollama:1234/v1", "e", "c", 5.0)),
])
def test_settings_come_from_env_vars_with_defaults(monkeypatch, env, expected):
    try:
        with monkeypatch.context() as m:
            for name in ("LLM_BASE_URL", "EMBED_MODEL", "CHAT_MODEL", "LLM_TIMEOUT"):
                m.delenv(name, raising=False)
            for name, value in env.items():
                m.setenv(name, value)
            importlib.reload(llm)
            assert (llm.BASE_URL, llm.EMBED_MODEL, llm.CHAT_MODEL, llm.TIMEOUT) == expected
    finally:
        importlib.reload(llm)


@pytest.fixture
def ollama():
    """Skip the test if Ollama isn't reachable."""
    try:
        llm.SESSION.get(f"{llm.BASE_URL}/models", timeout=5)
    except requests.RequestException:
        pytest.skip("Ollama isn't reachable")


@pytest.mark.ollama
def test_real_ollama(ollama, monkeypatch):
    vectors = llm.embed(["a white night in Petersburg", "a man wakes after two hundred years"])
    assert vectors.shape[0] == 2
    assert vectors.dtype == np.float32
    assert np.allclose(np.linalg.norm(vectors, axis=1), 1.0)
    assert "ok" in llm.generate("Reply with the single word: ok").lower()
    schema = {"type": "object", "properties": {"colour": {"type": "string", "enum": ["teal", "ochre"]}},
              "required": ["colour"]}
    reply = llm.generate("What is 2 + 2? Answer in one sentence.", schema=schema)
    assert json.loads(reply)["colour"] in ("teal", "ochre")
    # past the limits of the plain models: they cut embeddings at 2048 tokens and prompts at 4096, without an error
    reply = llm.post("/embeddings", {"model": llm.EMBED_MODEL, "input": ["word " * 2400]})
    assert reply["usage"]["prompt_tokens"] > 2048
    prompt = f"The code word is PELICAN.\n\n{'The night was long. ' * 1000}\n\nWhat is the code word?"
    assert "PELICAN" in llm.generate(prompt).upper()
    # digits take a token each, so this passes the character limit and only usage can show the cut
    with pytest.raises(llm.LLMError, match="cut"):
        llm.generate("1914-1918, 3.14159, 2026-11-01, 42, 007, 8192, " * 300)
    with pytest.raises(llm.LLMError, match="max_tokens=20"):
        llm.generate("Write a long essay about the night sky.", max_tokens=20)
    monkeypatch.setattr(llm, "EMBED_MODEL", "no-such-model")
    with pytest.raises(llm.LLMError, match="run: ollama pull no-such-model"):
        llm.embed(["a"])
