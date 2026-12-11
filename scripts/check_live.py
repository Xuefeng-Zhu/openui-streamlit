"""Run the fulfillment example prompts against a live OpenAI-compatible endpoint."""

from __future__ import annotations

import argparse
import asyncio
import json
import runpy
from datetime import datetime, timezone
from pathlib import Path
from time import perf_counter
from typing import Any

from streamlit.testing.v1 import AppTest

from openui_streamlit import LLM, PythonTools, library_spec, prompt
from openui_streamlit.lang import Element, Runtime, StreamingParser

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "app.py"
APP = """
import runpy
import streamlit as st
from openui_streamlit import render

example = runpy.run_path(st.session_state.example)
st.session_state.handoffs = []
render(st.session_state.runtime, key="live-probe", tools=example["TOOLS"])
"""


def components(value: Any) -> set[str]:
    if isinstance(value, Element):
        return {value.type, *components(value.props)}
    if isinstance(value, dict):
        return components(list(value.values()))
    if isinstance(value, (tuple, list)):
        return set().union(*(components(item) for item in value))
    return set()


async def check(client: LLM, question: str, tools, dry: bool) -> tuple[dict, dict]:
    parser = StreamingParser(library_spec())
    runtime = Runtime(parser.library, tools=PythonTools(tools))
    frames = []
    started = previous = perf_counter()
    async for delta in client.stream(question, system_prompt=prompt(tools=tools)):
        now = perf_counter()
        frames.append({"delta": delta, "pause": round(min(now - previous, 0.12), 4)})
        previous = now
        runtime.load(parser.push(delta), source=parser.source)
    finished = perf_counter()
    runtime.load(parser.end(), source=parser.source)
    runtime.start(schedule_timers=False)
    await runtime.wait_idle()
    await runtime.aclose()
    assert runtime.frame is not None
    replay = {
        "model": client.model,
        "date": datetime.now(timezone.utc).date().isoformat(),
        "prompt": question,
        "frames": frames,
    }
    report = {
        "deltas": len(frames),
        "stream_seconds": round(finished - started, 2),
        "parse_errors": [
            {"line": issue.line, "column": issue.column, "reason": issue.reason}
            for issue in runtime.diagnostics
        ],
        "runtime_errors": [issue.as_dict() for issue in runtime.frame.errors],
        "components": sorted(components(runtime.frame.root)),
        "tools": runtime.tool_statuses(),
        "root_evaluated": runtime.frame.root is not None,
    }
    if not dry:
        app = AppTest.from_string(APP)
        app.session_state.example = str(EXAMPLE)
        app.session_state.runtime = runtime
        app.run()
        report["streamlit_rendered"] = not app.exception and bool(report["root_evaluated"])
        report["native_widgets"] = {
            "charts": len(app.get("arrow_vega_lite_chart") or app.get("vega_lite_chart")),
            "tables": len(app.dataframe),
            "text_inputs": len(app.text_input) + len(app.text_area),
            "selects": len(app.selectbox),
        }
        report["visible_errors"] = [error.value for error in app.error]
    return replay, report


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--record-dir", type=Path, help="Write raw text deltas for review")
    parser.add_argument("--headless-only", action="store_true", help="Skip Streamlit AppTest")
    parser.add_argument("--only", choices=("dashboard", "form", "query"))
    options = parser.parse_args()
    example = runpy.run_path(str(EXAMPLE))
    client = LLM(timeout=60)
    failed = False
    for name, question in example["LIVE_PROMPTS"].items():
        if options.only and name != options.only:
            continue
        try:
            replay, report = await check(client, question, example["TOOLS"], options.headless_only)
        except Exception as error:
            report = {"request_error": f"{type(error).__name__}: {error}"}
            failed = True
        else:
            if options.record_dir:
                options.record_dir.mkdir(parents=True, exist_ok=True)
                target = options.record_dir / f"{name}.replay.json"
                target.write_text(json.dumps(replay, ensure_ascii=False, indent=2) + "\n")
        print(json.dumps({"example": name, **report}, ensure_ascii=False), flush=True)
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    asyncio.run(main())
