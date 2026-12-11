"""Time a 200-line OpenUI stream and a retained Streamlit rerun with AppTest."""

import argparse
from collections import Counter
from contextlib import ExitStack
from statistics import mean, median
from time import perf_counter
from unittest.mock import patch

import streamlit
from streamlit.runtime.forward_msg_queue import ForwardMsgQueue
from streamlit.testing.v1 import AppTest

from openui_streamlit import _render
from openui_streamlit.lang import parser as lang_parser

LINES = 200
CHART_TYPES = ("vega_lite_chart", "arrow_vega_lite_chart")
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
    draw = _render._draw_stream_preview

    def time_draw(*args, **kwargs):
        start = perf_counter()
        result = draw(*args, **kwargs)
        costs.append(perf_counter() - start)
        return result

    with patch.object(_render, "_draw_stream_preview", time_draw):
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
    parser.add_argument(
        "--late-caption", action="store_true", help="Profile a fixed chart and caption"
    )
    parser.add_argument(
        "--nested-card", action="store_true", help="Profile the chart and caption inside a Card"
    )
    options = parser.parse_args()
    if options.runs < 1:
        parser.error("--runs must be positive")
    if options.delay < 0:
        parser.error("--delay must be non-negative")
    if options.late_caption or options.nested_card:
        for _ in range(options.runs):
            profile_caption(options.delay, nested=options.nested_card)
        return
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


def profile_caption(delay: float = 0, *, nested: bool = False) -> None:
    names = [f"item{i}" for i in range(LINES - (4 if nested else 3))]
    children = ", ".join(["chart", *names, "caption"])
    layout = (
        ["root = Stack([card])", f"card = Card([{children}])"]
        if nested
        else [f"root = Stack([{children}])"]
    )
    prefix = "\n".join(
        [
            *layout,
            'chart = BarChart(["Mon", "Tue"], [Series("Tickets", [2, 5])])',
            *(f'{name} = TextContent("Shipment update {name}")' for name in names),
            'caption = TextContent("Shipment',
        ]
    )
    chunks = [prefix, " totals", " for", " the", " week", '")\n']
    results = []
    for retain in (False, True):
        app = AppTest.from_string(APP, default_timeout=60)
        app.session_state.chunks = chunks
        app.session_state.delay = delay
        times, deltas = Counter(), Counter()
        enqueue = ForwardMsgQueue.enqueue

        def measure(owner, name):
            operation = getattr(owner, name)

            def timed(*args, **kwargs):
                start = perf_counter()
                result = operation(*args, **kwargs)
                times[name] += perf_counter() - start
                return result

            return patch.object(owner, name, timed)

        def observe(queue, message):
            if message.delta.HasField("new_element"):
                deltas[message.delta.new_element.WhichOneof("type")] += 1
            return enqueue(queue, message)

        with ExitStack() as stack:
            stack.enter_context(measure(lang_parser, "prepare"))
            stack.enter_context(measure(lang_parser._Compiler, "compile"))
            stack.enter_context(measure(_render, "_draw_stream_preview"))
            stack.enter_context(patch.object(ForwardMsgQueue, "enqueue", observe))
            # Give both runs the same preview frames regardless of draw cost.
            stack.enter_context(patch.object(_render, "_PREVIEW_INTERVAL", 0))
            if not retain:
                stack.enter_context(patch.object(_render, "_preview_border", return_value=None))
            app.run()
        assert not app.exception and not app.error
        assert len(app.markdown) == len(names) + 1
        assert app.markdown[-1].value == "Shipment totals for the week"
        assert sum(len(app.get(kind)) for kind in CHART_TYPES) == 1
        charts = sum(deltas[kind] for kind in CHART_TYPES)
        results.append((app.session_state.runtime.frame, charts))
        print(
            f"{'Retained' if retain else 'Full redraw'}: prepare {times['prepare'] * 1000:.1f} ms, "
            f"compile {times['compile'] * 1000:.1f} ms, "
            f"preview draw {times['_draw_stream_preview'] * 1000:.1f} ms, "
            f"{deltas.total()} native elements, {charts} chart emissions"
        )
    assert results[0][0] == results[1][0]
    assert results[1][1] < results[0][1]


if __name__ == "__main__":
    main()
