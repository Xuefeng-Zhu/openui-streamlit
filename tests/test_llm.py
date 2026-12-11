import asyncio
import json

import httpx
import pytest

from openui_streamlit import LLM
from openui_streamlit.llm import DEFAULT_BASE_URL, DEFAULT_MODEL, CompletionError


def sse(*deltas, finish="stop"):
    chunks = [{"choices": [{"index": 0, "delta": {"content": delta}}]} for delta in deltas]
    if finish is not None:
        chunks.append({"choices": [{"index": 0, "delta": {}, "finish_reason": finish}]})
    content = "".join(f"data: {json.dumps(chunk)}\n\n" for chunk in chunks)
    if finish is not None:
        content += "data: [DONE]\n\n"
    return httpx.Response(200, headers={"Content-Type": "text/event-stream"}, text=content)


def test_transport_streams_text_with_default_model_and_nebius_endpoint(monkeypatch):
    for name in ("OPENUI_BASE_URL", "OPENUI_MODEL", "OPENUI_API_KEY"):
        monkeypatch.delenv(name, raising=False)

    def respond(request):
        assert str(request.url) == DEFAULT_BASE_URL + "chat/completions"
        assert "Authorization" not in request.headers
        assert json.loads(request.content) == {
            "model": DEFAULT_MODEL,
            "stream": True,
            "messages": [
                {"role": "system", "content": "System"},
                {"role": "user", "content": "Question"},
            ],
        }
        return sse("root = ", 'TextContent("Ready")')

    llm = LLM(transport=httpx.MockTransport(respond))

    async def run():
        return [part async for part in llm.stream("Question", system_prompt="System")]

    assert asyncio.run(run()) == ["root = ", 'TextContent("Ready")']


@pytest.mark.parametrize(
    ("reason", "error"),
    [(None, "ended before"), ("length", "stopped early"), ("content_filter", "stopped early")],
)
def test_incomplete_sse_is_reported_as_failure_after_text(reason, error):
    llm = LLM(transport=httpx.MockTransport(lambda request: sse("partial", finish=reason)))

    async def run():
        received = []
        with pytest.raises(CompletionError, match=error):
            async for part in llm.stream("Question"):
                received.append(part)
        assert received == ["partial"]

    asyncio.run(run())
