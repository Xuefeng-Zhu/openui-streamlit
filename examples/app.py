"""Run with `streamlit run examples/app.py`."""

import json
from pathlib import Path
from time import sleep
from typing import TypedDict

import streamlit as st

from openui_streamlit import chat, prompt, render, stream

RECORDINGS = {
    "Model replay · Shipment hubs": "replays/nebius-shipments.replay.json",
    "Sample replay · Fulfillment and handoff": "fulfillment.replay.json",
}

LIVE_PROMPTS = {
    "dashboard": "Build a compact fulfillment dashboard. Put a bar chart and a table directly "
    "in the root Stack. Show three hubs' sample order volumes in both: Oakland 512, Reno 428, "
    "and Portland 344. Use those values directly.",
    "form": "Build a handoff form with a required note of at least 10 characters, an optional "
    "email validated as email, and a button that sends the handoff details to the assistant "
    'without calling a tool. The email field can use Input("email", "name@example.com", "email", '
    "{email: true}).",
    "query": "Use the load_shipments tool to build a query-backed list of hubs. Let me choose all, "
    "coastal or inland, and show the result as a table with Hub, Shipments, and On-time columns "
    "using the query rows.",
}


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
        with st.sidebar.expander("Example prompts"):
            for question in LIVE_PROMPTS.values():
                st.text(question)
        chat(key="fulfillment", tools=TOOLS)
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
