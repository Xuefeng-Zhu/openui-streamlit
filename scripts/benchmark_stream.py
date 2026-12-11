"""Time a 200-line OpenUI stream and a retained Streamlit rerun with AppTest."""

import argparse
from statistics import mean, median
from time import perf_counter
from unittest.mock import patch

import streamlit
from streamlit.testing.v1 import AppTest

from openui_streamlit import _render

LINES = 200
APP = """
import streamlit as st
from openui_streamlit import render, stream
from time import sleep

def chunks():
    for chunk in st.session_state.chunks:
        if st.session_state.delay:
            sleep(st.session_state.delay)
        yield chunk

if "runtime" not in st.session_state:
    st.session_state.runtime = stream(chunks(), key="bench")
else:
    render(st.session_state.runtime, key="bench")
"""


def exercise(delay: float) -> tuple[float, int, float, float]:
    chunks = [
        "root = Stack([" + ", ".join(f"item{i}" for i in range(1, LINES)) + "])\n",
        *(f'item{i} = TextContent("Shipment update {i}")\n' for i in range(1, LINES)),
    ]
    app = AppTest.from_string(APP, default_timeout=60)
    app.session_state.chunks = chunks
    app.session_state.delay = delay
    costs: list[float] = []
    draw = _render._draw

    def time_draw(*args, **kwargs):
        start = perf_counter()
        draw(*args, **kwargs)
        if kwargs.get("preview", False):
            costs.append(perf_counter() - start)

    with patch.object(_render, "_draw", time_draw):
        start = perf_counter()
        app.run()
        stream_seconds = perf_counter() - start
    assert not app.exception and not app.error and len(app.markdown) == LINES - 1
    start = perf_counter()
    app.run()
    rerun_seconds = perf_counter() - start
    assert not app.exception and len(app.markdown) == LINES - 1
    return stream_seconds, len(costs), mean(costs), rerun_seconds


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--delay", type=float, default=0, help="Seconds between input deltas")
    options = parser.parse_args()
    if options.runs < 1:
        parser.error("--runs must be positive")
    if options.delay < 0:
        parser.error("--delay must be non-negative")
    runs = [exercise(options.delay) for _ in range(options.runs)]
    stream_seconds, frames, draw_cost, rerun_cost = map(median, zip(*runs, strict=True))
    print(
        f"Streamlit {streamlit.__version__}, {LINES} lines, {options.delay:g} s input delay, "
        f"median of {options.runs} runs"
    )
    print(
        f"{frames:g} preview frames in {stream_seconds:.3f} s ({frames / stream_seconds:.1f} FPS)"
    )
    print(f"Mean preview draw {draw_cost * 1000:.1f} ms, retained rerun {rerun_cost * 1000:.1f} ms")


if __name__ == "__main__":
    main()
