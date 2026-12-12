import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import pytest
from streamlit.testing.v1 import AppTest

from openui_streamlit import LLM, _render

STOP = b'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\r\n\r\n'
DONE = b"data: [DONE]\r\n\r\n"
ONLINE = ("root = Stack([title])\n", 'title = TextContent("Online', ' now")')
CAFE = 'root = TextContent("Café ✨")'


def events(*deltas):
    frames = []
    for delta in deltas:
        choices = json.dumps([{"delta": {"content": delta}}], ensure_ascii=False)
        frames.append(f'data: {{"choices":\r\ndata: {choices}}}\r\n\r\n')
    return "".join(frames).encode()


@pytest.fixture
def endpoint(monkeypatch):
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    requests, responses = [], []

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def do_POST(self):
            body = self.rfile.read(int(self.headers["Content-Length"]))
            requests.append(json.loads(body)["messages"])
            chunks = responses.pop(0)
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Transfer-Encoding", "chunked")
            self.send_header("Connection", "close")
            self.end_headers()
            for chunk in chunks:
                self.wfile.write(b"%x\r\n%s\r\n" % (len(chunk), chunk))
            self.wfile.write(b"0\r\n\r\n")

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            url = f"http://127.0.0.1:{server.server_port}"
            yield LLM(base_url=url, api_key=""), requests, responses
        finally:
            server.shutdown()
            thread.join()


def mount_chat(llm):
    app = AppTest.from_string("""
import streamlit as st
from openui_streamlit import chat

chat(llm=st.session_state.llm, on_error=st.session_state.errors.append)
""")
    app.session_state.llm = llm
    app.session_state.errors = []
    app.run()
    return app


@pytest.mark.parametrize("tail", [b"", STOP[:-2], DONE[:-2]])
def test_chat_requires_a_complete_event_and_retries_in_order(endpoint, monkeypatch, tail):
    llm, requests, responses = endpoint
    burst = events(*ONLINE)
    responses.extend([[burst + tail], [burst + STOP]])
    previews = []
    draw = _render._draw_stream_preview

    def observe(body, context, frame, retained):
        previews.append(frame)
        return draw(body, context, frame, retained)

    # Observe every delta even when the whole reply arrives in one HTTP chunk.
    monkeypatch.setattr(_render, "_PREVIEW_INTERVAL", 0)
    monkeypatch.setattr(_render, "_draw_stream_preview", observe)
    app = mount_chat(llm)
    app.chat_input[0].set_value("Status").run()
    turns = app.session_state["openui:chat:chat"]
    assert not app.exception and "Answer failed" in app.error[0].value
    assert [error.code for error in app.session_state.errors] == ["stream-interrupted"]
    assert not turns[0].runtime.program.final
    assert app.markdown[-1].value == "Online now"

    next(button for button in app.button if button.label == "Retry answer").click().run()
    assert not app.exception and not app.error
    assert requests[0] == requests[1]
    assert turns[0].runtime.program.final
    assert turns[0].runtime.source == "".join(ONLINE)
    assert all(not frame.program.final and frame.root.type == "Stack" for frame in previews)
    assert [
        [child.props["text"] for child in frame.root.props["children"] if child is not None]
        for frame in previews
    ] == [[], ["Online"], ["Online now"]] * 2


def test_chat_replaces_content_and_hides_metadata_across_bytewise_chunks(endpoint):
    llm, requests, responses = endpoint
    reply = events(
        ']]>openui:content?library=test\r\nroot = TextContent("Old version")',
        "]]>openui:content\n" + CAFE,
        '\n]]>openui:context\n{"internal":true}\n]]>openui:end\n',
    )
    responses.append([bytes([byte]) for byte in reply + STOP + DONE])
    responses.append([events("root = TextContent(", '"SSE burst")') + DONE])
    app = mount_chat(llm)
    app.chat_input[0].set_value("First").run()
    assert not app.exception and not app.error
    assert [item.value for item in app.markdown] == ["First", "Café ✨"]
    app.chat_input[0].set_value("Next").run()
    assert not app.exception and not app.error
    assert app.markdown[-1].value == "SSE burst"
    assert not app.session_state.errors
    assert requests[1][1:] == [
        {"role": "user", "content": "First"},
        {"role": "assistant", "content": CAFE},
        {"role": "user", "content": "Next"},
    ]
