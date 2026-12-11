"""Run with `streamlit run examples/app.py`."""

import json
import os
from asyncio import sleep as async_sleep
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
    "Mistral GLM Flash · Shipment hubs": "replays/mistral-glm-flash-shipments.replay.json",
    "Nebius · Shipment hubs": "replays/nebius-shipments.replay.json",
    "Sample replay · Fulfillment and handoff": "fulfillment.replay.json",
}

LIVE_PROMPTS = {
    "dashboard": "Build a compact fulfillment dashboard. Start with "
    "root = Stack([kpis, chart, table, handoff, actions]). Define kpis first as "
    'Stack([Card([MetricIndicatorInline("1,284", "Shipped")]), '
    'Card([MetricIndicatorInline("97.4%", "On time")]), '
    'Card([MetricIndicatorInline("42", "Backlog")])], "row"). '
    "Define chart next as a 200px grouped BarChart with inline labels and series. "
    'Define handoff as a draft Form with a single three-row TextArea labeled "Draft handoff note" '
    'and empty Buttons([]). Define actions as Buttons with one button named "Show the Reno shift '
    'checklist" using @ToAssistant("Show the Reno shift checklist", {items: ["07:30 Capacity", '
    '"07:45 Manifest", "08:00 Carrier"]}). Define table last so the chart appears earlier in the '
    "stream. Both chart and table use Oakland 512, Reno 428, and Portland 344.",
    "form": "Build a shift handoff form with exactly two controls and one submit button. Use "
    'FormControl("Handoff note", TextArea("note", "What should the next shift know?", 3, '
    '{required: true, minLength: 10})) and FormControl("Email (optional)", '
    'Input("email", "name@example.com", "email", {email: true})). The validation rules belong '
    'to TextArea and Input. Label the button "Send handoff" and use '
    '@ToAssistant("Show a Handoff received confirmation with the submitted note from the action '
    'context."), with no tool calls. Use root = Stack([heading, form]) with only those two children.',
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


async def demo_shipments(region: str) -> Shipments:
    """Return hub shipment volumes. Region is all, coastal or inland."""
    await async_sleep(0.35)
    if st.session_state.pop("fail_next_shipment_query", False):
        raise RuntimeError("Simulated shipment service outage")
    return load_shipments(region)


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
    mode = st.sidebar.radio(
        "Response source",
        ["Replay (offline)", "Live LLM"],
        index=int(st.query_params.get("source") == "live"),
    )
    example = st.sidebar.radio("Example", ["Fulfillment", "Custom component", "Diagnostics"])
    if example == "Custom component":
        from custom_component import main as custom_component

        custom_component()
        return
    if example == "Diagnostics":
        st.title("Shipment diagnostics")
        render(
            "root = Stack([heading, report])\n"
            'heading = InlineHeader("Shipment summary", "December 11")\n'
            "broken = @\n"
            'report = TextContent("Oakland shipped 512 orders.")',
            key="demo-diagnostics",
            debug=True,
        )
        return

    st.title("Fulfillment dashboard")
    st.session_state.setdefault("handoffs", [])
    tools = {**TOOLS, "load_shipments": demo_shipments}
    with st.sidebar.expander("System prompt"):
        st.code(prompt(tools=tools), language=None)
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
        with st.sidebar.expander("Demo controls"):
            if st.button("Fail next shipment query"):
                st.session_state.fail_next_shipment_query = True
            if st.session_state.get("fail_next_shipment_query"):
                st.caption("The next shipment request will fail once.")
        chat(key="fulfillment", llm=llm, tools=tools)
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
            tools=tools,
            on_action=on_action,
        )
    else:
        render(runtimes[key], key=key, tools=tools, on_action=on_action)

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
