"""Run the offline example as a Streamlit app."""

import re
from pathlib import Path

from streamlit.testing.v1 import AppTest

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

    app.sidebar.selectbox[0].set_value("Sample replay · Fulfillment and handoff").run()
    assert not app.exception
    assert app.metric[0].value == "1284"

    app.selectbox[0].set_value("coastal").run()
    assert not app.exception and app.metric[0].value == "856"

    app.text_area[0].set_value("Check the Portland backlog.").run()
    save = next(button for button in app.button if button.label == "Save handoff")
    assert not save.disabled
    save.click().run()
    assert not app.exception
    assert [error.value for error in app.error] == ["Handoff note: This field is required"]
    assert app.session_state.handoffs == [
        {"region": "coastal", "note": "Check the Portland backlog."}
    ]
    assert app.session_state.turns == ["Summarize the saved handoff"]
    assert app.text_area[0].value == ""
    assert not next(button for button in app.button if button.label == "Save handoff").disabled

    app.sidebar.radio[0].set_value("Live LLM").run()
    assert not app.exception
    assert app.chat_input[0].placeholder == "Ask OpenUI"
    assert app.sidebar.expander[0].label == "System prompt"
    assert "load_shipments(region: string)" in app.sidebar.code[0].value
