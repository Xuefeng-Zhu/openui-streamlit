import json

from streamlit.testing.v1 import AppTest

from openui_streamlit import library_spec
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


def test_diagnostics_and_debug_keep_the_valid_streamlit_tree_visible():
    app = AppTest.from_string("""
import streamlit as st
from openui_streamlit import render, stream

options = dict(key="demo", debug=st.session_state.debug, on_error=st.session_state.issues.append)
if "runtime" not in st.session_state:
    st.session_state.runtime = stream(st.session_state.source.splitlines(keepends=True), **options)
else:
    render(st.session_state.runtime, **options)
""")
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
