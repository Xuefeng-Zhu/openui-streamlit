import json

import httpx
from streamlit.testing.v1 import AppTest
from test_llm import sse

from openui_streamlit import LLM

FORM_REPLY = """root = Stack([TextContent("Report"), form])
form = Form("notes", Buttons([send]), [FormControl("Note", Input("note"), "Include a detail")])
send = Button("Send note", @ToAssistant("Summarize note", {topic: "report"}))
"""

CHAT_APP = """
import streamlit as st
from openui_streamlit import chat

chat(llm=st.session_state.llm, tools=st.session_state.tool, on_error=st.session_state.errors.append)
"""


def test_chat_streams_followup_with_form_context_and_can_retry_an_interrupted_answer():
    requests = []

    def fetch_report() -> str:
        """Load the current report."""
        return "Report"

    def respond(request):
        payload = json.loads(request.content)
        requests.append(payload["messages"])
        if len(requests) == 1:
            return sse(FORM_REPLY[:25], FORM_REPLY[25:])
        if len(requests) == 2:
            return sse('root = TextContent("Partial summary', finish=None)
        return sse('root = TextContent("Complete summary")')

    app = AppTest.from_string(CHAT_APP)
    app.session_state.llm = LLM(transport=httpx.MockTransport(respond))
    app.session_state.tool = fetch_report
    app.session_state.errors = []
    app.run()
    app.chat_input[0].set_value("Build a report").run()
    assert not app.exception
    assert len(app.chat_message) == 2
    assert app.markdown[1].value == "Report"
    assert "fetch_report() → string" in requests[0][0]["content"]
    assert requests[0][1] == {"role": "user", "content": "Build a report"}

    app.text_input[0].set_value("Portland backlog").run()
    app.button[0].click().run()
    assert not app.exception
    assert len(app.chat_message) == 4
    assert app.markdown[-1].value == "Partial summary"
    assert "Answer failed" in app.error[0].value
    assert app.session_state.errors[0].code == "stream-interrupted"
    followup = requests[1]
    assert followup[2] == {"role": "assistant", "content": FORM_REPLY.strip()}
    assert followup[-1]["role"] == "user"
    text, context = followup[-1]["content"].split("\n\nOpenUI action context:\n")
    assert text == "Summarize note"
    assert json.loads(context) == {
        "context": {"topic": "report"},
        "formName": "notes",
        "formState": {"notes": {"note": {"value": "Portland backlog", "componentType": "input"}}},
    }

    app.run()
    assert app.markdown[-1].value == "Partial summary"
    assert not app.text_input[0].disabled
    assert app.text_input[0].value == "Portland backlog"
    next(button for button in app.button if button.label == "Retry answer").click().run()
    assert not app.exception and not app.error
    assert requests[1] == requests[2]
    assert app.markdown[-1].value == "Complete summary"
    app.text_input[0].set_value("Updated note").run()
    assert app.text_input[0].value == "Updated note"
    assert len(requests) == 3


def test_streamlit_llm_uses_env_before_secrets(monkeypatch):
    monkeypatch.setenv("OPENUI_BASE_URL", "https://env.example/v1/")
    monkeypatch.delenv("OPENUI_MODEL", raising=False)
    monkeypatch.delenv("OPENUI_API_KEY", raising=False)
    app = AppTest.from_string("""
import streamlit as st
from openui_streamlit._chat import _default_llm

client = _default_llm()
st.text(client.base_url)
st.text(client.model)
st.text(bool(client._api_key))
""")
    app.secrets["OPENUI_BASE_URL"] = "https://secrets.example/v1"
    app.secrets["OPENUI_MODEL"] = "secretly-configured-model"
    app.secrets["OPENUI_API_KEY"] = "test-key"
    app.run()
    assert not app.exception
    assert [item.value for item in app.text] == [
        "https://env.example/v1",
        "secretly-configured-model",
        "True",
    ]


def test_chat_edits_one_answer_in_place_and_retries_an_interrupted_patch():
    from test_patch import SOURCE

    requests, calls = [], []

    def report():
        calls.append("report")
        return "Live report"

    def respond(request):
        requests.append(json.loads(request.content)["messages"])
        if len(requests) == 1:
            return sse(SOURCE)
        if len(requests) == 2:
            return sse('heading = TextContent("Unfinished', finish=None)
        return sse('heading = TextContent("Edited report")')

    app = AppTest.from_string(CHAT_APP)
    app.session_state.llm = LLM(transport=httpx.MockTransport(respond))
    app.session_state.tool = report
    app.session_state.errors = []
    app.run()
    app.chat_input[0].set_value("Build the report").run()
    [edit] = app.expander
    assert edit.label == "Edit this answer"
    widget_keys = [field.key for field in app.text_input[:2]]
    app.text_input[0].set_value("Draft note").run()
    app.text_input[1].set_value("coastal").run()
    app.text_input[2].set_value("Retitle the report")
    next(button for button in app.button if button.label == "Apply edit").click().run()
    assert not app.exception
    assert [item.value for item in app.markdown] == [
        "Build the report",
        "Original report",
        "Live report",
        "coastal",
    ]
    assert "Edit failed" in app.error[0].value
    assert app.session_state.errors[0].code == "edit-interrupted"
    assert "## Edit Mode" in requests[1][0]["content"]
    assert "report()" in requests[1][0]["content"]
    assert requests[1][-2] == {"role": "assistant", "content": SOURCE.strip()}
    assert requests[1][-1] == {"role": "user", "content": "Retitle the report"}

    next(button for button in app.button if button.label == "Retry edit").click().run()
    assert not app.exception and not app.error
    assert all(button.label != "Retry edit" for button in app.button)
    assert len(app.chat_message) == 2
    assert [item.value for item in app.markdown] == [
        "Build the report",
        "Edited report",
        "Live report",
        "coastal",
    ]
    assert [field.value for field in app.text_input[:2]] == ["Draft note", "coastal"]
    assert [field.key for field in app.text_input[:2]] == widget_keys
    assert calls == ["report"]
    assert requests[1] == requests[2]
