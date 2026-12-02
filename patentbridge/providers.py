"""One provider interface. The first working key is DeepSeek. Others use the same call shape."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Protocol


class LLMProvider(Protocol):
    name: str
    model: str

    def complete(self, system: str, user: str) -> str | None:
        """Return model text, or None when no key or the call fails."""


class NullProvider:
    name = "none"
    model = "none"

    def __init__(self):
        self.errors: list[str] = []

    def complete(self, system: str, user: str) -> str | None:
        return None


CHAT_URLS = {
    "deepseek": "https://api.deepseek.com/chat/completions",
    "openai": "https://api.openai.com/v1/chat/completions",
    "grok": "https://api.x.ai/v1/chat/completions",
}


class ChatProvider:
    """OpenAI-compatible chat call. DeepSeek, OpenAI, Grok and a local server use it."""

    def __init__(self, name: str, url: str, api_key: str, model: str, temperature: float):
        self.name = name
        self.url = url
        self.api_key = api_key
        self.model = model
        self.temperature = temperature
        self.errors: list[str] = []

    def complete(self, system: str, user: str) -> str | None:
        payload = {
            "model": self.model,
            "temperature": self.temperature,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
        }
        request = urllib.request.Request(
            self.url,
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        text, error = _read_choice(request)
        if error:
            self.errors.append(error)
        return text


class ClaudeProvider:
    name = "claude"
    url = "https://api.anthropic.com/v1/messages"

    def __init__(self, api_key: str, model: str, temperature: float):
        self.api_key = api_key
        self.model = model
        self.temperature = temperature
        self.errors: list[str] = []

    def complete(self, system: str, user: str) -> str | None:
        payload = {
            "model": self.model,
            "max_tokens": 2000,
            "temperature": self.temperature,
            "system": system,
            "messages": [{"role": "user", "content": user}],
        }
        request = urllib.request.Request(
            self.url,
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "x-api-key": self.api_key,
                "anthropic-version": "2023-06-01",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=120) as response:
                body = json.loads(response.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            self.errors.append(_safe_error(exc))
            return None
        try:
            return body["content"][0]["text"]
        except (KeyError, IndexError, TypeError) as exc:
            self.errors.append(_safe_error(exc))
            return None


def build_provider(name: str, api_key: str | None, model: str, temperature: float) -> LLMProvider:
    if not api_key:
        return NullProvider()
    if name == "claude":
        return ClaudeProvider(api_key, model=model, temperature=temperature)
    url = CHAT_URLS.get(name)
    if name == "local":
        import os

        url = os.environ.get("PATENTBRIDGE_BASE_URL")
    if url:
        return ChatProvider(name, url, api_key, model, temperature)
    return NullProvider()


def _read_choice(request: urllib.request.Request) -> tuple[str | None, str | None]:
    try:
        with urllib.request.urlopen(request, timeout=120) as response:
            body = json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        return None, _safe_error(exc)
    try:
        return body["choices"][0]["message"]["content"], None
    except (KeyError, IndexError, TypeError) as exc:
        return None, _safe_error(exc)


def _safe_error(exc: BaseException) -> str:
    text = f"{type(exc).__name__}: {exc}"
    return re_sub_key(text)[:300]


def re_sub_key(text: str) -> str:
    import re

    return re.sub(r"sk-[A-Za-z0-9]+", "sk-***", text)
