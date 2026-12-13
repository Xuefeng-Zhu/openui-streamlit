from __future__ import annotations

import asyncio
import json
from typing import TypedDict

import pandas as pd
from streamlit.testing.v1 import AppTest

from openui_streamlit import PythonTools, Runtime, library_spec, prompt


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


QUERY_PAIR = """
root = Stack([TextContent(first), TextContent(second)])
first = Query("report", {region: "all", limit: 2}, "First pending")
second = Query("report", {limit: 2, region: "all"}, "Second pending")
"""


def test_equivalent_queries_share_an_in_flight_call_when_one_subscriber_changes():
    async def exercise():
        entered = asyncio.Event()
        release = asyncio.Event()
        calls = []

        async def report(args):
            region = args["region"]
            calls.append(region)
            if region == "all":
                entered.set()
                await release.wait()
            return region

        runtime = Runtime(library_spec(), tools={"report": report})
        runtime.load(QUERY_PAIR)
        runtime.start()
        await entered.wait()
        assert calls == ["all"]
        assert runtime.tool_statuses() == {"first": "loading", "second": "loading"}

        runtime.apply_patch('first = Query("report", {region: "coastal", limit: 2}, "Pending")')
        release.set()
        await runtime.wait_idle()
        assert runtime.tool_statuses() == {"first": "success", "second": "success"}
        assert [item.props["text"] for item in runtime.frame.root.props["children"]] == [
            "coastal",
            "all",
        ]
        assert calls == ["all", "coastal"]

    asyncio.run(exercise())


def test_shared_query_failure_is_attributed_to_each_subscriber():
    async def exercise():
        calls = []

        async def report(args):
            calls.append(args)
            raise ValueError("Report unavailable")

        runtime = Runtime(library_spec(), tools={"report": report})
        runtime.load(QUERY_PAIR)
        runtime.start()
        await runtime.wait_idle()
        assert len(calls) == 1
        assert [(issue.statement_id, issue.message) for issue in runtime.frame.errors] == [
            ("first", "Report unavailable"),
            ("second", "Report unavailable"),
        ]

    asyncio.run(exercise())


def test_failed_refresh_keeps_display_data_but_blocks_dependent_calls_until_retry():
    async def exercise():
        calls = []
        fail = True

        async def parent(args):
            if args["id"] == 2 and fail:
                raise ValueError("Unavailable")
            return {"v": args["id"]}

        async def child(args):
            calls.append(args)
            return str(args["v"])

        runtime = Runtime(library_spec(), tools={"parent": parent, "child": child})
        runtime.load("""
root = TextContent(q)
$id = 1
$tag = "old"
q = Query("child", {v: p.v, tag: $tag}, "waiting")
p = Query("parent", {id: $id}, {v: 0})
""")
        runtime.start()
        await runtime.wait_idle()
        runtime.set_state("$id", 2)
        await runtime.wait_idle()
        assert runtime.tool_statuses()["p"] == "error"
        runtime.set_state("$tag", "new")
        await runtime.wait_idle()
        assert calls == [{"v": 1, "tag": "old"}]
        assert runtime.frame.root.props["text"] == "1"
        fail = False
        runtime.retry_query("p")
        await runtime.wait_idle()
        assert calls == [{"v": 1, "tag": "old"}, {"v": 2, "tag": "new"}]
        assert runtime.frame.root.props["text"] == "2"

    asyncio.run(exercise())


def test_query_argument_patch_refetches_with_cached_data_and_ignores_stale_reply():
    async def exercise():
        entered, release = asyncio.Event(), asyncio.Event()

        async def read(args):
            if args["id"] == 2:
                entered.set()
                try:
                    await release.wait()
                except asyncio.CancelledError:
                    await asyncio.wait_for(release.wait(), timeout=2)
            return {"text": f"fetched-{args['id']}"}

        runtime = Runtime(library_spec(), tools={"read": read})
        query = 'q = Query("read", {id:1}, {text:"default"})'
        runtime.load("root = TextContent(q.text)\n" + query)
        runtime.start()
        await runtime.wait_idle()
        assert runtime.frame.root.props["text"] == "fetched-1"
        frame = runtime.apply_patch(query.replace("id:1", "id:2"))
        await asyncio.wait_for(entered.wait(), timeout=2)
        assert runtime.tool_statuses()["q"] == "refetching"
        assert frame.root.props["text"] == "fetched-1"
        runtime.apply_patch(query.replace("id:1", "id:3"))
        await asyncio.sleep(0)
        assert runtime.frame.root.props["text"] == "fetched-3"
        release.set()
        await runtime.wait_idle()
        assert runtime.frame.root.props["text"] == "fetched-3"

    asyncio.run(exercise())


def test_tool_argument_function_errors_block_calls_and_clear_on_recovery():
    from openui_streamlit import Library

    library = Library()

    @library.function(
        "Double",
        params={"type": "object", "properties": {"n": {"type": "number"}}, "required": ["n"]},
    )
    def double(params):
        return 2 * params["n"]

    async def exercise(kind):
        calls, changes = [], []
        runtime = Runtime(
            library.spec,
            functions=library.functions,
            tools={"send": calls.append},
            on_errors=changes.append,
        )
        runtime.load(f"""root = Button("Run", @Run(job))
$v = "bad"
job = {kind}("send", {{x:@Double($v)}})""")
        runtime.start()
        if kind == "Mutation":
            assert not await runtime.dispatch(runtime.frame.root.props["action"])
        await runtime.wait_idle()
        assert calls == []
        ((issue,),) = changes
        assert issue.code == "runtime-error" and issue.statement_id == "job"
        runtime.set_state("$v", 3)
        if kind == "Mutation":
            assert await runtime.dispatch(runtime.frame.root.props["action"])
        await runtime.wait_idle()
        assert calls == [{"x": 6}]
        assert changes == [(issue,), ()]

    for kind in ("Query", "Mutation"):
        asyncio.run(exercise(kind))


def test_mutation_failure_preserves_provider_hint():
    from openui_streamlit.lang import ToolCallError

    async def fail(args):
        raise ToolCallError("Queue full", hint="Try again later")

    runtime = Runtime(library_spec(), tools={"write": fail})
    frame = runtime.load('root = Button("Save", @Run(save))\nsave = Mutation("write", {})')
    assert not asyncio.run(runtime.dispatch(frame.root.props["action"]))
    (error,) = runtime.frame.errors
    assert (error.tool_name, error.message, error.hint) == (
        "write",
        "Queue full",
        "Try again later",
    )
