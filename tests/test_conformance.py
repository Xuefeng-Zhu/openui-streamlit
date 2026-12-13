"""Run the upstream OpenUI Lang 1.0 program and interaction fixtures."""

import asyncio
import json
from pathlib import Path

import pytest

from openui_streamlit import lang, library_spec

FIXTURES = Path(__file__).parent / "fixtures" / "1.0"
CASES = sorted(path.parent for path in FIXTURES.glob("*/*/expected.json"))
CASES += sorted(path.parent for path in FIXTURES.glob("*/*/validation.json"))
INTERACTIONS = sorted(path.parent for path in FIXTURES.glob("*/*/interactions.json"))


def case_id(path):
    return path.relative_to(FIXTURES).as_posix()


def read(path):
    return path.read_text(encoding="utf-8")


def json_file(path):
    return json.loads(read(path))


def functions():
    return {"Upper": lambda args: (args.get("text") or "").upper()}


def claims(expected, actual):
    remaining = list(actual)
    for fields in sorted(expected, key=len, reverse=True):
        for index, item in enumerate(remaining):
            if all(item.get(key) == value for key, value in fields.items()):
                remaining.pop(index)
                break
        else:
            pytest.fail(f"No match for {fields!r} in {remaining!r} (all: {actual!r})")


def check_program(program, expected, library, *, editing=False):
    runtime = lang.Runtime(library, functions=functions())
    frame = runtime.load(program)
    actual = frame.summary()
    assert actual["root"] == expected["root"]
    assert set(actual["unresolved"]) == set(expected["unresolved"])
    assert set(actual["orphans"]) == set(expected["orphans"])
    assert actual["incomplete"] == expected["incomplete"]
    assert len(actual["errors"]) == len(expected["errors"]), actual["errors"]
    claims(expected["errors"], actual["errors"])
    claims(expected.get("errorObjects", []), actual["errors"])
    if "state" in expected:
        assert actual["state"] == expected["state"]
    if editing:
        assert list(program.statements) == expected["statements"]
    return frame


@pytest.mark.parametrize("case", CASES, ids=case_id)
def test_level_one(case, library):
    if (case / "validation.json").exists():
        for item in json_file(case / "validation.json")["cases"]:
            assert (lang.validate_field(item["value"], item["rules"]) is None) == item["valid"], (
                item
            )
        return

    expected = json_file(case / "expected.json")
    if (case / "chunks.json").exists():
        chunks = json_file(case / "chunks.json")
        checkpoints = case / "frames.json"
        frames = json_file(checkpoints) if checkpoints.exists() else [None] * len(chunks)
        stream = lang.StreamingParser(library)
        runtime = lang.Runtime(library, functions=functions())
        for index, (chunk, checkpoint) in enumerate(zip(chunks, frames, strict=True), 1):
            actual = runtime.load(stream.push(chunk)).summary()
            if checkpoint is not None:
                assert {key: actual[key] for key in checkpoint} == checkpoint, f"chunk {index}"
        streamed = stream.end()
        batch = lang.parse("".join(chunks), library)
        assert streamed == batch
        check_program(streamed, expected, library)
        check_program(batch, expected, library)
        return

    source = read(case / "input.oui")
    patch = case / "patch.oui"
    if patch.exists():
        source = lang.merge(source, read(patch))
    frame = check_program(lang.parse(source, library), expected, library, editing=patch.exists())
    if "-roundtrip-" in case.name:
        serialized = lang.serialize(frame.root, library)
        runtime = lang.Runtime(library, functions=functions())
        assert runtime.load(lang.parse(serialized, library)).summary()["root"] == expected["root"]


def test_serialization_preserves_plain_values_read_by_deferred_actions():
    library = library_spec()
    original = lang.Runtime(library)
    frame = original.load('n = 4\n$x = 0\nroot = Button("Set", @Set($x, n + 1))')
    restored = lang.Runtime(library)
    restored.load(lang.serialize(frame.root, library, state=frame.state))

    for runtime in (original, restored):
        action = runtime.frame.root.props["action"]
        assert asyncio.run(runtime.dispatch(action))
        assert runtime.state["$x"] == 5


def test_serialized_deferred_actions_keep_state_live_and_respect_iterator_scope():
    library = library_spec()
    original = lang.Runtime(library)
    frame = original.load("""
n = 4
$offset = 0
$x = 0
offset = n + $offset
root = Stack(@Each([3, 5], "item", Button("Set",
    @Set($x, offset + item + @Sum(@Each([2, 4], n, n))))))
""")
    restored = lang.Runtime(library)
    restored.load(lang.serialize(frame.root, library, state=frame.state))

    for runtime in (original, restored):
        runtime.set_state("$offset", 1)
        children = runtime.frame.root.props["children"]
        for button, expected in zip(children, (14, 16), strict=True):
            assert asyncio.run(runtime.dispatch(button.props["action"]))
            assert runtime.state["$x"] == expected


@pytest.mark.parametrize("case", INTERACTIONS, ids=case_id)
def test_level_two(case, library):
    fixture = json_file(case / "interactions.json")
    program = lang.parse(read(case / "input.oui"), library)
    result = lang.replay(program, library, fixture["interactions"], functions=functions())
    check_interactions(fixture["expected"], result.events, result.state, result.tool_calls)


def check_interactions(expected, events, state, calls):
    assert len(events) == len(expected["events"])
    for actual, fields in zip(events, expected["events"], strict=True):
        assert {key: actual.get(key) for key in fields} == fields
    for key, value in expected.get("state", {}).items():
        assert state[key] == value
    assert calls == expected.get("toolCalls", [])


@pytest.mark.parametrize("variable", ["item", '"item"'])
def test_each_iterator_shadows_a_statement_only_in_the_template(variable):
    runtime = lang.Runtime(library_spec())
    source = f"""
root = Stack(@Each(item, {variable}, TextContent("" + item)))
item = [1, 2]
"""
    frame = runtime.load(source)
    assert [row.props["text"] for row in frame.root.props["children"]] == ["1", "2"]
    assert frame.program.unresolved == frame.program.orphans == ()

    frame = runtime.load(source.replace("@Each(item,", "@Each([1, 2],"))
    assert [row.props["text"] for row in frame.root.props["children"]] == ["1", "2"]
    assert frame.program.unresolved == ()
    assert frame.program.orphans == ("item",)


def test_fixtures_match_upstream():
    upstream = FIXTURES.parents[3] / "openui" / "spec" / "fixtures" / "1.0"
    if not upstream.is_dir():
        pytest.skip("The adjacent OpenUI checkout is absent.")

    def contents(directory):
        return {
            path.relative_to(directory): path.read_bytes()
            for path in directory.rglob("*")
            if path.is_file()
        }

    assert contents(FIXTURES) == contents(upstream)


def test_streaming_runtime_defers_state_names_at_every_chunk_boundary(library):
    for source in (
        'root = Stack([Input("region", null, null, null, $region), TextContent("" + $region)])',
        'root = TextContent("" + region)\nregion = $region',
    ):
        batch = lang.Runtime(library).load(source)
        assert batch.state == {"$region": None}
        for split in range(len(source) + 1):
            parser = lang.StreamingParser(library)
            runtime = lang.Runtime(library)
            runtime.load(parser.push(source[:split]))
            assert runtime.state.keys() <= batch.state.keys(), source[:split]
            runtime.load(parser.push(source[split:]))
            assert runtime.load(parser.end()).summary() == batch.summary()


def test_streaming_keeps_earlier_state_references_when_the_last_token_matches(library):
    parser = lang.StreamingParser(library)
    program = parser.push("root = TextContent($reg + $reg")
    assert program.state_names == ("$reg",)


def test_built_in_field_paths_traverse_one_property_at_a_time():
    frame = lang.Runtime(library_spec()).load("""
root = Stack([pluck, nested, indexed, missing, sortedNested, sortedIndexed])
rows = [{name: "first", tags: [{label: "yes"}]}, {name: "second", tags: [{label: "no"}]}]
pluck = TextContent("" + rows.name)
nested = TextContent("" + @Count(@Filter(rows, "tags.label", "contains", "yes")))
indexed = TextContent("" + @Count(@Filter(rows, "tags.0.label", "contains", "yes")))
missing = TextContent("" + @Count(@Filter(rows, "tags.1.label", "==", null)))
sortedNested = TextContent("" + @Sort(rows, "tags.label", "asc").name)
sortedIndexed = TextContent("" + @Sort(rows, "tags.0.label", "asc").name)
""")
    assert frame.errors == ()
    assert [row.props["text"] for row in frame.root.props["children"]] == [
        "first,second",
        "0",
        "1",
        "2",
        "first,second",
        "second,first",
    ]


def test_each_keeps_named_dependencies_global_and_captures_only_inline_locals():
    library = library_spec()
    runtime = lang.Runtime(library)
    frame = runtime.load("""
x = 100
other = x + 10
root = Stack([TextContent("" + @Each([1,2], "x", other)),
    Stack(@Each([1,2], "x", Button("Pick", @Set($picked, [x, other, @Each([8,9], "x", x)]))))])
""")
    assert frame.root.props["children"][0].props["text"] == "110,110"
    restored = lang.Runtime(library)
    restored.load(lang.serialize(frame.root, library))
    for view in (runtime, restored):
        buttons = view.frame.root.props["children"][1].props["children"]
        for i, button in enumerate(buttons, 1):
            assert asyncio.run(view.dispatch(button.props["action"]))
            assert view.state["$picked"] == [i, 110, [8, 9]]


def test_shared_scalar_work_is_linear_per_frame_and_elements_stay_independent(monkeypatch):
    from openui_streamlit.lang import evaluation

    operations = []
    binary = evaluation.binary

    def count(op, left, right):
        operations.append(op)
        return binary(op, left, right)

    monkeypatch.setattr(evaluation, "binary", count)
    runtime = lang.Runtime(library_spec())
    levels = [f"n{i + 1} = n{i} + n{i}" for i in range(16)]
    runtime.load(
        "\n".join(
            ["root = Stack([a,a])", 'a = TextContent("" + n16)', "$v = 1", "n0 = $v", *levels]
        )
    )
    for value in (1, 2):
        if value == 2:
            operations.clear()
            runtime.set_state("$v", value)
        first, second = runtime.frame.root.props["children"]
        assert first is not second
        assert first.props["text"] == second.props["text"] == str(value * 65536)
        assert len(operations) == 18


def test_long_alias_chain_and_cycle():
    runtime = lang.Runtime(library_spec())
    aliases = [f"n{i} = n{i + 1}" for i in range(400)]
    source = "\n".join(['root = TextContent("" + n0)', *aliases])
    frame = runtime.load(source + "\nn400 = 1")
    assert not frame.errors and frame.root.props["text"] == "1"
    cycle = runtime.load(source + "\nn400 = n0")
    assert cycle.program.unresolved == ("n0",)
    assert not cycle.errors and cycle.root.props["text"] == ""
