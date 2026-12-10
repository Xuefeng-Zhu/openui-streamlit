"""Run with `streamlit run examples/app.py`."""

import json
import os
from pathlib import Path
from time import sleep

import streamlit as st

from openui_streamlit import render, stream

RECORDING = Path(__file__).with_name("fulfillment.replay.json")
BASE_URL = "https://api.tokenfactory.nebius.com/v1/"
MODEL = "Qwen/Qwen3-30B-A3B-Instruct-2507"

HUBS = [
    {"region": "coastal", "name": "Oakland", "orders": 512, "onTime": "98.1%"},
    {"region": "inland", "name": "Reno", "orders": 428, "onTime": "97.2%"},
    {"region": "coastal", "name": "Portland", "orders": 344, "onTime": "96.6%"},
]


def replay():
    for frame in json.loads(RECORDING.read_text(encoding="utf-8"))["frames"]:
        sleep(frame["pause"])
        yield frame["delta"]


def load_shipments(region: str) -> dict:
    """Return hub shipment volumes for the selected region."""
    rows = [row for row in HUBS if region == "all" or row["region"] == region]
    return {"rows": rows, "count": len(rows), "shipped": sum(row["orders"] for row in rows)}


async def save_handoff(region: str, note: str) -> dict:
    """Record the handoff in the current Streamlit session."""
    st.session_state.handoffs.append({"region": region, "note": note})
    return {"saved": True}


def on_action(event):
    if event["type"] == "continue_conversation":
        st.session_state.turns.append(event["humanFriendlyMessage"])


def live_stub():
    st.info("Live LLM mode is planned for Phase 2.")
    st.write("OpenAI-compatible endpoint", os.getenv("OPENUI_BASE_URL") or BASE_URL)
    st.write("Model", os.getenv("OPENUI_MODEL") or MODEL)
    st.caption("Live mode will use OPENUI_API_KEY for authentication.")


def main():
    st.set_page_config(page_title="OpenUI Streamlit · Fulfillment", layout="wide")
    st.title("Fulfillment dashboard")
    mode = st.sidebar.radio("Response source", ["Replay (offline)", "Live LLM (Phase 2)"])
    if mode == "Live LLM (Phase 2)":
        live_stub()
        return

    st.sidebar.caption("Replay a saved OpenUI response with sample shipment data.")
    replay_clicked = st.sidebar.button("Replay response")
    st.session_state.setdefault("handoffs", [])
    st.session_state.setdefault("turns", [])
    tools = {"load_shipments": load_shipments, "save_handoff": save_handoff}
    if replay_clicked or "replay_runtime" not in st.session_state:
        st.session_state.replay_runtime = stream(
            replay(),
            key="fulfillment",
            tools=tools,
            on_action=on_action,
        )
    else:
        render(st.session_state.replay_runtime, key="fulfillment", tools=tools, on_action=on_action)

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
