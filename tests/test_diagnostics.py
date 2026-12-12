import json

import pytest
from streamlit.testing.v1 import AppTest

from openui_streamlit import Runtime, library_spec
from openui_streamlit.lang import StreamingParser, parse

SOURCE = (
    "intro\r\n```openui\r\n"
    "  rejected text // original\r\n"
    "  broken = [1,\r\n"
    "root = Stack([TextContent(word)])\r\n"
    'word = "Recovered UI"\r\n```'
)


def test_diagnostics_recover_and_keep_original_stream_positions():
    library = library_spec()
    parser = StreamingParser(library)
    parser.push("ignored text\n")
    for part in SOURCE.splitlines(keepends=True):
        parser.push(part)
    result = parser.end()
    assert result == parse("ignored text\n" + SOURCE, library)
    assert list(result.statements) == ["root", "word"]
    assert [(d.line, d.column, d.statement) for d in result.diagnostics] == [
        (4, 3, "rejected text // original"),
        (5, 3, "broken = [1,"),
    ]


@pytest.mark.parametrize(
    ("tail", "rest", "preview", "final"),
    [
        (r"C:\q", "", r"C:\q", r"C:\q"),
        (r"C:\u12", "", r"C:\u12", r"C:\u12"),
        (r"C:\u26", "03", r"C:\u26", "C:☃"),
    ],
)
def test_double_quoted_escapes_preserve_raw_text_until_valid(tail, rest, preview, final):
    library = library_spec()
    runtime = Runtime(library)
    parser = StreamingParser(library)
    first = 'root = TextContent("' + tail
    last = rest + '")'
    assert runtime.load(parser.push(first)).root.props["text"] == preview
    assert runtime.load(parser.push(last)).root.props["text"] == final
    program = parser.end()
    assert program == parse(first + last, library)
    assert runtime.load(program).root.props["text"] == final


def test_stream_keeps_decoded_escapes_at_every_split_around_an_unfinished_escape():
    library = library_spec()
    opening = 'root = TextContent("Start'
    parts = [
        ("\\", "Start\\"),
        ("n", "Start\n"),
        ("\\", "Start\n\\"),
        ('"', 'Start\n"'),
        ("End", 'Start\n"End'),
        ("\\", 'Start\n"End\\'),
        ("\\", 'Start\n"End\\'),
    ]
    source = opening + "".join(delta for delta, _ in parts) + '")'
    final = parse(source, library)
    prefix = opening
    for delta, expected in parts:
        prefix += delta
        parser = StreamingParser(library)
        runtime = Runtime(library)
        assert runtime.load(parser.push(prefix)).root.props["text"] == expected
        parser.push(source[len(prefix) :])
        assert parser.end() == final
    assert Runtime(library).load(source).root.props["text"] == 'Start\n"End\\'


def test_diagnostics_and_debug_keep_the_valid_streamlit_tree_visible():
    app = AppTest.from_string(
        """
import streamlit as st
from openui_streamlit import render, stream

options = dict(key="demo", debug=st.session_state.debug, on_error=st.session_state.issues.append)
if "runtime" not in st.session_state:
    st.session_state.runtime = stream(st.session_state.source.splitlines(keepends=True), **options)
else:
    render(st.session_state.runtime, **options)
""",
        default_timeout=10,
    )
    app.session_state.source = SOURCE
    app.session_state.issues = []
    app.session_state.debug = True
    app.run()
    assert not app.exception
    assert app.markdown[0].value == "Recovered UI"
    diagnostics, debug = app.expander
    assert diagnostics.label == "Parser diagnostics · 2 rejected statements"
    assert diagnostics.text[0].value.startswith("3:3  Expected a statement")
    assert diagnostics.text[1].value.startswith("4:3  Unclosed delimiter")
    assert debug.label == "OpenUI debug"
    assert app.code[0].value == SOURCE
    report = json.loads(app.json[0].value)
    assert report["tree"]["type"] == "Stack"
    assert report["state"] == report["tools"] == {}
    assert [row["line"] for row in report["errors"]] == [3, 4]
    assert len(app.session_state.issues) == 2
    app.session_state.debug = False
    app.run()
    assert [element.label for element in app.expander] == [diagnostics.label]
    assert len(app.session_state.issues) == 2


def test_component_failure_is_inline_and_leaves_siblings_interactive():
    app = AppTest.from_string(r"""
import streamlit as st
from openui_streamlit import Library, render

library = Library()

def bad(context, props, children):
    if st.session_state.broken:
        raise ValueError("broken component")
    context.container.markdown("Recovered component")

library.register("BadWidget", render=bad)
render(
    'root = Stack([TextContent("Before"), bad, Input("note", "Type here")])\nbad = BadWidget()',
    key="broken", library=library, debug=True, on_error=st.session_state.issues.append,
)
""")
    app.session_state.broken = True
    app.session_state.issues = []
    app.run()
    assert not app.exception
    assert app.markdown[0].value == "Before"
    assert app.error[0].value == "BadWidget: broken component"
    (issue,) = app.session_state.issues
    assert (issue.source, issue.code, issue.statement_id, issue.component) == (
        "runtime",
        "render-error",
        "bad",
        "BadWidget",
    )
    assert json.loads(app.json[0].value)["errors"] == [issue.as_dict()]
    app.text_input[0].set_value("Still interactive").run()
    assert len(app.session_state.issues) == 1

    app.session_state.broken = False
    app.run()
    assert not app.exception and not app.error
    assert [item.value for item in app.markdown] == ["Before", "Recovered component"]
    assert app.text_input[0].value == "Still interactive"
    assert json.loads(app.json[0].value)["errors"] == []


def test_debug_replays_recent_preview_frames_after_a_rerun(monkeypatch):
    monkeypatch.setattr("openui_streamlit._render._PREVIEW_INTERVAL", 0)
    app = AppTest.from_string(r"""
import streamlit as st
from openui_streamlit import render, stream

options = dict(key="history", debug=True)
if "runtime" not in st.session_state:
    st.session_state.runtime = stream(['root = TextContent("Partial', ' text")\n'], **options)
else:
    render(st.session_state.runtime, **options)
""").run()
    assert not app.exception
    assert app.slider[0].label == "Stream preview frame"
    assert app.code[1].value == 'root = TextContent("Partial text")'
    assert json.loads(app.json[1].value)["root"]["props"]["text"] == "Partial text"
    app.slider[0].set_value(1).run()
    assert app.markdown[0].value == "Partial text"
    assert app.code[1].value == 'root = TextContent("Partial'
    assert any(caption.value.startswith("Preview frame 1 · ") for caption in app.caption)
    assert json.loads(app.json[1].value)["root"]["props"]["text"] == "Partial"


def test_render_reports_changed_error_lists_including_recovery():
    app = AppTest.from_string(r"""
import streamlit as st
from openui_streamlit import Library, render

library = Library()

def broken(context, props, children):
    raise ValueError("Renderer failed")

library.register("BrokenWidget", render=broken)
source = (
    'root = Stack([TextContent("Visible"), UnknownWidget(), BrokenWidget()])'
    if st.session_state.broken else 'root = TextContent("Recovered")'
)
render(
    source, key="error-list", library=library,
    on_error=st.session_state.issues.append, on_errors=st.session_state.issue_lists.append,
)
""")
    app.session_state.broken = True
    app.session_state.issues = []
    app.session_state.issue_lists = []
    app.run()
    assert not app.exception
    (current,) = app.session_state.issue_lists
    assert [issue.code for issue in current] == ["unknown-component", "render-error"]
    assert app.session_state.issues == list(current)

    app.run()
    assert not app.exception
    assert app.session_state.issue_lists == [current]

    app.session_state.broken = False
    app.run()
    assert not app.exception and not app.error
    assert app.markdown[0].value == "Recovered"
    assert app.session_state.issue_lists == [current, ()]
    assert app.session_state.issues == list(current)
