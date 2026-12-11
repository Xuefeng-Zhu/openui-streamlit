from __future__ import annotations

import asyncio
import json
from typing import TypedDict

import pandas as pd
from streamlit.testing.v1 import AppTest

from openui_streamlit import PythonTools, prompt


class ShipmentRow(TypedDict):
    name: str
    orders: int


class ShipmentResult(TypedDict):
    rows: list[ShipmentRow]
    count: int


def test_python_and_dataframe_tools_run_through_the_view_and_debug_status():
    calls = []

    def label(total: int) -> str:
        """Format the count of shipments."""
        calls.append(("label", total))
        return f"Total {total}"

    async def decorate(labels: list[str]) -> str:
        """Decorate a list of shipment labels."""
        calls.append(("decorate", labels))
        return " · ".join(labels)

    shipments = pd.DataFrame(
        {"hub": ["Portland", "Reno", "Oakland"], "region": ["coastal", "inland", "coastal"]}
    )
    tools = PythonTools([label, decorate], dataframes={"shipments": shipments})
    app = AppTest.from_string("""
import streamlit as st
from openui_streamlit import render

render('''
root = Stack([TextContent(result), TextContent(report.rows[0].hub)])
report = Query("query_shipments", {where: {region: "coastal"}, columns: ["hub"], limit: 1}, null)
label = Query("label", {total: report.total}, "")
result = Query("decorate", {labels: [label, "shipments"]}, "")
''', key="tools", tools=st.session_state.tools, debug=True)
""")
    app.session_state.tools = tools
    app.run()
    assert not app.exception and not app.error
    assert [item.value for item in app.markdown] == ["Total 2 · shipments", "Portland"]
    assert calls == [("label", 2), ("decorate", ["Total 2", "shipments"])]
    assert json.loads(app.json[0].value)["tools"] == {
        "report": "success",
        "label": "success",
        "result": "success",
    }
    instructions = prompt(tools=tools)
    assert "label(total: number) → string" in instructions
    assert "decorate(labels: string[]) → string" in instructions
    assert "query_shipments(where?: object, columns?: string[], limit?: number)" in instructions


def test_prompt_uses_schemas_from_an_external_tool_provider():
    class Provider:
        def names(self):
            return ("stock",)

        def describe(self):
            return [{"name": "stock", "description": "Read warehouse stock"}]

        async def call(self, name, args):
            return {"tool": name, **args}

    provider = PythonTools(Provider())
    assert provider.names() == ("stock",)
    assert asyncio.run(provider.call("stock", {"id": 42})) == {"tool": "stock", "id": 42}
    assert "Read warehouse stock" in prompt(tools=provider)


def test_typed_dictionary_tool_results_describe_nested_fields_to_the_model():
    def shipments(region: str) -> ShipmentResult:
        return {"rows": [{"name": "Oakland", "orders": 512}], "count": 1}

    instructions = prompt(tools={"shipments": shipments})
    assert (
        "shipments(region: string) → {rows: {name: string, orders: number}[], count: number}"
        in instructions
    )
    assert 'shipments: `{"rows": [], "count": 0}`' in instructions
    assert "Never write `name: value` or `name=value` inside a call" in instructions
