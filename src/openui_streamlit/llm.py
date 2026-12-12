"""Asynchronous Chat Completions streaming for OpenAI-compatible endpoints."""

from __future__ import annotations

import json
import os
from collections.abc import AsyncIterator, Sequence
from types import MappingProxyType
from typing import TypedDict

import httpx

from .library import prompt

PRESETS = MappingProxyType(
    {
        "gateway": "https://api.thesys.dev/v1",
        "nebius": "https://api.tokenfactory.nebius.com/v1",
        "openai": "https://api.openai.com/v1",
        "ollama": "http://localhost:11434/v1",
        "local": "http://localhost:11434/v1",
    }
)
DEFAULT_BASE_URL = PRESETS["nebius"] + "/"
DEFAULT_MODEL = "Qwen/Qwen3-30B-A3B-Instruct-2507"


class Message(TypedDict):
    role: str
    content: str


class CompletionError(RuntimeError):
    """The provider returned an error or invalid completion stream."""


async def _events(response: httpx.Response) -> AsyncIterator[str]:
    # Only a blank line dispatches an SSE event. EOF may cut off a completion marker.
    data: list[str] = []
    async for line in response.aiter_lines():
        if not line:
            if data:
                yield "\n".join(data)
                data.clear()
        elif line.startswith("data:"):
            data.append(line[5:].removeprefix(" "))


class LLM:
    """Stream with explicit settings or the OPENUI_BASE_URL/API_KEY/MODEL environment."""

    def __init__(
        self,
        *,
        model: str | None = None,
        base_url: str | None = None,
        api_key: str | None = None,
        preset: str | None = None,
        timeout: float = 60,
        max_tokens: int | None = None,
        reasoning_effort: str | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        if preset is not None and preset not in PRESETS:
            raise ValueError(f"Unknown OpenUI preset {preset!r}. Choose from {', '.join(PRESETS)}.")
        url = base_url or (PRESETS[preset] if preset else os.getenv("OPENUI_BASE_URL"))
        self.base_url = (url or DEFAULT_BASE_URL).rstrip("/")
        self.model = model or os.getenv("OPENUI_MODEL") or DEFAULT_MODEL
        self._api_key = os.getenv("OPENUI_API_KEY") if api_key is None else api_key
        self._timeout = timeout
        self._max_tokens = max_tokens
        self._reasoning_effort = reasoning_effort
        self._transport = transport

    async def stream(
        self, messages: str | Sequence[Message], *, system_prompt: str | None = None
    ) -> AsyncIterator[str]:
        """Yield choice zero's text deltas, including any OpenUI message framing."""
        history = [{"role": "user", "content": messages}] if isinstance(messages, str) else messages
        system = prompt() if system_prompt is None else system_prompt
        payload = {
            "model": self.model,
            "stream": True,
            "messages": [{"role": "system", "content": system}, *history],
        }
        if self._max_tokens is not None:
            payload["max_tokens"] = self._max_tokens
        if self._reasoning_effort is not None:
            payload["reasoning_effort"] = self._reasoning_effort
        headers = {"Accept": "text/event-stream"}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        async with (
            httpx.AsyncClient(timeout=self._timeout, transport=self._transport) as client,
            client.stream(
                "POST", f"{self.base_url}/chat/completions", json=payload, headers=headers
            ) as response,
        ):
            response.raise_for_status()
            if response.headers.get("content-type", "").split(";")[0] != "text/event-stream":
                raise CompletionError("Expected a text/event-stream Chat Completions response.")
            received_text = False
            finished = False
            async for event in _events(response):
                if event.strip() == "[DONE]":
                    finished = True
                    break
                try:
                    chunk = json.loads(event)
                    if "error" in chunk:
                        error = chunk["error"]
                        message = error.get("message", error) if isinstance(error, dict) else error
                        raise CompletionError(f"Completion stream error: {message}")
                    for choice in chunk.get("choices") or ():
                        if choice.get("index", 0) == 0:
                            if content := (choice.get("delta") or {}).get("content"):
                                if isinstance(content, list):
                                    content = "".join(
                                        part["text"]
                                        for part in content
                                        if part.get("type") == "text"
                                    )
                                elif not isinstance(content, str):
                                    raise TypeError("Expected a string delta")
                                if content:
                                    received_text = True
                                    yield content
                            reason = choice.get("finish_reason")
                            if reason == "stop":
                                finished = True
                            elif reason is not None:
                                raise CompletionError(f"The completion stopped early ({reason}).")
                except (ValueError, TypeError, AttributeError, KeyError) as exc:
                    raise CompletionError("Invalid JSON event in Chat Completions stream.") from exc
            if not received_text:
                raise CompletionError("The completion stream returned no text.")
            if not finished:
                raise CompletionError("The completion stream ended before the provider finished.")
