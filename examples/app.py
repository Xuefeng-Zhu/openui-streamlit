"""Run with `streamlit run examples/app.py`."""

import json
import os
from collections import ChainMap
from collections.abc import Mapping
from pathlib import Path
from time import sleep
from typing import TypedDict

import streamlit as st

from openui_streamlit import LLM, chat, prompt, render, stream

DEMO_BASE_URL = "https://api.mistral.ai/v1"
DEMO_MODEL = "zai-glm-5-3-flash"

RECORDINGS = {
    "Model replay · Shipment hubs": "replays/nebius-shipments.replay.json",
    "Sample replay · Fulfillment and handoff": "fulfillment.replay.json",
}

LIVE_PROMPTS = {
    "dashboard": "Build a compact fulfillment dashboard. The root Stack should reference these "
    'sections in this order: Stack([Card([MetricIndicatorInline("1,284", "Shipped")]), '
    'Card([MetricIndicatorInline("97.4%", "On time")]), '
    'Card([MetricIndicatorInline("42", "Backlog")])], "row"), '
    "a 200px grouped BarChart and then a table. Both the chart and table show hub order volumes "
    "using direct values: Oakland 512, Reno 428, Portland 344. Define these sections in that "
    "order so they can render as they stream. Then add a draft handoff Form with a single "
    'three-row TextArea labeled "Draft handoff note" and empty Buttons([]). Finish with a button named '
    '"Show the Reno shift checklist" using @ToAssistant("Show the Reno shift checklist"). '
    "On follow-up, show 07:30 capacity, 07:45 manifest, and 08:00 carrier.",
    "form": "Build a shift handoff form with exactly two controls and one submit button. Use "
    'FormControl("Handoff note", TextArea("note", "What should the next shift know?", 3, '
    '{required: true, minLength: 10})) and FormControl("Email (optional)", '
    'Input("email", "name@example.com", "email", {email: true})). The validation rules belong '
    'to TextArea and Input. Label the button "Send handoff" and use @ToAssistant("Confirm receipt '
    'of the handoff"), with no tool calls. Use root = Stack([heading, form]) with only those '
    'two children. On follow-up, show a plain TextContent starting with "Handoff received" '
    "and include the submitted note.",
    "query": "Use load_shipments to build a query-backed list of hubs. Bind a standalone "
    'Select labeled "Region" to $region, initially "all", with All, Coastal and Inland options. '
    "Changing the selection should refetch automatically without a button. Show a TextContent "
    'with the query count in the form "Hubs: " + data.count, and a table with Hub, Shipments, '
    "and On-time columns using the query rows.",
}
EDIT_PROMPT = (
    "Change only the existing bar chart to a line chart using the same data and axes. "
    "Return only the updated chart statement."
)


class Hub(TypedDict):
    region: str
    name: str
    orders: int
    onTime: str


class Shipments(TypedDict):
    rows: list[Hub]
    count: int
    shipped: int


class SavedHandoff(TypedDict):
    saved: bool


HUBS: list[Hub] = [
    {"region": "coastal", "name": "Oakland", "orders": 512, "onTime": "98.1%"},
    {"region": "inland", "name": "Reno", "orders": 428, "onTime": "97.2%"},
    {"region": "coastal", "name": "Portland", "orders": 344, "onTime": "96.6%"},
]


def replay(recording):
    for frame in recording["frames"]:
        sleep(frame["pause"])
        yield frame["delta"]


def load_shipments(region: str) -> Shipments:
    """Return hub shipment volumes. Region is all, coastal or inland."""
    rows = [row for row in HUBS if region == "all" or row["region"] == region]
    return {"rows": rows, "count": len(rows), "shipped": sum(row["orders"] for row in rows)}


async def save_handoff(region: str, note: str) -> SavedHandoff:
    """Record the handoff in the current Streamlit session."""
    st.session_state.handoffs.append({"region": region, "note": note})
    return {"saved": True}


TOOLS = {"load_shipments": load_shipments, "save_handoff": save_handoff}


def live_llm(settings: Mapping[str, str]) -> LLM:
    base_url = settings.get("OPENUI_BASE_URL") or DEMO_BASE_URL
    model = settings.get("OPENUI_MODEL") or DEMO_MODEL
    glm_flash = base_url.rstrip("/") == DEMO_BASE_URL and model == DEMO_MODEL
    return LLM(
        base_url=base_url,
        model=model,
        api_key=settings.get("OPENUI_API_KEY"),
        max_tokens=8192,
        reasoning_effort="low" if glm_flash else None,
    )


def on_action(event):
    if event["type"] == "continue_conversation":
        st.session_state.turns.append(event["humanFriendlyMessage"])


def main():
    st.set_page_config(page_title="OpenUI Streamlit · Fulfillment", layout="wide")
    st.title("Fulfillment dashboard")
    mode = st.sidebar.radio("Response source", ["Replay (offline)", "Live LLM"])
    st.session_state.setdefault("handoffs", [])
    with st.sidebar.expander("System prompt"):
        st.code(prompt(tools=TOOLS), language=None)
    if mode == "Live LLM":
        try:
            secrets = dict(st.secrets)
        except FileNotFoundError:
            secrets = {}
        llm = live_llm(ChainMap(os.environ, secrets))
        st.sidebar.caption(f"Live model · {llm.model}")
        with st.sidebar.expander("Example prompts"):
            for question in LIVE_PROMPTS.values():
                st.text(question)
        chat(key="fulfillment", llm=llm, tools=TOOLS)
        return

    selected = st.sidebar.selectbox("Recording", list(RECORDINGS))
    filename = RECORDINGS[selected]
    path = Path(__file__).parent / filename
    recording = json.loads(path.read_text(encoding="utf-8"))
    if "model" in recording:
        st.sidebar.caption(f"Recorded model response · {recording['model']} · {recording['date']}")
    replay_clicked = st.sidebar.button("Replay response")
    st.session_state.setdefault("turns", [])
    runtimes = st.session_state.setdefault("replay_runtimes", {})
    key = f"fulfillment:{filename}"
    if replay_clicked or key not in runtimes:
        runtimes[key] = stream(
            replay(recording),
            key=key,
            tools=TOOLS,
            on_action=on_action,
        )
    else:
        render(runtimes[key], key=key, tools=TOOLS, on_action=on_action)

    if st.session_state.handoffs:
        with st.expander("Saved handoffs", expanded=True):
            for handoff in st.session_state.handoffs:
                st.text(f"{handoff['region'].title()} · {handoff['note']}")

    if message := st.chat_input("Add a follow-up"):
        st.session_state.turns.append(message)
    for turn in st.session_state.turns:
        with st.chat_message("user"):
            st.write(turn)


if __name__ == "__main__":
    main()
