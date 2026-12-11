from pathlib import Path

from streamlit.testing.v1 import AppTest

from openui_streamlit import Library, prompt


def test_custom_component_renders_children_and_keeps_state_and_actions_live():
    example = Path(__file__).resolve().parents[1] / "examples" / "custom_component.py"
    app = AppTest.from_file(str(example)).run()
    assert not app.exception
    [score] = app.slider
    assert score.label == "How useful was this?"
    assert score.value == 3
    assert app.markdown[0].value == "Doubled score: 6"
    score.set_value(5).run()
    assert not app.exception
    assert app.slider[0].key == score.key
    assert app.markdown[0].value == "Doubled score: 10"
    app.button[0].click().run()
    assert app.success[0].value == "Recorded score: 5"
    assert app.slider[0].value == 5
    system_prompt = app.code[0].value
    assert (
        "Feedback(label: string, children: TextContent[], action: ActionExpression)"
        in system_prompt
    )
    assert "@DoubleScore(score: number) → number" in system_prompt
    assert "@RecordScore(score: number)" in system_prompt


def test_register_accepts_object_schema_and_prompt_accepts_python_tools():
    library = Library()
    library.register(
        "Greeting",
        schema={"type": "object", "properties": {"name": {"type": "string"}}},
        render=lambda ctx, props, children: None,
    )

    def find_customer(name: str) -> str:
        """Look up the customer by name."""
        return name

    instructions = prompt(library=library, tools={"find_customer": find_customer})
    assert "Greeting(name?: string)" in instructions
    assert "find_customer(name: string) → string" in instructions
    assert "Look up the customer by name." in instructions
    assert "## Query and Mutation" in instructions


def test_prompt_explains_each_scope_and_entity_list_number_labels():
    instructions = prompt()
    assert "The loop variable is available only inside the third argument" in instructions
    assert "Both fields are strings, even when rightVariant='number'" in instructions
    assert 'right: "" + row.count' in instructions


def test_keyed_view_refreshes_same_schema_functions_and_preserves_state_and_queries():
    calls = []

    def report():
        calls.append("report")
        return "Live report"

    app = AppTest.from_string(r"""
import streamlit as st
from openui_streamlit import Library, render

use_new_caption = st.toggle("Use new caption")
library = Library()

@library.function("Caption", params={"type": "object", "properties": {}})
def caption(args):
    return "New" if use_new_caption else "Original"

st.session_state.runtime = render(
    '''root = Stack([TextContent(@Caption()), TextContent(report), field])
       $note = ""
       field = FormControl("Note", Input("note", null, null, null, $note))
       report = Query("report", {}, "Waiting")''',
    key="report", library=library, tools={"report": st.session_state.report},
)
""")
    app.session_state.report = report
    app.run()
    assert not app.exception
    runtime = app.session_state.runtime
    assert [item.value for item in app.markdown] == ["Original", "Live report"]
    app.text_input[0].set_value("Draft note").run()

    app.toggle[0].set_value(True).run()
    assert not app.exception
    assert [item.value for item in app.markdown] == ["New", "Live report"]
    assert app.session_state.runtime is runtime
    assert runtime.state == {"$note": "Draft note"}
    assert app.text_input[0].value == "Draft note"
    assert calls == ["report"]
