import os
from pathlib import Path

import numpy as np
import requests

BASE_URL = os.environ.get("LLM_BASE_URL", "http://127.0.0.1:11434/v1")  # localhost costs 2 s on Windows, IPv6 goes first
EMBED_MODEL = os.environ.get("EMBED_MODEL", "bge-m3-8k")  # our variants of bge-m3 and qwen2.5:14b, see ollama/
CHAT_MODEL = os.environ.get("CHAT_MODEL", "qwen2.5-14b-8k")
TIMEOUT = float(os.environ.get("LLM_TIMEOUT", "120"))  # seconds per request
BATCH_SIZE = 32  # texts per embeddings request
# shortcut: this fits bge-m3-8k, which cuts at 8192 tokens, lower it for a plain bge-m3, which cuts at 2048
MAX_EMBED_CHARS = 12000  # the densest text measured has 1.63 characters per token, book prose 3.6
CHAT_CONTEXT = 8192  # must equal num_ctx in ollama/qwen2.5-14b-8k.Modelfile
CUT_TOKENS = CHAT_CONTEXT // 2 + 2  # what usage.prompt_tokens says after Ollama cuts a prompt, whatever its real size
CHARS_PER_TOKEN = 4  # book prose has 4.2 on the chat model; denser text passes this check and meets the usage check
MODELFILES = Path(__file__).resolve().parents[1] / "ollama"
SESSION = requests.Session()  # keeps one connection open between requests


class LLMError(RuntimeError):
    """Ollama is down or refused a request. The message says what to do."""


def model_command(model: str) -> str:
    """The command that makes a missing model available."""
    if (MODELFILES / f"{model}.Modelfile").exists():
        return f"ollama create {model} -f ollama/{model}.Modelfile"
    return f"ollama pull {model}"


def post(path: str, payload: dict) -> dict:
    """POST to Ollama and return its JSON reply, or raise an LLMError."""
    try:
        response = SESSION.post(f"{BASE_URL}{path}", json=payload, timeout=TIMEOUT)
    except requests.ConnectionError as e:
        raise LLMError(f"Ollama not reachable at {BASE_URL}. Is it running? Start it with: ollama serve") from e
    except requests.Timeout as e:
        raise LLMError(f"No answer from Ollama in {TIMEOUT:g} s. A slow model may need a higher LLM_TIMEOUT.") from e
    if response.status_code == 404 and "model" in response.text:  # a wrong URL is also a 404, without "model"
        raise LLMError(f"Model {payload['model']} not found, run: {model_command(payload['model'])}")
    if response.status_code != 200:
        raise LLMError(f"Ollama returned {response.status_code} for {path}: {response.text[:200]}")
    return response.json()


def check_texts(texts: list[str]) -> None:
    """Refuse the texts Ollama would embed without saying anything is wrong."""
    for i, text in enumerate(texts):
        if not text.strip():
            raise LLMError(f"Text {i} is empty: its vector would look normal and match random questions")
        if len(text) > MAX_EMBED_CHARS:
            raise LLMError(f"Text {i} has {len(text)} characters, over the limit of {MAX_EMBED_CHARS}: "
                           "Ollama would cut it silently")


def embed(texts: list[str]) -> np.ndarray:
    """Embed texts in batches. Returns a float32 array (n, dim) with L2-normalized rows."""
    if not texts:
        return np.empty((0, 0), dtype=np.float32)
    check_texts(texts)
    rows = []
    for start in range(0, len(texts), BATCH_SIZE):
        batch = texts[start:start + BATCH_SIZE]
        data = post("/embeddings", {"model": EMBED_MODEL, "input": batch})["data"]
        if len(data) != len(batch):  # later rows would land on the wrong texts
            raise LLMError(f"Ollama returned {len(data)} vectors for {len(batch)} texts")
        rows += [item["embedding"] for item in sorted(data, key=lambda item: item["index"])]
    vectors = np.array(rows, dtype=np.float32)
    return vectors / np.maximum(np.linalg.norm(vectors, axis=1, keepdims=True), 1e-12)  # a zero vector stays zero


def generate(prompt: str, system: str | None = None, temperature: float = 0.0, max_tokens: int = 1024,
             schema: dict | None = None) -> str:
    """Return the chat model's reply to prompt, or raise an LLMError if the prompt or the answer would be cut.

    With a JSON schema, Ollama constrains the reply to JSON matching it.
    """
    limit = (CHAT_CONTEXT - max_tokens) * CHARS_PER_TOKEN
    size = len(prompt) + len(system or "")
    if size > limit:
        raise LLMError(f"Prompt has {size} characters, over the limit of {limit} with max_tokens={max_tokens}")
    messages = [{"role": "system", "content": system}] if system else []
    messages.append({"role": "user", "content": prompt})
    payload = {"model": CHAT_MODEL, "messages": messages, "temperature": temperature, "max_tokens": max_tokens}
    if schema:
        payload["response_format"] = {"type": "json_schema", "json_schema": {"name": "reply", "schema": schema}}
    reply = post("/chat/completions", payload)
    tokens = reply["usage"]["prompt_tokens"]
    if tokens == CUT_TOKENS:  # a real prompt of exactly this size is refused too: rare, and loud rather than silent
        raise LLMError(f"Ollama cut the prompt to {tokens} tokens: it doesn't fit the context of {CHAT_CONTEXT}")
    if tokens + max_tokens > CHAT_CONTEXT:
        raise LLMError(f"Prompt has {tokens} tokens: with max_tokens={max_tokens} it doesn't fit the context of "
                       f"{CHAT_CONTEXT}")
    choice = reply["choices"][0]
    if choice["finish_reason"] == "length":
        raise LLMError(f"The answer was cut off at max_tokens={max_tokens}: raise it or ask for a shorter answer")
    return choice["message"]["content"]
