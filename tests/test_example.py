"""Run the offline example as a Streamlit app."""

import os
import re
import sysconfig
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import streamlit as st
from streamlit.testing.v1 import AppTest

import openui_streamlit

CHECKOUT = Path(__file__).resolve().parents[1]


def test_readme_hello_snippet(tmp_path):
    readme = (CHECKOUT / "README.md").read_text(encoding="utf-8")
    snippet = re.search(r"```python\n(.*?)\n```", readme, flags=re.DOTALL)
    assert snippet is not None
    hello = tmp_path / "hello.py"
    hello.write_text(snippet[1], encoding="utf-8")
    app = AppTest.from_file(str(hello), default_timeout=20).run()
    assert not app.exception
    assert app.markdown[0].value == "Welcome"
    assert app.text_input[0].placeholder == "Type your name"


def test_readme_stream_reruns_deliver_one_event_per_click():
    readme = (CHECKOUT / "README.md").read_text(encoding="utf-8")
    snippet = re.findall(r"```python\n(.*?)\n```", readme, flags=re.DOTALL)[1]
    app = AppTest.from_string(snippet, default_timeout=20).run()
    app.button[0].click().run()
    app.run()
    assert not app.exception
    assert [event["humanFriendlyMessage"] for event in app.session_state.events] == ["Next"]


@patch.dict(os.environ, OPENUI_API_KEY="")
def test_example_replay_handles_filter_submission_and_opens_live_chat():
    example = CHECKOUT / "examples" / "app.py"
    app = AppTest.from_file(str(example), default_timeout=20).run()
    assert not app.exception
    assert app.sidebar.radio[0].value == "Replay (offline)"
    assert app.sidebar.selectbox[0].value == "Mistral GLM Flash · Shipment hubs"
    assert "zai-glm-5-3-flash" in app.sidebar.caption[0].value
    assert app.dataframe[0].value["0"].tolist() == ["Oakland", "Reno", "Portland"]
    app.selectbox[0].set_value("coastal").run()
    assert app.dataframe[0].value["0"].tolist() == ["Oakland", "Portland"]

    with patch.object(st, "button", wraps=st.button) as button:
        app.sidebar.selectbox[0].set_value("Sample replay · Fulfillment and handoff").run()
    # The filter appears before the handoff form and becomes interactive on completion.
    reset_states = [
        call.kwargs.get("disabled", False)
        for call in button.call_args_list
        if call.args == ("Reset region",)
    ]
    assert reset_states and reset_states[0] and not reset_states[-1]
    assert not app.exception
    assert app.metric[0].value == "1284"

    app.selectbox[0].set_value("coastal").run()
    assert not app.exception and app.metric[0].value == "856"
    assert [error.value for error in app.error] == ["Handoff note: This field is required"]

    app.text_area[0].set_value("Check the Portland backlog.").run()
    save = next(button for button in app.button if button.label == "Save handoff")
    assert not save.disabled
    save.click().run()
    assert not app.exception
    assert not app.error
    assert app.session_state.handoffs == [
        {"region": "coastal", "note": "Check the Portland backlog."}
    ]
    assert "Coastal · Check the Portland backlog." in [item.value for item in app.text]
    assert app.session_state.turns == ["Summarize the saved handoff"]
    assert app.text_area[0].value == "Check the Portland backlog."
    assert not next(button for button in app.button if button.label == "Save handoff").disabled

    app.sidebar.radio[0].set_value("Live LLM").run()
    assert not app.exception
    assert app.chat_input[0].placeholder == "Ask OpenUI"
    assert app.sidebar.expander[0].label == "System prompt"
    assert "load_shipments(region: string)" in app.sidebar.code[0].value


def check_installed_package():
    installed = Path(openui_streamlit.__file__).resolve().parent
    assert installed == Path(sysconfig.get_path("purelib")).resolve() / "openui_streamlit"
    source = CHECKOUT / "src" / "openui_streamlit"
    for path in source.rglob("*"):
        if path.suffix in {".py", ".json"}:
            relative = path.relative_to(source)
            assert (installed / relative).read_bytes() == path.read_bytes(), relative


if __name__ == "__main__":
    # Exercise the install without adding pytest or other development dependencies.
    check_installed_package()
    with TemporaryDirectory() as directory:
        test_readme_hello_snippet(Path(directory))
    test_example_replay_handles_filter_submission_and_opens_live_chat()
