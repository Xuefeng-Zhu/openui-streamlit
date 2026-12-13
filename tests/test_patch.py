from streamlit.testing.v1 import AppTest

from openui_streamlit import Runtime, library_spec
from openui_streamlit.lang import StreamingParser, parse

SOURCE = """root = Stack([heading, form, TextContent(summary), TextContent($region)])
heading = TextContent("Original report")
$region = "all"
summary = Query("report", {}, "Waiting for report")
form = Form("notes", Buttons([]), [FormControl("Note", Input("note")), FormControl("Region", Input("region", null, "text", null, $region))])
"""


def test_patch_reintroduces_a_deleted_state_declaration_at_the_end():
    runtime = Runtime(library_spec())
    original = runtime.load('$a = 1\n$b = $a\nroot = TextContent("" + $b)')
    assert original.state == {"$a": 1, "$b": 1}
    assert original.root.props["text"] == "1"
    updated = runtime.apply_patch("$a = null\n$a = 2")
    assert list(updated.program.statements) == ["$b", "root", "$a"]
    assert updated.state == {"$a": 2, "$b": None}
    assert updated.root.props["text"] == ""


def test_render_view_applies_a_patch_and_keeps_widget_values_and_query_results():
    calls = []

    def report():
        calls.append("report")
        return "Live report"

    app = AppTest.from_string("""
import streamlit as st
from openui_streamlit import render

def patch():
    st.session_state.view.apply_patch(st.session_state.patch)

st.button("Apply patch", on_click=patch)
st.session_state.view = render(st.session_state.source, key="report", tools=st.session_state.tools)
""")
    app.session_state.source = SOURCE
    app.session_state.patch = (
        'Update:\n```openui\n  rejected line\nheading = TextContent("Updated report")\n'
        'form = Form("Cut-off replacement\n```'
    )
    app.session_state.tools = report
    app.run()
    assert not app.exception
    assert calls == ["report"]
    start = app.session_state.view
    keys = [widget.key for widget in app.text_input]
    app.text_input[0].set_value("Draft note").run()
    app.text_input[1].set_value("coastal").run()
    app.button[0].click().run()
    assert not app.exception
    assert app.session_state.view is start
    assert [item.value for item in app.markdown] == ["Updated report", "Live report", "coastal"]
    assert [widget.key for widget in app.text_input] == keys
    assert [widget.value for widget in app.text_input] == ["Draft note", "coastal"]
    assert start.state["$region"] == "coastal"
    assert start.diagnostics[0].line == 3
    assert 'heading = TextContent("Updated report")' in start.source
    assert "Cut-off replacement" not in start.source
    assert calls == ["report"]


def test_failed_replacement_stream_keeps_the_completed_view_and_query_cache():
    calls = []

    def report():
        calls.append("report")
        return "Live report"

    app = AppTest.from_string("""
import streamlit as st
from openui_streamlit import StreamError, render, stream

def failed():
    yield 'root = TextContent("Unfinished'
    raise ConnectionError("Connection lost")

if st.button("Replace answer"):
    try:
        stream(failed(), key="report", tools=st.session_state.tools)
    except StreamError as exc:
        st.session_state.fallback = exc.runtime
else:
    st.session_state.view = render(st.session_state.source, key="report", tools=st.session_state.tools)
""")
    app.session_state.source = SOURCE
    app.session_state.tools = report
    app.run()
    view = app.session_state.view
    app.text_input[0].set_value("Draft note").run()
    app.button[0].click().run()
    assert not app.exception
    assert app.session_state.fallback is view
    assert view.program.final
    assert [item.value for item in app.markdown] == ["Original report", "Live report", "all"]
    assert app.text_input[0].value == "Draft note"
    assert not app.text_input[0].disabled
    assert calls == ["report"]


def test_interrupted_first_stream_keeps_the_last_drawable_source_and_state(monkeypatch):
    monkeypatch.setattr("openui_streamlit._render._PREVIEW_INTERVAL", 0)
    calls = []

    def report():
        calls.append("report")
        return "Live report"

    app = AppTest.from_string(r"""
import streamlit as st
from openui_streamlit import StreamError, render, stream

def failed():
    yield st.session_state.source
    yield '$region = "different"\nroot = null\n'
    raise ConnectionError("Connection lost")

if "fallback" in st.session_state:
    render(st.session_state.fallback, key="report", tools=st.session_state.tools)
else:
    try:
        stream(failed(), key="report", tools=st.session_state.tools)
    except StreamError as exc:
        st.session_state.fallback = exc.runtime
""")
    app.session_state.source = SOURCE
    app.session_state.tools = report
    app.run()
    assert not app.exception
    fallback = app.session_state.fallback
    assert fallback.source == SOURCE
    assert fallback.state == {"$region": "all"}
    assert not fallback.program.final
    for _ in range(2):
        assert [item.value for item in app.markdown] == [
            "Original report",
            "Waiting for report",
            "all",
        ]
        assert all(widget.disabled for widget in app.text_input)
        assert calls == []
        app.run()
        assert not app.exception


def test_patch_after_implicitly_closed_stream_retains_independent_tools_and_state():
    runtime = Runtime(library_spec())
    parser = StreamingParser(runtime.library)
    parser.push("""root = Stack([a,b])
$name = "initial"
args = {name: $name}
read = Query("read", args, {})
save = Mutation("save", args)
a = TextContent($name)
b = TextContent("B""")
    runtime.load(parser.end(), source=parser.source)
    runtime.set_state("$name", "A")
    frame = runtime.apply_patch('root = Stack([a,b,c])\nc = TextContent("C")')
    assert not frame.errors and not runtime.diagnostics
    assert [child.props["text"] for child in frame.root.props["children"]] == ["A", "B", "C"]
    assert {"read", "save", "args"} <= frame.program.statements.keys()
    assert frame.program.query_state_reads["read"] == {"$name"}


def test_record_conditional_boundaries_in_either_order_and_after_edit():
    record = 'r = false ? {v:"A"} : {v:"B"}'
    root = "root = TextContent(r.v)"
    for lines in ((record, root), (root, record)):
        runtime = Runtime(library_spec())
        source = "\n".join(lines)
        parser = StreamingParser(runtime.library)
        for chunk in (source, "\nfoo = 1"):
            frame = runtime.load(parser.push(chunk))
            assert frame.root.props["text"] == "B"
        assert parser.end() == parse(parser.source, runtime.library)
        assert runtime.load(parser.source).root.props["text"] == "B"
        edited = runtime.apply_patch(record.replace("false", "true"))
        assert edited.root.props["text"] == "A"
        assert not runtime.diagnostics


def test_raw_newline_preserves_json_escapes_across_chunks():
    runtime = Runtime(library_spec())
    parser = StreamingParser(runtime.library)
    parser.push(r'root = TextContent("before\t' + "\n")
    parser.push(r"\u00")
    frame = runtime.load(parser.push('41")'))
    assert frame.root.props["text"] == "before\t\nA"
    assert runtime.load(parser.source).root.props["text"] == "before\t\nA"


def test_fence_removes_provisional_defaults_but_keeps_written_and_prior_state():
    runtime = Runtime(library_spec())
    runtime.load('$prior = "saved"\nroot = TextContent($prior)')
    parser = StreamingParser(runtime.library)
    runtime.load(
        parser.push('$stray = 1\n$prior = 2\n$draft = "initial"\nroot = TextContent($draft)\n')
    )
    runtime.set_state("$draft", "typed")
    preview = runtime.load(parser.push('```openui\nroot = TextContent("[" + $draft + "]")\n```'))
    for frame in (preview, runtime.load(parser.end())):
        assert frame.state == {"$prior": "saved", "$draft": "typed"}
        assert frame.root.props["text"] == "[typed]"


def test_binding_at_column_one_is_an_argument_across_chunk_boundaries():
    runtime = Runtime(library_spec())
    source = 'root = Input("x",null,null,null,\n$x = $value)'
    for split in range(len(source)):
        parser = StreamingParser(runtime.library)
        parser.push(source[:split])
        parser.push(source[split:])
        frame = runtime.load(parser.end())
        assert not frame.errors and not frame.program.diagnostics
        assert frame.root.props["value"].name == "$x"
        assert frame.root.props["value"].setter is not None
