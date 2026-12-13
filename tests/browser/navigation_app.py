from time import sleep

import streamlit as st

from openui_streamlit import render, stream


def row_chunks(conditional):
    if conditional:
        yield (
            'root = Stack([title, extra, act], "row")\n'
            'title = TextContent($closed ? "Closed" : "Open")\n'
            'extra = $closed ? null : TextContent("Obsolete")\n'
            'act = $closed ? null : Button("Old")\n'
        )
    else:
        yield 'root = Stack([TextContent("Prior"), TextContent("Obsolete"), Button("Old")], "row")\n'
    sleep(1.5)
    yield "$closed = true\n" if conditional else 'root = Stack([TextContent("Current")], "row")\n'
    sleep(2)


if "preview" in st.query_params:
    stream(row_chunks(st.query_params["preview"] == "conditional"), key="rows")
    st.caption("Producer finished")
    st.stop()


st.session_state.setdefault("late", False)
st.session_state.runs = st.session_state.get("runs", 0) + 1
events = st.session_state.setdefault("navigation_events", [])


def resolve():
    st.session_state.late = True


st.button("Resolve siblings", on_click=resolve)
source = """
root = Stack([intro, tabs, accordion, editor, image, guide, openDialog, dialog])
tabs = Tabs([lateTab, first, second])
first = TabItem("first", "First tab", [TextContent("First panel")])
second = TabItem("second", "Second tab", [Input("note", "Type a note")])
accordion = Accordion([lateAccordion, details])
details = AccordionItem("details", "Existing details", [TextContent("Visible details")])
editor = EditableTable("items", [{type: "text", key: "item", header: "Item"}],
    [{id: "one", values: ["Original"]}])
image = Image("Shipment loading bay", "http://127.0.0.1:1/loading-bay.svg")
guide = Button("Open shipment guide", @OpenUrl("http://127.0.0.1:1/guide"))
$dialogOpen = false
openDialog = Button("Open shipment details", @Set($dialogOpen, true))
dialog = Modal("Shipment details", $dialogOpen, [FormControl("Contact", Input("contact", "Name"))])
"""
if st.session_state.late:
    source += """
intro = TextContent("Late sibling")
lateTab = TabItem("late", "Late tab", [TextContent("Late panel")])
lateAccordion = AccordionItem("late", "Late details", [TextContent("New details")])
"""
options = {"key": "navigation", "on_action": events.append}
if st.session_state.late and not st.session_state.get("restreamed"):
    runtime = stream(source.splitlines(keepends=True), **options)
    st.session_state.restreamed = True
else:
    runtime = render(source, **options)
values = runtime.form_values().get("items", {}).get("items")
if values:
    st.text(f"Saved item: {values[0]['values'][0]}")
urls = [event["params"]["url"] for event in events if event["type"] == "open_url"]
st.caption(f"Guide events: {len(urls)}")
for url in urls:
    st.text(url)
st.caption(f"Dialog state {'open' if runtime.state['$dialogOpen'] else 'closed'}")
st.caption(f"Navigation run {st.session_state.runs}")


def start_timed_query():
    st.session_state.refresh_count = 0


async def inventory():
    st.session_state.refresh_count += 1
    return {"count": st.session_state.refresh_count}


async def summary(count):
    return {"text": f"Refresh count: {count}"}


render(
    """
root = Stack([xs, sm, md, lg, danger])
xs = Button("Delete", null, "secondary", "normal", "extra-small")
sm = Button("Delete", null, "secondary", "normal", "small")
md = Button("Delete", null, "secondary", "normal", "medium")
lg = Button("Delete", null, "secondary", "normal", "large")
danger = Button("Delete", @ToAssistant("Delete item"), "secondary", "destructive", "large")
""",
    key="button-styles",
    on_action=events.append,
)
deletes = sum(event.get("humanFriendlyMessage") == "Delete item" for event in events)
st.caption(f"Delete events: {deletes}")

st.button("Start timed query", on_click=start_timed_query)
if "refresh_count" in st.session_state:
    render(
        """
root = TextContent(status.text)
status = Query("summary", {count: stock.count}, {text: "Waiting for inventory"})
stock = Query("inventory", {}, {count: 0}, 0.5)
""",
        key="timed-query",
        tools={"inventory": inventory, "summary": summary},
    )
