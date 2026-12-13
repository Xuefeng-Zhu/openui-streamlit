"""Exercise OpenUI through real widgets and Streamlit reruns without a browser."""

import asyncio
import json
from copy import deepcopy

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest
from test_conformance import INTERACTIONS, case_id, check_interactions, json_file, read

from openui_streamlit import Runtime, library_spec
from openui_streamlit._components import FLEX_OPTIONS, STATEFUL_EXPANDER, STATEFUL_TABS
from openui_streamlit._render import LINK_BUTTON_CALLBACKS, RENDERERS
from openui_streamlit.lang import CallableTools

FIXTURE_APP = """
import streamlit as st
from openui_streamlit import render

st.session_state.runtime = render(
    st.session_state.source, key="fixture", library=st.session_state.library,
    tools=st.session_state.tools, on_action=st.session_state.events.append,
)
"""


def _app(source):
    return AppTest.from_string(source, default_timeout=20)


def _keys(widget):
    if not widget.key or ":[[" not in widget.key:
        return ()
    path, _part = json.loads(widget.key[widget.key.index(":[[") + 1 :])
    return tuple(segment[1] for segment in path)


def _find(widgets, component_id):
    return next((widget for widget in widgets if component_id in _keys(widget)), None)


@pytest.mark.parametrize("case", INTERACTIONS, ids=case_id)
def test_level_two_streamlit_widgets(case, library):
    fixture = json_file(case / "interactions.json")
    steps = iter(fixture["interactions"])
    expected = deepcopy(fixture["expected"])
    events, calls = [], []
    tools = CallableTools()
    link_urls = []

    def register(step):
        name, result = step["tool"], step["result"]

        async def tool(args):
            calls.append({"tool": name, "args": deepcopy(args)})
            return deepcopy(result)

        tools.tools[name] = tool

    app = _app(FIXTURE_APP)
    app.session_state.source = read(case / "input.oui")
    app.session_state.library = library
    app.session_state.tools = tools
    app.session_state.events = events
    step = next(steps, None)
    while step is not None and "tool" in step:
        register(step)
        step = next(steps, None)
    app.run()
    while step is not None:
        assert not app.exception
        if "type" in step:
            name, value = step["type"]
            widget = _find([*app.text_input, *app.selectbox], name)
            assert widget is not None, name
            widget.set_value(value).run()
        elif "click" in step:
            name = step["click"]
            widget = _find(app.button, name)
            if widget is not None:
                assert not widget.disabled
                widget.click().run()
            else:
                # AppTest exposes link protos but cannot open a browser tab.
                node = app.session_state.runtime.program.statements[name]
                label = dict(node.value.props)["label"].value
                links = [link.proto for link in app.get("link_button") if link.proto.label == label]
                assert len(links) == 1 and not links[0].disabled, name
                link_urls.append(links[0].url)
        else:
            register(step)
        step = next(steps, None)

    assert not app.exception
    expected_urls = [
        event["params"]["url"] for event in expected["events"] if event["type"] == "open_url"
    ]
    if LINK_BUTTON_CALLBACKS:
        assert link_urls == expected_urls
        # A Chromium test activates the combined native link and callback.
        expected["events"] = [event for event in expected["events"] if event["type"] != "open_url"]
    else:
        assert [link.proto.url for link in app.get("link_button")] == expected_urls
    check_interactions(expected, events, app.session_state.runtime.state, calls)


def test_stream_checkbox_forward_reference_at_every_split(monkeypatch):
    monkeypatch.setattr("openui_streamlit._render._PREVIEW_INTERVAL", 0)
    app = _app("""
import streamlit as st
from openui_streamlit import stream

source = (
    'root = Stack([TextContent("valid"),CheckBoxGroup("checks",[CheckBoxItem("one","descr",key)])])'
    '\\nkey = "k"'
)
finished = []
for split in range(1, len(source)):
    runtime = stream((source[:split], source[split:]), key=str(split))
    finished.append(runtime.program.final)
st.session_state.finished = finished
""").run()
    assert not app.exception
    assert app.session_state.finished == [True] * 103
    assert [item.value for item in app.markdown].count("valid") == 103
    assert [(item.label, item.disabled) for item in app.checkbox] == [("one", False)] * 103


def test_incomplete_and_incompatible_widget_options_leave_siblings_drawable(monkeypatch):
    monkeypatch.setattr("openui_streamlit._render._PREVIEW_INTERVAL", 0)
    app = _app("""
import streamlit as st
from openui_streamlit import render, stream

issues = []
stream(
    ['root = Stack([TextContent("kept"),Select("select",[SelectItem(key,"One")])])',
     '\\nkey = "k"'],
    key="select", debug=True, on_error=issues.append,
)
render(
    'root = Stack([TextContent("also kept"),CheckBoxGroup("checks",'
    '[TextContent("bad"),CheckBoxItem("good","description","good")])])',
    key="checkbox", on_error=issues.append,
)
st.session_state.issues = issues
""").run()
    assert not app.exception
    assert [item.label for item in app.checkbox] == ["good"]
    assert app.selectbox[0].options == ["One"]
    assert {"kept", "also kept"} <= {item.value for item in app.markdown}
    assert not any(issue.code == "render-error" for issue in app.session_state.issues)
    assert "render-error" not in app.json[0].value


def test_button_size_and_destructive_style_preserve_native_actions():
    app = _app(FIXTURE_APP)
    app.session_state.source = """
root = Stack([compact, danger, plain])
compact = Button("Delete", null, "secondary", "normal", "extra-small")
danger = Button("Delete", @ToAssistant("Delete item"), "secondary", "destructive", "large")
plain = Button("Keep")
"""
    app.session_state.library = library_spec()
    app.session_state.tools = None
    app.session_state.events = []
    app.run()
    assert not app.exception and not app.error
    assert [button.label for button in app.button] == ["Delete", "Delete", "Keep"]
    compact, danger = [element.proto.body for element in app.get("html")]
    assert "min-height: 26px" in compact and "background-color" not in compact
    assert "min-height: 48px" in danger and "background-color: #b42318" in danger
    assert compact.split("{")[0] != danger.split("{")[0]

    app.button[1].click().run()
    assert not app.exception and not app.error
    (event,) = app.session_state.events
    assert event["humanFriendlyMessage"] == "Delete item"


def test_legacy_url_button_dispatches_once_before_offering_a_native_link(monkeypatch):
    monkeypatch.setattr("openui_streamlit._render.LINK_BUTTON_CALLBACKS", False)
    app = _app(FIXTURE_APP)
    app.session_state.source = 'root = Button("Guide", @OpenUrl("http://127.0.0.1/guide"))'
    app.session_state.library = library_spec()
    app.session_state.tools = None
    app.session_state.events = []
    app.run()
    assert not app.exception and not app.get("link_button")
    assert app.session_state.events == []

    app.button[0].click().run()
    assert not app.exception
    (event,) = app.session_state.events
    assert event["type"] == "open_url"
    assert event["params"] == {"url": "http://127.0.0.1/guide"}
    (link,) = app.get("link_button")
    assert link.proto.url == event["params"]["url"] and not link.proto.disabled
    app.run()
    assert app.session_state.events == [event]


def test_progressive_dashboard_finalizes_then_runs_queries(monkeypatch):
    monkeypatch.setattr("openui_streamlit._render._PREVIEW_INTERVAL", 0)
    seen_buttons = []
    seen_text = []
    button = st.button
    markdown = st.markdown

    def observe_button(label, **kwargs):
        seen_buttons.append((label, kwargs.get("disabled", False)))
        return button(label, **kwargs)

    def observe_markdown(body, **kwargs):
        seen_text.append((len(st.session_state.progress), body))
        return markdown(body, **kwargs)

    monkeypatch.setattr(st, "button", observe_button)
    monkeypatch.setattr(st, "markdown", observe_markdown)
    app = _app("""
import streamlit as st
from openui_streamlit import stream

st.session_state.progress = []
parts = [
    "root = Card([title, later, go, chart])\\n",
    'title = CardHeader("Operations", "Today")\\n',
    'go = Button("Acknowledge")\\n',
    'chart = BarChart(["Mon", "Tue"], [Series("Tickets", data.counts)])\\n',
    'data = Query("tickets", {}, {counts: [0, 0]})\\n',
    'later = TextContent("Tickets',
    ' today")',
]

async def chunks():
    for part in parts:
        yield part
        st.session_state.progress.append(part)

async def tickets():
    assert st.session_state.progress == parts
    return {"counts": [2, 5]}

st.session_state.runtime = stream(chunks(), key="dashboard", tools={"tickets": tickets})
""").run()
    assert not app.exception
    assert not app.error
    assert app.subheader[0].value == "Operations"
    assert any(el.value == "Tickets today" for el in app.markdown)
    assert seen_text[0] == (5, "Tickets")
    assert app.get("arrow_vega_lite_chart") or app.get("vega_lite_chart")
    assert ("Acknowledge", True) in seen_buttons
    assert seen_buttons[-1] == ("Acknowledge", False)
    runtime = app.session_state.runtime
    source = "".join(app.session_state.progress)
    assert runtime.source == source

    async def batch_render():
        batch = Runtime(runtime.library, tools={"tickets": lambda args: {"counts": [2, 5]}})
        batch.load(source)
        batch.start()
        await batch.wait_idle()
        return batch.frame

    assert runtime.frame == asyncio.run(batch_render())
    assert runtime.tool_statuses() == {"data": "success"}


def test_stream_retains_a_chart_while_the_trailing_caption_changes(monkeypatch):
    draws = []
    chart, markdown = st.altair_chart, st.markdown

    def observe_chart(*args, **kwargs):
        draws.append("chart")
        return chart(*args, **kwargs)

    def observe_markdown(text, **kwargs):
        draws.append(text)
        return markdown(text, **kwargs)

    monkeypatch.setattr("openui_streamlit._render._PREVIEW_INTERVAL", 0)
    monkeypatch.setattr(st, "altair_chart", observe_chart)
    monkeypatch.setattr(st, "markdown", observe_markdown)
    app = _app(r"""
import streamlit as st
from openui_streamlit import stream

async def chunks():
    yield (
        'root = Stack([chart, label, caption])\n'
        'chart = BarChart(["Mon", "Tue"], [Series("Tickets", [2, 5])])\n'
        'label = TextContent("Weekly report")\n'
        'caption = TextContent("Shipment'
    )
    yield ' totals'
    yield ' for the week")\n'

st.session_state.runtime = stream(chunks(), key="caption")
""").run()
    assert not app.exception and not app.error
    assert draws == [
        "chart",
        "Weekly report",
        "Shipment",
        "Shipment totals",
        "Shipment totals for the week",
        "chart",
        "Weekly report",
        "Shipment totals for the week",
    ]
    assert [item.value for item in app.markdown] == [
        "Weekly report",
        "Shipment totals for the week",
    ]
    assert len(app.get("vega_lite_chart") or app.get("arrow_vega_lite_chart")) == 1
    runtime = app.session_state.runtime
    assert runtime.frame == Runtime(runtime.library).load(runtime.source)


def test_nested_preview_retains_chart_and_last_good_child_until_batch_equivalent_finish(
    monkeypatch,
):
    from streamlit.runtime.forward_msg_queue import ForwardMsgQueue

    emitted = []
    enqueue = ForwardMsgQueue.enqueue
    markdown = st.markdown

    def observe(queue, message):
        if message.delta.HasField("new_element"):
            element = message.delta.new_element
            emitted.append(
                (
                    element.WhichOneof("type"),
                    element.markdown.body,
                    tuple(message.metadata.delta_path),
                )
            )
        return enqueue(queue, message)

    def fail_mid_draw(body, **kwargs):
        if body == "Shipment interrupted":
            markdown("Partial output from a failed renderer", **kwargs)
            raise ValueError("Caption renderer failed")
        return markdown(body, **kwargs)

    monkeypatch.setattr("openui_streamlit._render._PREVIEW_INTERVAL", 0)
    monkeypatch.setattr(ForwardMsgQueue, "enqueue", observe)
    monkeypatch.setattr(st, "markdown", fail_mid_draw)
    script = r"""
import streamlit as st
from openui_streamlit import render, stream

parts = [
    'root = Stack([card])\n'
    'card = Card([caption, chart, Input("note", "Write a note")])\n'
    'chart = BarChart(["Mon", "Tue"], [Series("Tickets", [2, 5])])\n'
    'caption = TextContent("Shipment',
    ' interrupted',
    ' then recovered")\n',
]
if st.session_state.progressive:
    st.session_state.runtime = stream(parts, key="nested", debug=True)
else:
    st.session_state.runtime = render("".join(parts), key="nested")
"""
    app = _app(script)
    app.session_state.progressive = True
    app.run()
    assert not app.exception and not app.error
    assert sum(kind in {"vega_lite_chart", "arrow_vega_lite_chart"} for kind, _, _ in emitted) == 2
    assert all(body != "Partial output from a failed renderer" for _, body, _ in emitted)
    caption_paths = [
        path for kind, body, path in emitted if kind == "markdown" and body.startswith("Shipment")
    ]
    assert len(caption_paths) == 3
    assert caption_paths[0] == caption_paths[1]
    previews = app.session_state["openui:nested"].trace
    assert previews[1].snapshot["errors"] == [
        {
            "source": "runtime",
            "code": "render-error",
            "message": "TextContent: Caption renderer failed",
            "statementId": "caption",
            "component": "TextContent",
        }
    ]
    assert app.markdown[0].value == "Shipment interrupted then recovered"
    assert not app.text_input[0].disabled

    batch = _app(script)
    batch.session_state.progressive = False
    batch.run()
    assert not batch.exception and not batch.error
    assert app.session_state.runtime.frame == batch.session_state.runtime.frame
    assert [widget.key for widget in app.text_input] == [widget.key for widget in batch.text_input]


_CUSTOM_RENDER_APP = """
import streamlit as st
from openui_streamlit import Library, render, stream

def draw(ctx, props, children):
    label = props["label"]
    st.markdown(label if label != "broken" else "partial output")
    st.button("Custom action", key=ctx.widget_key(), disabled=ctx.disabled)
    if label == "broken":
        raise ValueError("renderer failed")

library = Library()
library.register("Custom", {"label": {"type": "string"}}, render=draw)
if st.session_state.get("preview"):
    runtime = stream(
        ['root = Custom("healthy")\\n', 'root = Custom("broken")'],
        key="custom", library=library, on_error=st.session_state.issues.append,
    )
else:
    runtime = render(
        st.session_state.source, key="custom", library=library,
        on_error=st.session_state.issues.append,
    )
"""


def test_custom_renderer_keeps_last_good_output_on_a_failed_rerun():
    app = _app(_CUSTOM_RENDER_APP)
    app.session_state.issues = []
    app.session_state.source = (
        'root = Stack([late, content, TextContent("sibling")])\ncontent = Custom("healthy")'
    )
    app.run()
    assert not app.exception and not app.error
    assert [item.value for item in app.markdown] == ["healthy", "sibling"]
    assert not app.button[0].disabled

    app.session_state.source = app.session_state.source.replace('"healthy"', '"broken"')
    app.session_state.source += '\nlate = TextContent("new sibling")'
    app.run()
    assert not app.exception
    assert [item.value for item in app.markdown] == ["new sibling", "healthy", "sibling"]
    assert app.button[0].disabled
    assert [item.value for item in app.error] == ["Custom: renderer failed"]
    assert [issue.code for issue in app.session_state.issues] == ["render-error"]

    app.session_state.source = app.session_state.source.replace('"broken"', '"recovered"')
    app.run()
    assert not app.exception and not app.error
    assert [item.value for item in app.markdown] == ["new sibling", "recovered", "sibling"]
    assert not app.button[0].disabled


def test_custom_renderer_discards_failed_preview_output(monkeypatch):
    from streamlit.runtime.forward_msg_queue import ForwardMsgQueue

    emitted = []
    enqueue = ForwardMsgQueue.enqueue

    def observe(queue, message):
        if message.delta.new_element.HasField("markdown"):
            emitted.append(message.delta.new_element.markdown.body)
        return enqueue(queue, message)

    monkeypatch.setattr(ForwardMsgQueue, "enqueue", observe)
    monkeypatch.setattr("openui_streamlit._render._PREVIEW_INTERVAL", 0)
    app = _app(_CUSTOM_RENDER_APP)
    app.session_state.issues = []
    app.session_state.preview = True
    app.run()
    assert not app.exception
    assert emitted == ["healthy", "healthy", "healthy"]
    assert [item.value for item in app.markdown] == ["healthy"]
    assert [issue.code for issue in app.session_state.issues] == ["render-error"]


def test_custom_renderer_clears_partial_writes_when_staging_is_unavailable(monkeypatch):
    from contextlib import nullcontext

    monkeypatch.setattr("openui_streamlit._render.stage_messages", nullcontext)
    app = _app(_CUSTOM_RENDER_APP)
    app.session_state.issues = []
    app.session_state.source = 'root = Stack([Custom("broken"),TextContent("sibling")])'
    app.run()
    assert not app.exception
    assert [item.value for item in app.markdown] == ["sibling"]
    assert [item.value for item in app.error] == ["Custom: renderer failed"]


def test_stream_parses_every_delta_but_coalesces_display_during_a_burst(monkeypatch):
    from openui_streamlit import _render

    draws = []
    parsed = []
    draw = _render._draw
    parser = _render.StreamingParser

    def track(*args, **kwargs):
        draws.append(kwargs.get("preview", False))
        return draw(*args, **kwargs)

    class ObservedParser(parser):
        def push(self, chunk, *, final=False):
            result = super().push(chunk, final=final)
            fresh = parser(self.library).push(self.source, final=final)
            assert result == fresh, self.source
            parsed.append((chunk, final))
            return result

    monkeypatch.setattr(_render, "monotonic", lambda: 1.0)
    monkeypatch.setattr(_render, "_draw", track)
    monkeypatch.setattr(_render, "StreamingParser", ObservedParser)
    app = _app(r"""
import streamlit as st
from openui_streamlit import stream

st.session_state.source = (
    'root = Stack([early, late])\n'
    'early = TextContent("First")\n'
    'late = TextContent("End of stream")'
)
st.session_state.runtime = stream(iter(st.session_state.source), key="burst")
""").run()
    assert not app.exception and not app.error
    source = app.session_state.source
    assert parsed == [(chunk, False) for chunk in source] + [("", True)]
    assert draws == [True, False]
    assert [item.value for item in app.markdown] == ["First", "End of stream"]
    assert app.session_state.runtime.source == source


def test_async_stream_flushes_a_buffered_preview_while_waiting_for_more_deltas(monkeypatch):
    from openui_streamlit import _render

    draw = _render._draw

    def observe(slot, context, frame, *, preview=False):
        if preview and frame.root.props["text"] == "First response":
            st.session_state.visible.set()
        return draw(slot, context, frame, preview=preview)

    monkeypatch.setattr(_render, "monotonic", lambda: 1.0)
    monkeypatch.setattr(_render, "_draw", observe)
    app = _app(r"""
import asyncio
import streamlit as st
from openui_streamlit import stream

async def chunks():
    st.session_state.visible = asyncio.Event()
    yield 'root = TextContent("First'
    yield ' response'
    await asyncio.wait_for(st.session_state.visible.wait(), timeout=2)
    yield ' complete")\n'

stream(chunks(), key="paused")
""").run()
    assert not app.exception and not app.error
    assert [item.value for item in app.markdown] == ["First response complete"]


def test_sync_stream_publishes_buffered_text_while_its_producer_is_paused(monkeypatch):
    from threading import Event

    paused, visible = Event(), Event()
    markdown = st.markdown

    def observe(text, **kwargs):
        result = markdown(text, **kwargs)
        if text == "Ready":
            assert paused.is_set()
            visible.set()
        return result

    monkeypatch.setattr("openui_streamlit._render.monotonic", lambda: 1.0)
    monkeypatch.setattr(st, "markdown", observe)
    app = _app(r"""
import streamlit as st
from openui_streamlit import stream

def chunks():
    yield 'root = TextContent("'
    yield 'Ready'
    st.session_state.paused.set()
    assert st.session_state.visible.wait(timeout=5)
    yield ' now")'

stream(chunks(), key="paused-sync")
""")
    app.session_state.paused = paused
    app.session_state.visible = visible
    app.run()
    assert visible.is_set()
    assert not app.exception and not app.error
    assert [item.value for item in app.markdown] == ["Ready now"]


def test_stream_signup_enables_both_buttons_and_validates_on_click(monkeypatch):
    monkeypatch.setattr("openui_streamlit._render._PREVIEW_INTERVAL", 0)
    buttons = []
    button = st.button

    def observe(label, **kwargs):
        buttons.append((label, kwargs["disabled"]))
        return button(label, **kwargs)

    monkeypatch.setattr(st, "button", observe)
    app = _app("""
import streamlit as st
from openui_streamlit import render, stream

source = '''root = Stack([title, form])
title = TextContent("Sign up", "large-heavy")
form = Form("signup", actions, [nameField, emailField])
nameField = FormControl("Name", Input("name", "Your name", "text", {required: true}))
emailField = FormControl("Email", Input("email", "you@example.com", "email", {required: true, email: true}))
actions = Buttons([submitBtn, cancelBtn], "row")
submitBtn = Button("Submit", @ToAssistant("Sign me up"), "primary")
cancelBtn = Button("Cancel", @ToAssistant("Cancel sign up"), "secondary")'''
if "events" not in st.session_state:
    st.session_state.events = []
    stream(source.splitlines(keepends=True), key="signup", on_action=st.session_state.events.append)
else:
    render(source, key="signup", on_action=st.session_state.events.append)
""").run()
    assert not app.exception
    assert buttons[-4:] == [
        ("Submit", True),
        ("Cancel", True),
        ("Submit", False),
        ("Cancel", False),
    ]
    app.button[0].click().run()
    assert not app.exception and not app.session_state.events
    assert [e.value for e in app.error] == [
        "Name: This field is required",
        "Email: This field is required",
    ]
    app.text_input[0].set_value("Ada")
    app.text_input[1].set_value("bad").run()
    app.button[0].click().run()
    assert not app.exception and not app.session_state.events
    assert [e.value for e in app.error] == ["Email: Please enter a valid email"]
    app.text_input[1].set_value("ada@example.org").run()
    app.button[0].click().run()
    assert not app.exception and not app.error
    (event,) = app.session_state.events
    assert event["humanFriendlyMessage"] == "Sign me up"
    assert event["formName"] == "signup"
    assert event["formState"] == {
        "signup": {
            "name": {"componentType": "input", "value": "Ada"},
            "email": {"componentType": "input", "value": "ada@example.org"},
        }
    }


@pytest.mark.parametrize(
    ("prop", "block"),
    [
        ("tags", 'TagBlock(["A",null,"B"])'),
        (
            "images",
            'ImageGallery([{src:"https://example.org/a.jpg",alt:"A"},null,{src:"https://example.org/b.jpg",alt:"B"}])',
        ),
        ("defaultValue", 'Slider("score","discrete",0,10,1,[1,null,3],"Scores")'),
    ],
)
def test_nullable_lists_preserve_data_and_render_siblings(prop, block):
    from openui_streamlit._components import IMAGE_ALT_TEXT
    from openui_streamlit.lang import StreamingParser

    app = _app("""
import streamlit as st
from openui_streamlit import render
render(st.session_state.runtime, key="nullable")
""")
    runtime = Runtime(library_spec())
    app.session_state.runtime = runtime
    parser = StreamingParser(runtime.library)
    source = f'root = Stack([block,TextContent("OK")])\nblock = {block}'
    for final in (False, True):
        runtime.load(parser.push("" if final else source, final=final), source=source)
        app.run()
        assert not app.exception and not app.error
        assert not runtime.diagnostics and not runtime.frame.errors
        assert runtime.frame.program.final is final
        values = runtime.frame.root.props["children"][0].props[prop]
        assert len(values) == 3 and values[1] is None
        assert app.markdown[-1].value == "OK"
        if prop == "tags":
            assert app.markdown[0].value == ":gray-badge[A] :gray-badge[B]"
        elif prop == "images":
            if IMAGE_ALT_TEXT:
                images = app.get("image") or app.get("imgs")
                assert [item.proto.imgs[0].alt for item in images] == ["A", "B"]
            else:
                a, b = app.get("html")
                assert 'alt="A"' in a.proto.body and 'alt="B"' in b.proto.body
        else:
            assert app.slider[0].value == (1, 3)
    if prop == "defaultValue":
        app.slider[0].set_value((1.0, 4.0)).run()
        assert not app.exception and not app.error
        assert app.slider[0].value == (1, 4)


def test_inline_validation_blocks_primary_submit():
    app = _app("""
import streamlit as st
from openui_streamlit import render

st.session_state.setdefault("events", [])
render('''
root = Card([form])
form = Form("contact", Buttons([send]), [FormControl("Email address", email, "Required")])
email = Input("email", "you@example.com", "email", {required: true, email: true})
send = Button("Send", @ToAssistant("Send note"))
''', key="contact", on_action=st.session_state.events.append)
""").run()
    assert not app.exception
    assert app.error[0].value == "Email address: This field is required"
    assert not app.button[0].disabled
    app.button[0].click().run()
    assert not app.exception and app.error
    app.text_input[0].set_value("invalid").run()
    assert app.error[0].value == "Email address: Please enter a valid email"
    assert not app.button[0].disabled
    app.button[0].click().run()
    assert not app.exception and app.error
    assert app.session_state.events == []
    app.text_input[0].set_value("support@example.com").run()
    assert not app.error and not app.button[0].disabled
    app.button[0].click().run()
    assert app.session_state.events[0]["formState"] == {
        "contact": {"email": {"value": "support@example.com", "componentType": "input"}},
    }


def test_required_checkbox_group_blocks_submission_until_an_option_is_selected():
    app = _app("""
import streamlit as st
from openui_streamlit import render

st.session_state.setdefault("events", [])
render('''
root = Stack([form])
form = Form("preferences", Buttons([send]), [FormControl("Updates", updates)])
updates = CheckBoxGroup("updates", [CheckBoxItem("Email", "", "email")], {required: true})
send = Button("Send", @ToAssistant("Save preferences"))
''', key="preferences", on_action=st.session_state.events.append)
""").run()
    assert not app.exception
    assert app.error[0].value == "Updates: At least one option is required"
    assert not app.button[0].disabled
    app.button[0].click().run()
    assert not app.exception and app.error
    assert app.session_state.events == []

    app.checkbox[0].check().run()
    assert not app.error and not app.button[0].disabled
    app.button[0].click().run()
    (event,) = app.session_state.events
    assert event["formState"] == {
        "preferences": {"updates": {"value": {"email": True}, "componentType": "checkboxgroup"}}
    }


@pytest.mark.parametrize("action", ["@Set(1, 2)", '@Bogus("no")'])
def test_invalid_explicit_action_does_not_trigger_the_default_button_action(action):
    app = _app(f"""
import streamlit as st
from openui_streamlit import render

st.session_state.setdefault("events", [])
render('root = Stack([Button("Invalid", {action}), Button("Continue")])',
       key="actions", on_action=st.session_state.events.append)
""").run()
    assert not app.exception
    app.button[0].click().run()
    assert not app.exception
    assert app.session_state.events == []
    app.button[1].click().run()
    (event,) = app.session_state.events
    assert event["type"] == "continue_conversation"
    assert event["humanFriendlyMessage"] == "Continue"


def test_stack_renders_primitive_children_in_order_and_keeps_widget_keys():
    app = _app("""
import streamlit as st
from openui_streamlit import render

render('root = Stack([' + st.session_state.prefix + 'TextContent("end"), note])\\n'
       'note = Input("note")', key="mixed")
""")
    app.session_state.prefix = ""
    app.run()
    key = app.text_input[0].key
    app.text_input[0].set_value("Draft").run()
    app.session_state.prefix = '"units", 42, true, '
    app.run()
    assert not app.exception
    assert [item.value for item in app if item.type in {"text", "markdown"}] == [
        "units",
        "42",
        "true",
        "end",
    ]
    assert app.text_input[0].key == key
    assert app.text_input[0].value == "Draft"


@pytest.mark.parametrize("legacy", [False, True])
def test_stack_row_layout(monkeypatch, legacy):
    native_container, native_columns = st.container, st.columns
    layouts = []
    columns = []

    def observe_container(**options):
        if options.get("horizontal"):
            layouts.append(options)
        return native_container(**options)

    def observe_columns(spec, **options):
        columns.append(options)
        return native_columns(spec, **options)

    if legacy:
        monkeypatch.setattr("openui_streamlit._components.FLEX_OPTIONS", {})
    monkeypatch.setattr(st, "container", observe_container)
    monkeypatch.setattr(st, "columns", observe_columns)
    app = _app("""
from openui_streamlit import render
render('root = Stack([TextContent("Oakland"), TextContent("Portland")], '
       '"row", "l", "center", "end", true)', key="row")
""").run()
    assert not app.exception and not app.error
    assert [item.value for item in app.markdown] == ["Oakland", "Portland"]
    if legacy or "horizontal" not in FLEX_OPTIONS:
        assert len(app.get("column")) == 2
        assert columns == [dict(gap="medium", vertical_alignment="center")]
    else:
        expected = dict(
            horizontal=True, horizontal_alignment="right", vertical_alignment="center", gap="medium"
        )
        if "wrap" in FLEX_OPTIONS:
            expected["wrap"] = True
        assert layouts == [expected]


def test_bound_widgets_follow_set_and_reset_with_stable_keys():
    app = _app("""
import streamlit as st
from openui_streamlit import render

st.session_state.runtime = render(st.session_state.source, key="bindings")
""")
    app.session_state.source = """
$note = "default"
root = Stack([late, note, note, set, reset])
note = Input("note", "Write here", "text", null, $note)
set = Button("Set", @Set($note, "changed"))
reset = Button("Reset", @Reset($note))
"""
    app.run()
    assert not app.exception
    assert len(app.text_input) == 2
    keys = [widget.key for widget in app.text_input]
    assert len(set(keys)) == 2
    app.button[0].click().run()
    assert [widget.value for widget in app.text_input] == ["changed", "changed"]
    app.session_state.source += '\nlate = TextContent("New sibling")'
    app.run()
    assert [widget.key for widget in app.text_input] == keys
    assert [widget.value for widget in app.text_input] == ["changed", "changed"]
    app.button[1].click().run()
    assert [widget.key for widget in app.text_input] == keys
    assert [widget.value for widget in app.text_input] == ["default", "default"]
    assert app.session_state.runtime.state == {"$note": "default"}


def test_keyed_panel_fallbacks_keep_selection_and_input_as_siblings_arrive(monkeypatch):
    from openui_streamlit import _components

    monkeypatch.setattr(_components, "STATEFUL_TABS", False)
    monkeypatch.setattr(_components, "STATEFUL_EXPANDER", False)
    app = _app("""
import streamlit as st
from openui_streamlit import render, stream

source = st.session_state.source
if st.session_state.get("restream"):
    stream(source.splitlines(keepends=True), key="panels")
else:
    render(source, key="panels")
""")
    app.session_state.source = """
root = Stack([intro, tabs, accordion])
tabs = Tabs([lateTab, first, second])
first = TabItem("first", "First tab", [TextContent("First panel")])
second = TabItem("second", "Second tab", [Input("note", "Type a note")])
accordion = Accordion([lateAccordion, details])
details = AccordionItem("details", "Existing details", [TextContent("Visible details")])
"""
    app.run()
    navigation = app.radio[0]
    assert navigation.options == ["First tab", "Second tab"]
    navigation.set_value("Second tab").run()
    note = app.text_input[0]
    note.set_value("Keep my note").run()
    app.toggle[0].set_value(True).run()

    app.session_state.source += """
intro = TextContent("Late sibling")
lateTab = TabItem("late", "Late tab", [TextContent("Late panel")])
lateAccordion = AccordionItem("late", "Late details", [TextContent("New details")])
"""
    app.session_state.restream = True
    app.run()
    assert not app.exception
    assert app.radio[0].options == ["Late tab", "First tab", "Second tab"]
    assert app.text_input[0].key == note.key
    assert app.text_input[0].value == "Keep my note"
    assert [toggle.value for toggle in app.toggle] == [False, True]
    assert [text.value for text in app.markdown] == ["Late sibling", "Visible details"]

    app.session_state.restream = False
    app.session_state.source = app.session_state.source.replace(
        "tabs = Tabs([lateTab, first, second])",
        'tabs = Tabs([TabItem("inline", "Inline tab", []), lateTab, first, second])',
    ).replace(
        'second = TabItem("second", "Second tab", [Input("note", "Type a note")])',
        'second = TabItem("second", "Renamed tab", [Input("note", "Type a note")])',
    )
    app.run()
    assert app.radio[0].value == "Renamed tab"
    assert app.text_input[0].value == "Keep my note"


def test_carousel_child_keys_survive_a_late_slide():
    app = _app("""
import streamlit as st
from openui_streamlit import render

render(st.session_state.source, key="carousel")
""")
    app.session_state.source = """
root = Carousel([late, slide, slide])
slide = [Buttons([choice])]
choice = Button("Keep going")
"""
    app.run()
    assert not app.exception and not app.error
    if not STATEFUL_TABS:
        app.radio[0].set_value("Page 2").run()
    keys = [button.key for button in app.button]
    assert len(set(keys)) == (2 if STATEFUL_TABS else 1)
    app.session_state.source += '\nlate = [TextContent("New slide")]'
    app.run()
    assert not app.exception and not app.error
    if STATEFUL_TABS:
        assert len(app.tabs) == 3
    else:
        assert app.radio[0].value == "Page 3"
    assert [button.key for button in app.button] == keys


def test_range_slider_edits_and_resets_bound_values():
    app = _app("""
import streamlit as st
from openui_streamlit import render

st.session_state.runtime = render('''
$window = [2, 7]
root = Stack([slider, reset])
slider = Slider("window", "discrete", 0, 10, 1, null, "Window", null, $window)
reset = Button("Reset", @Reset($window))
''', key="slider")
""").run()
    assert not app.exception and not app.error
    assert app.slider[0].value == (2, 7)
    app.slider[0].set_value((3.0, 8.0)).run()
    assert not app.exception
    assert app.session_state.runtime.state == {"$window": [3, 8]}
    app.button[0].click().run()
    assert not app.exception
    assert app.slider[0].value == (2, 7)
    assert app.session_state.runtime.state == {"$window": [2, 7]}


def test_query_errors_can_retry():
    app = _app("""
import streamlit as st
from openui_streamlit import render

st.session_state.setdefault("attempts", 0)
async def fetch():
    st.session_state.attempts += 1
    if st.session_state.attempts == 1:
        raise RuntimeError("Offline")
    return {"value": "Available"}

st.session_state.runtime = render('''
root = TextContent(data.value)
data = Query("fetch", {}, {value: "Waiting"})
''', key="query", tools={"fetch": fetch})
""").run()
    assert not app.exception
    assert app.error[0].value == "Offline"
    assert app.markdown[0].value == "Waiting"
    assert app.session_state.runtime.tool_statuses() == {"data": "error"}
    retry = app.button[0]
    assert retry.label == "Retry data"
    retry.click().run()
    assert not app.error
    assert app.markdown[0].value == "Available"
    assert app.session_state.runtime.tool_statuses() == {"data": "success"}
    app.run()
    assert app.session_state.attempts == 2


def test_query_refresh_uses_deadline_across_script_runs(monkeypatch):
    from openui_streamlit.lang import tools

    clock = [1000.0]
    monkeypatch.setattr(tools, "monotonic", lambda: clock[0])
    app = _app("""
import streamlit as st
from openui_streamlit import render

st.session_state.setdefault("attempts", 0)
async def fetch():
    st.session_state.attempts += 1
    return {"value": "" + str(st.session_state.attempts)}

render('''
root = TextContent(data.value)
data = Query("fetch", {}, {value: "Waiting"}, 5)
''', key="timer", tools={"fetch": fetch})
""").run()
    assert not app.exception
    assert app.markdown[0].value == "1"
    clock[0] += 4
    app.run()
    assert app.markdown[0].value == "1"
    clock[0] += 1
    app.run()
    assert app.markdown[0].value == "2"


def test_library_maps_all_components_and_renders_data_views():
    assert library_spec().components.keys() <= RENDERERS.keys()
    app = _app("""
from openui_streamlit import render

render('''
root = Stack([tabs, accordion, grid, edit, modal])
tabs = Tabs([TabItem("volume", "Volume", [bar, line, area, horizontal, scatter]),
             TabItem("mix", "Mix", [radar, pie, radial, stacked])])
accordion = Accordion([AccordionItem("notes", "Notes", [TextContent("Coverage")])])
bars = Series("Requests", [2, 5, 6])
labels = ["Tuesday", "Monday", "Friday"]
bar = BarChart(labels, [bars], "grouped")
line = LineChart(labels, [bars], "step")
area = AreaChart(["A", "B", "C"], [bars])
horizontal = HorizontalBarChart(labels, [bars], "stacked")
radar = RadarChart(labels, [bars])
pie = PieChart(labels, [2, 5, 6], "donut", "semiCircular")
radial = RadialChart(labels, [2, 5, 6])
stacked = SingleStackedBarChart(labels, [2, 5, 6])
scatter = ScatterChart([ScatterSeries("Events", [Point(1, 2, 5), Point(2, 3)])])
grid = Table([Col("Weekday", labels), Col("Count", [2, 5, 6], "number")])
edit = EditableTable("events", [{type: "number", key: "amount", header: "Count"}],
    [{id: "one", values: [2]}])
modal = Modal("More", true, [TextContent("Details")])
''', key="data")
""").run()
    assert not app.exception
    assert not app.error
    assert len(app.dataframe) == 2
    charts = app.get("arrow_vega_lite_chart") or app.get("vega_lite_chart")
    if STATEFUL_TABS:
        assert len(charts) == 9
        assert [tab.label for tab in app.tabs] == ["Volume", "Mix"]
    else:
        assert len(charts) == 5
        assert app.radio[0].options == ["Volume", "Mix"]
    if STATEFUL_EXPANDER:
        assert app.expander[0].label == "Notes"
    else:
        assert app.toggle[0].label == "Notes"
    assert any(markdown.value == "Details" for markdown in app.markdown)


def test_dependent_query_recovers_after_retry_and_refreshes_after_its_parent(monkeypatch):
    from streamlit.delta_generator import DeltaGenerator

    from openui_streamlit import _render
    from openui_streamlit.lang import tools

    clock = [100.0]
    monkeypatch.setattr(tools, "monotonic", lambda: clock[0])
    loading = []
    previews = []
    info = DeltaGenerator.info
    draw = _render._draw

    def observe(slot, body, **options):
        if body.startswith("Loading "):
            loading.append(body)
        return info(slot, body, **options)

    def observe_preview(slot, context, frame, *, preview=False):
        if preview:
            previews.append((frame.root.props["text"], context.runtime.tool_statuses()))
        return draw(slot, context, frame, preview=preview)

    monkeypatch.setattr(DeltaGenerator, "info", observe)
    monkeypatch.setattr(_render, "_draw", observe_preview)
    app = _app("""
import streamlit as st
from openui_streamlit import render

st.session_state.setdefault("calls", [])
async def shipment_count():
    calls = st.session_state.calls
    calls.append("parent")
    if calls.count("parent") in {1, 3}:
        raise ValueError("Warehouse unavailable")
    return {"count": calls.count("parent")}

async def label(count):
    st.session_state.calls.append(("child", count))
    return {"text": "Shipments: " + str(count)}

render('''
root = TextContent(summary.text)
summary = Query("label", {count: inventory.count}, {text: "Waiting for inventory"})
inventory = Query("shipment_count", {}, {count: 0}, 5)
''', key="dependent", tools={"shipment_count": shipment_count, "label": label})
""")
    app.run()
    assert not app.exception
    assert app.error[0].value == "Warehouse unavailable"
    assert app.markdown[0].value == "Waiting for inventory"
    assert app.session_state.calls == ["parent"]
    assert "Loading summary, inventory…" in loading
    app.button[0].click().run()
    assert not app.error
    assert app.markdown[0].value == "Shipments: 2"
    assert app.session_state.calls == ["parent", "parent", ("child", 2)]
    clock[0] += 5
    app.run()
    assert app.error[0].value == "Warehouse unavailable"
    assert app.markdown[0].value == "Shipments: 2"
    assert app.session_state.calls == ["parent", "parent", ("child", 2), "parent"]
    assert ("Shipments: 2", {"summary": "success", "inventory": "refetching"}) in previews
    app.button[0].click().run()
    assert not app.error
    assert app.markdown[0].value == "Shipments: 4"
    assert app.session_state.calls == [
        "parent",
        "parent",
        ("child", 2),
        "parent",
        "parent",
        ("child", 4),
    ]


def test_reactive_query_interval_mounts_and_clears_the_refresh_fragment(monkeypatch):
    from openui_streamlit.lang import tools

    clock = [100.0]
    fragments = []
    fragment = st.fragment
    monkeypatch.setattr(tools, "monotonic", lambda: clock[0])

    def observe_fragment(*, run_every):
        fragments.append(run_every)
        return fragment(run_every=run_every)

    monkeypatch.setattr(st, "fragment", observe_fragment)
    app = _app("""
import streamlit as st
from openui_streamlit import render

st.session_state.setdefault("calls", [])
async def report():
    st.session_state.calls.append("report")
    return "Latest report"

st.session_state.runtime = render('''
root = Stack([TextContent(result), Button("Enable", @Set($interval, 5)),
    Button("Disable", @Set($interval, 0))])
$interval = 0
result = Query("report", {}, "Waiting for report", $interval)
''', key="interval", tools={"report": report})
""").run()
    assert not app.exception
    assert fragments == []
    runtime = app.session_state.runtime
    assert runtime.query_refresh_in() is None

    app.button[0].click().run()
    assert not app.exception
    assert runtime.query_refresh_in() == 5
    assert fragments == [5]

    clock[0] += 1
    app.button[1].click().run()
    assert not app.exception
    assert runtime.query_refresh_in() is None
    assert fragments == [5]
    assert app.session_state.calls == ["report"]
    assert app.markdown[0].value == "Latest report"


def test_assignment_binding_transforms_only_edits_from_its_own_widget():
    app = _app("""
import streamlit as st
from openui_streamlit import render

st.session_state.runtime = render('''
root = Stack([TextContent("City=" + $city), formatted, plain])
$city = "London"
formatted = Input("city", null, null, null, $city = "zip:" + $value)
plain = Input("plain", null, null, null, $city)
''', key="city")
""").run()
    assert not app.exception
    keys = [widget.key for widget in app.text_input]
    assert [widget.value for widget in app.text_input] == ["London", "London"]

    app.text_input[0].set_value("Berlin").run()
    assert not app.exception
    assert app.session_state.runtime.state["$city"] == "zip:Berlin"
    assert app.markdown[0].value == "City=zip:Berlin"
    assert [widget.value for widget in app.text_input] == ["zip:Berlin", "zip:Berlin"]

    app.text_input[1].set_value("Oslo").run()
    assert not app.exception
    assert app.session_state.runtime.state["$city"] == "Oslo"
    assert app.markdown[0].value == "City=Oslo"
    assert [widget.value for widget in app.text_input] == ["Oslo", "Oslo"]
    assert [widget.key for widget in app.text_input] == keys


def test_secondary_form_actions_validate_writes_and_allow_local_cancel():
    app = _app("""
import streamlit as st
from openui_streamlit import render

events = st.session_state.setdefault("events", [])
calls = st.session_state.setdefault("calls", [])

async def save(name):
    calls.append(name)

st.session_state.view = render('''
root = Form("contact", Buttons([write, send, reset]), [FormControl("Name", field)])
$name = ""
$dirty = true
field = Input("name", null, "text", {required: true}, $name)
write = Button("Save", @Run(store), "secondary")
send = Button("Send", @ToAssistant("send"), "secondary")
reset = Button("Cancel", @Set($dirty, false), "secondary")
store = Mutation("save", {name: $name})
''', key="contact", tools={"save": save}, on_action=events.append)
""").run()
    for index in (0, 1, 2):
        app.button[index].click().run()
        assert not app.exception and app.error
    assert app.session_state.events == []
    assert app.session_state.calls == []
    assert app.session_state.view.state["$dirty"] is False
    app.text_input[0].set_value("Ada").run()
    app.button[0].click().run()
    app.button[1].click().run()
    assert not app.exception and not app.error
    assert app.session_state.calls == ["Ada"]
    assert [event["humanFriendlyMessage"] for event in app.session_state.events] == ["send"]


def test_boolean_replacement_draws_before_stream_finishes(monkeypatch):
    from threading import Event

    visible = Event()
    draw = st.text

    def observe(value, **kwargs):
        result = draw(value, **kwargs)
        if value == "true":
            visible.set()
        return result

    monkeypatch.setattr(st, "text", observe)
    app = _app(r"""
import streamlit as st
from openui_streamlit import stream

def chunks():
    yield 'root = Stack([x])\nx = 1'
    yield '\nx = true'
    assert st.session_state.visible.wait(timeout=3)

stream(chunks(), key="typed")
""")
    app.session_state.visible = visible
    app.run()
    assert not app.exception
    assert [item.value for item in app.text] == ["true"]


def test_registered_action_rejects_legacy_objects_and_aliased_invalid_calls():
    app = _app(r"""
import streamlit as st
from openui_streamlit import Library, render

library = Library()
library.action("Share", params={
    "type":"object", "required":["title"],
    "properties":{"title":{"type":"string"}, "mode":{"type":"string","default":"a"}}
})
events = st.session_state.setdefault("events", [])
render('''
root = Stack([Button("Bad", @Share(1)), Button("Object", {type:"Share",params:{title:1}}),
              Button("Alias", a), Button("Good", @Share("Hello")), Button("Send")])
a = b
b = @NoSuch(3)
''', library=library, key="share", on_action=events.append)
""").run()
    for index in range(3):
        app.button[index].click().run()
        assert not app.exception and app.session_state.events == []
    app.button[3].click().run()
    app.button[4].click().run()
    share, send = app.session_state.events
    assert share["type"] == "Share" and share["params"] == {"title": "Hello", "mode": "a"}
    assert send["humanFriendlyMessage"] == "Send"


def test_page_event_includes_bound_and_unbound_named_fields():
    app = _app(r"""
import streamlit as st
from openui_streamlit import render

events = st.session_state.setdefault("events", [])
render('''root = Stack([Input("alias",null,null,null,$name),Input("note"),Button("Go")])
$name = "before"''', key="page", on_action=events.append)
""").run()
    app.text_input[0].set_value("after").run()
    app.text_input[1].set_value("hello").run()
    app.button[0].click().run()
    (event,) = app.session_state.events
    assert "formName" not in event
    assert event["formState"] == {
        "$name": "after",
        "alias": {"componentType": "input", "value": "after"},
        "note": {"componentType": "input", "value": "hello"},
    }


def test_incompatible_message_shape_uses_native_placeholder(monkeypatch):
    from openui_streamlit import _streamlit_messages

    monkeypatch.setattr(_streamlit_messages, "ForwardMsg", object)
    app = _app(_CUSTOM_RENDER_APP)
    app.session_state.issues = []
    app.session_state.source = 'root = Stack([Custom("broken"),TextContent("sibling")])'
    app.run()
    assert not app.exception
    assert [item.value for item in app.markdown] == ["sibling"]
    assert [item.code for item in app.session_state.issues] == ["render-error"]


def test_full_preview_clears_the_previous_row_before_drawing_a_shorter_one(monkeypatch):
    from streamlit.runtime.forward_msg_queue import ForwardMsgQueue

    updates = []
    enqueue = ForwardMsgQueue.enqueue

    def observe(queue, message):
        if message.delta.HasField("new_element"):
            element = message.delta.new_element
            updates.append(
                (
                    tuple(message.metadata.delta_path),
                    element.WhichOneof("type"),
                    element.markdown.body,
                )
            )
        return enqueue(queue, message)

    monkeypatch.setattr(ForwardMsgQueue, "enqueue", observe)
    monkeypatch.setattr("openui_streamlit._render._PREVIEW_INTERVAL", 0)
    app = _app(r"""
from openui_streamlit import stream

stream(['root = Stack([TextContent("Prior"),TextContent("Obsolete"),Button("Old")], "row")\n',
        'root = Stack([TextContent("Current")], "row")\n'], key="rows")
""").run()
    assert not app.exception
    old = next(i for i, (_, _, text) in enumerate(updates) if text == "Obsolete")
    current = next(i for i, (_, _, text) in enumerate(updates) if text == "Current")
    old_path = updates[old][0]
    assert any(
        kind == "empty" and old_path[: len(path)] == path
        for path, kind, _ in updates[old + 1 : current]
    )
    assert [item.value for item in app.markdown] == ["Current"]
    assert not app.button
