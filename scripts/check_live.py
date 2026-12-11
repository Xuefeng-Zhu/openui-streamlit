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
st.session_state.setdefault("events", [])
render(st.session_state.runtime, key="live-probe", tools=example["TOOLS"],
       on_action=st.session_state.events.append)
"""


def components(value: Any) -> set[str]:
    if isinstance(value, Element):
        return {value.type, *components(value.props)}
    if isinstance(value, dict):
        return components(list(value.values()))
    if isinstance(value, (tuple, list)):
        return set().union(*(components(item) for item in value))
    return set()


def check_widgets(name: str, app: AppTest, hubs: list[dict]) -> dict[str, bool]:
    expected = [(hub["name"], hub["orders"], hub["onTime"]) for hub in hubs]

    def rows() -> list[tuple]:
        if not app.dataframe:
            return []
        return list(app.dataframe[0].value.itertuples(index=False, name=None))

    if name == "dashboard":
        return {
            "chart": bool(app.get("arrow_vega_lite_chart") or app.get("vega_lite_chart")),
            "table_values": rows() == [row[:2] for row in expected],
        }
    if name == "query":
        initial_rows = rows() == expected
        if not app.selectbox:
            return {"all_hubs": initial_rows, "coastal_filter": False}
        app.selectbox[0].set_value("coastal").run()
        coastal_names = {hub["name"] for hub in hubs if hub["region"] == "coastal"}
        return {
            "all_hubs": initial_rows,
            "coastal_filter": not app.exception
            and not app.error
            and rows() == [row for row in expected if row[0] in coastal_names],
        }

    fields = [*app.text_input, *app.text_area]
    note = next((field for field in fields if "note" in field.label.lower()), None)
    email = next((field for field in fields if "email" in field.label.lower()), None)
    if note is None or email is None or len(app.button) != 1:
        return {"expected_form_controls": False}

    def blocked(message: str) -> bool:
        return app.button[0].disabled and any(message in error.value for error in app.error)

    required_note = blocked("This field is required")
    note.set_value("short").run()
    minimum_length = blocked("Must be at least 10")
    message = "Check Portland shipments."
    note.set_value(message)
    email.set_value("bad-email").run()
    email_validation = blocked("Please enter a valid email")
    email.set_value("").run()
    if not app.button[0].disabled:
        app.button[0].click().run()
    events = app.session_state.events
    sent_note = False
    if len(events) == 1 and events[0]["type"] == "continue_conversation":
        event = events[0]
        fields = event["formState"].get(event.get("formName"), {})
        sent_note = any(field["value"] == message for field in fields.values())
    return {
        "required_note": required_note,
        "minimum_length": minimum_length,
        "email_validation": email_validation,
        "sent_note_with_optional_email_blank": sent_note and not app.exception and not app.error,
    }


async def check(client: LLM, name: str, example: dict, dry: bool) -> tuple[dict, dict]:
    question = example["LIVE_PROMPTS"][name]
    tools = example["TOOLS"]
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
        if report["streamlit_rendered"]:
            report["widget_checks"] = check_widgets(name, app, example["HUBS"])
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
    for name in example["LIVE_PROMPTS"]:
        if options.only and name != options.only:
            continue
        try:
            replay, report = await check(client, name, example, options.headless_only)
        except Exception as error:
            report = {"request_error": f"{type(error).__name__}: {error}"}
            failed = True
        else:
            failed |= (
                not report["root_evaluated"]
                or bool(report["parse_errors"] or report["runtime_errors"])
                or not report.get("streamlit_rendered", True)
                or not all(report.get("widget_checks", {}).values())
            )
            if options.record_dir:
                options.record_dir.mkdir(parents=True, exist_ok=True)
                target = options.record_dir / f"{name}.replay.json"
                target.write_text(json.dumps(replay, ensure_ascii=False, indent=2) + "\n")
        print(json.dumps({"example": name, **report}, ensure_ascii=False), flush=True)
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    asyncio.run(main())
