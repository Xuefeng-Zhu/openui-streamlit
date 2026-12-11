import streamlit as st

from openui_streamlit import render, stream

st.session_state.setdefault("late", False)
st.session_state.runs = st.session_state.get("runs", 0) + 1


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
if st.session_state.late and not st.session_state.get("restreamed"):
    runtime = stream(source.splitlines(keepends=True), key="navigation")
    st.session_state.restreamed = True
else:
    runtime = render(source, key="navigation")
values = runtime.form_values().get("items", {}).get("items")
if values:
    st.text(f"Saved item: {values[0]['values'][0]}")
st.caption(f"Dialog state {'open' if runtime.state['$dialogOpen'] else 'closed'}")
st.caption(f"Navigation run {st.session_state.runs}")
