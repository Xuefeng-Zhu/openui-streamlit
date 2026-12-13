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


@pytest.mark.parametrize("entry", ["render", "stream"])
def test_library_setup_failure_reports_resource_and_recovers(monkeypatch, entry):
    from openui_streamlit import _render

    def missing_library():
        raise FileNotFoundError("missing bundled schema")

    app = AppTest.from_string(r"""
import streamlit as st
from openui_streamlit import render, stream

source = 'root = TextContent("Hello")'
options = dict(key="setup", on_error=st.session_state.issues.append,
               on_errors=st.session_state.changes.append)
if st.session_state.entry == "stream":
    runtime = stream([source], **options)
else:
    runtime = render(source, **options)
st.session_state.frame = runtime.frame
""")
    app.session_state.entry = entry
    app.session_state.issues = []
    app.session_state.changes = []
    with monkeypatch.context() as patch:
        patch.setattr(_render, "_default_library", missing_library)
        app.run()
        assert not app.exception
        frame = app.session_state.frame
        assert frame.program.final
        (issue,) = frame.errors
        assert issue.code == "library-error"
        assert "openui-library.json" in issue.message
        assert "missing bundled schema" in issue.message
        assert app.error[0].value == issue.message
        app.run()
        assert app.session_state.issues == [issue]
        assert app.session_state.changes == [(issue,)]

    app.run()
    assert not app.exception and not app.error
    assert app.markdown[0].value == "Hello"
    assert app.session_state.frame.errors == ()
    assert app.session_state.changes == [(issue,), ()]


def test_failed_custom_root_replacement_keeps_previous_tree_until_repair():
    app = AppTest.from_string(r"""
import streamlit as st
from openui_streamlit import Library, render

def draw(ctx, props, children):
    ctx.container.markdown(props["item"] + " x" + str(props["quantity"]))
    if props["item"] == "broken":
        raise ValueError("out of stock")

library = Library()
library.register("InventorySlot", {
    "item": {"type": "string"},
    "quantity": {"type": "integer", "default": 1},
}, render=draw)
render(st.session_state.source, key="replace", library=library,
       on_errors=st.session_state.changes.append)
""")
    app.session_state.changes = []
    app.session_state.source = 'root = Stack([TextContent("Before"), TextContent("Sibling")])'
    app.run()
    assert not app.exception and not app.error
    app.session_state.source = 'root = InventorySlot("broken")'
    for _ in range(2):
        app.run()
        assert not app.exception
        assert [item.value for item in app.markdown] == ["Before", "Sibling"]
        assert "out of stock" in app.error[0].value
    ((issue,),) = app.session_state.changes
    assert issue.code == "render-error"
    app.session_state.source = 'root = InventorySlot("Kit")'
    app.run()
    assert not app.exception and not app.error
    assert app.markdown[0].value == "Kit x1"
    assert app.session_state.changes == [(issue,), ()]


def test_new_stream_resets_public_errors_before_reporting_identical_issues():
    app = AppTest.from_string("""
import streamlit as st
from openui_streamlit import stream

issues = st.session_state.setdefault("issues", [])
changes = st.session_state.setdefault("changes", [])
stream(['root = Stack([TextContent("ok"), ', 'Unknown()])'], key="same",
       on_error=issues.append, on_errors=changes.append)
""")
    app.run()
    app.run()
    assert not app.exception
    assert [issue.code for issue in app.session_state.issues] == ["unknown-component"] * 2
    assert [[i.code for i in group] for group in app.session_state.changes] == [
        ["unknown-component"],
        [],
        ["unknown-component"],
    ]


def test_late_fence_drops_cached_diagnostics_as_soon_as_prose_is_hidden():
    library = library_spec()
    parser = StreamingParser(library)
    for char in 'Here you go:\n```openui\nroot = TextContent("ok")\n```':
        frame = parser.push(char)
        assert frame == StreamingParser(library).push(parser.source)
    assert parser.end() == parse(parser.source, library)


def test_stable_statements_reuse_compilation_but_recompute_dependencies():
    library = library_spec()
    parser = StreamingParser(library)
    first = parser.push('root = TextContent(q)\nq = Query("read", args, "")\nargs = $id')
    assert first.query_state_reads["q"] == {"$id"}
    second = parser.push("\nargs = $tag")
    for name in ("root", "q"):
        assert second.statements[name] is first.statements[name]
    assert second.query_state_reads["q"] == {"$tag"}
    assert second == StreamingParser(library).push(parser.source)
    replacement = parser.push("\n```openui\nroot = Stack([Unknown()])\n```")
    assert replacement == StreamingParser(library).push(parser.source)
    assert not replacement.query_state_reads
    assert parser.end() == parse(parser.source, library)


def test_missing_operand_keeps_prefix_and_reports_only_on_completion():
    changes = []
    runtime = Runtime(library_spec(), on_errors=changes.append)
    parser = StreamingParser(runtime.library)
    for chunk in ('root = TextContent("Total: " + ', ")"):
        assert runtime.load(parser.push(chunk)).root.props["text"] == "Total: "
        assert changes == []
    frame = runtime.load(parser.end())
    assert frame.root.props["text"] == "Total: "
    ((issue,),) = changes
    assert (issue.code, issue.statement_id) == ("missing-operand", "root")
    runtime.load('root = TextContent("Total: " + 42)')
    assert changes == [(issue,), ()]


def test_registering_a_missing_component_clears_the_mounted_issue_list():
    app = AppTest.from_string("""
import streamlit as st
from openui_streamlit import Library, render

library = Library()
if st.session_state.fixed:
    library.register("Badge", render=lambda ctx, props, children: st.markdown("Ready"))
render('root = Stack([Badge()])', key="badge", library=library,
       on_errors=st.session_state.changes.append)
""")
    app.session_state.changes = []
    app.session_state.fixed = False
    app.run()
    app.session_state.fixed = True
    app.run()
    assert not app.exception and app.markdown[0].value == "Ready"
    assert [[issue.code for issue in issues] for issues in app.session_state.changes] == [
        ["unknown-component"],
        [],
    ]
