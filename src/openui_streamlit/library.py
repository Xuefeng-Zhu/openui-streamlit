"""LibrarySpec and model instructions for the OpenUI components."""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from copy import deepcopy
from dataclasses import replace
from functools import lru_cache
from importlib.resources import files
from typing import TYPE_CHECKING, Any, TypeVar

from .lang import LibrarySpec
from .lang.evaluation import Function
from .lang.model import Element
from .lang.schema import Schema, Signature, ref_name, validate_name, validate_schema

if TYPE_CHECKING:
    from ._render import ComponentContext
    from .tools import Tools

ComponentFactory = Callable[["ComponentContext", Mapping[str, Any]], None]
ComponentRenderer = Callable[["ComponentContext", Mapping[str, Any], tuple[Element, ...]], None]
_Factory = TypeVar("_Factory", bound=ComponentFactory)
_Function = TypeVar("_Function", bound=Function)


@lru_cache(maxsize=1)
def _data() -> dict[str, Any]:
    resource = files("openui_streamlit").joinpath("data", "openui-library.json")
    return json.loads(resource.read_text(encoding="utf-8"))


def library_spec() -> LibrarySpec:
    """Load the bundled OpenUI component signatures and schemas."""
    return LibrarySpec.from_dict(deepcopy(_data()))


class Library:
    """Register OpenUI schemas alongside native components and Python functions.

    By default a library starts with the bundled components. Pass a LibrarySpec
    to use a different base. Register extensions before rendering a view.
    """

    def __init__(self, base: LibrarySpec | None = None):
        self._base = base if base is not None else library_spec()
        self._components: dict[str, Signature] = dict(self._base.components)
        self._functions: dict[str, Signature] = dict(self._base.functions)
        self._actions: dict[str, Signature] = dict(self._base.actions)
        self._factories: dict[str, ComponentFactory] = {}
        self._callbacks: dict[str, Function] = {}

    @property
    def spec(self) -> LibrarySpec:
        """Snapshot the schemas for parsing, evaluation and prompt generation."""
        return replace(
            self._base,
            components=dict(self._components),
            functions=dict(self._functions),
            actions=dict(self._actions),
        )

    @property
    def factories(self) -> Mapping[str, ComponentFactory]:
        """Snapshot the registered component renderers."""
        return dict(self._factories)

    @property
    def functions(self) -> Mapping[str, Function]:
        """Snapshot the registered function implementations."""
        return dict(self._callbacks)

    def _register(self, name: str, target: dict[str, Signature], signature: Signature) -> None:
        validate_name(name)
        if name in target or any(
            name in entries
            for entries in (self._components, self._functions, self._actions)
            if entries is not target
        ):
            raise ValueError(f"Library name is already registered: {name}")
        target[name] = signature

    def component(
        self,
        name: str,
        *,
        params: Schema,
        signature: str = "",
        description: str = "",
        group: str = "Other",
    ) -> Callable[[_Factory], _Factory]:
        """Decorate a native component renderer. Parameter schema order defines argument order."""
        validate_schema(params, name, parameters=True)
        schema = Signature.from_schema(
            deepcopy(dict(params)),
            signature=signature,
            description=description,
            group=group,
        )

        def register(factory: _Factory) -> _Factory:
            self._register(name, self._components, schema)
            self._factories[name] = factory
            return factory

        return register

    def register(
        self,
        name: str,
        props: Schema | None = None,
        *,
        schema: Schema | None = None,
        render: ComponentRenderer,
        signature: str = "",
        description: str = "",
        group: str = "Other",
    ) -> None:
        """Register an ordered prop mapping or object schema and a native render function.

        A prop mapping declares every argument required unless it has a default.
        Use an object schema with a required list to declare optional arguments.
        The renderer receives evaluated props and their immediate component children.
        """
        if props is not None and schema is not None:
            raise TypeError("Pass either props or schema to Library.register().")
        if schema is None:
            props = props if props is not None else {}
            if not isinstance(props, Mapping):
                raise ValueError(f"{name}: expected a property mapping")
            schema = (
                props
                if props.get("type") == "object"
                else {"type": "object", "properties": props, "required": list(props)}
            )

        @self.component(
            name, params=schema, signature=signature, description=description, group=group
        )
        def factory(ctx: ComponentContext, values: Mapping[str, Any]) -> None:
            from ._render import elements

            render(ctx, values, tuple(elements(list(values.values()))))

    def function(
        self,
        name: str,
        *,
        params: Schema,
        returns: Schema | None = None,
        signature: str = "",
        description: str = "",
    ) -> Callable[[_Function], _Function]:
        """Decorate a synchronous @function that accepts a dict of named arguments."""
        if returns is not None:
            validate_schema(returns, f"{name}.returns")
        validate_schema(params, name, parameters=True)
        schema = Signature.from_schema(
            deepcopy(dict(params)),
            returns=deepcopy(dict(returns)) if returns is not None else None,
            signature=signature,
            description=description,
        )

        def register(callback: _Function) -> _Function:
            self._register(name, self._functions, schema)
            self._callbacks[name] = callback
            return callback

        return register

    def action(
        self,
        name: str,
        *,
        params: Schema,
        signature: str = "",
        description: str = "",
    ) -> None:
        """Declare an action that dispatches a named event to the Streamlit host."""
        validate_schema(params, name, parameters=True)
        self._register(
            name,
            self._actions,
            Signature.from_schema(
                deepcopy(dict(params)),
                signature=signature,
                description=description,
            ),
        )


def _signature(metadata: Mapping[str, str], prefix: str = "") -> str:
    line = prefix + metadata["signature"]
    if description := metadata.get("description"):
        line += f" — {description}"
    return line


def _display_signature(name: str, signature: Signature, prefix: str = "") -> str:
    if signature.text:
        label = signature.text
    else:
        params = ", ".join(
            f"{param.name}{'' if param.required else '?'}: "
            + (
                f"$binding<{_schema_type(param.schema)}>"
                if param.name in signature.bindable
                else _schema_type(param.schema)
            )
            for param in signature.params
        )
        label = f"{name}({params})"
        if signature.returns is not None:
            label += f" → {_schema_type(signature.returns)}"
    return _signature({"signature": label, "description": signature.description}, prefix)


def _component_signatures(spec: LibrarySpec) -> str:
    groups = {group["name"]: [] for group in spec.component_groups}
    notes = {group["name"]: group.get("notes", ()) for group in spec.component_groups}
    names = dict(spec.components)
    for group in spec.component_groups:
        for name in group["components"]:
            if signature := names.pop(name, None):
                groups[group["name"]].append(_display_signature(name, signature))
    for name, signature in names.items():
        groups.setdefault(signature.group or "Other", []).append(
            _display_signature(name, signature)
        )
    lines = [
        "## Component Signatures",
        "",
        "Arguments marked with ? are optional. Prefer statement references for subcomponents.",
        "Props marked `$binding<type>` accept a `$variable` for two-way binding.",
        "Props marked `ActionExpression` accept one action step or an Action([...]) plan.",
    ]
    for name, signatures in groups.items():
        if signatures:
            lines.extend(("", "### " + name, *signatures, *notes.get(name, ())))
    return "\n".join(lines)


def _schema_type(schema: Mapping[str, Any]) -> str:
    if name := ref_name(schema):
        return name
    if choices := schema.get("anyOf", schema.get("oneOf")):
        return " | ".join(map(_schema_type, choices))
    if "enum" in schema:
        return " | ".join(json.dumps(value, ensure_ascii=False) for value in schema["enum"])
    if isinstance(schema.get("type"), list):
        return " | ".join(_schema_type({**schema, "type": kind}) for kind in schema["type"])
    if schema.get("type") == "object":
        required = schema.get("required", ())
        fields = [
            f"{name}{'' if name in required else '?'}: {_schema_type(value)}"
            for name, value in schema.get("properties", {}).items()
        ]
        return "{" + ", ".join(fields) + "}" if fields else "object"
    if schema.get("type") == "array":
        return f"{_schema_type(schema.get('items', {}))}[]"
    return {"integer": "number"}.get(schema.get("type"), schema.get("type", "any"))


def _schema_default(schema: Mapping[str, Any]) -> Any:
    if "default" in schema:
        return schema["default"]
    kind = schema.get("type")
    if kind == "object":
        return {
            name: _schema_default(value) for name, value in schema.get("properties", {}).items()
        }
    return {"array": [], "string": "", "integer": 0, "number": 0, "boolean": False}.get(kind)


def _tool_signatures(tools: Sequence[str | Mapping[str, Any]]) -> str:
    lines = ["## Available Tools", "", "Use these exact tool names in Query and Mutation."]
    defaults = []
    for tool in tools:
        if isinstance(tool, str):
            lines.append(f"- {tool}")
            continue
        name = tool["name"]
        schema = tool.get("inputSchema", {})
        required = schema.get("required", ())
        args = ", ".join(
            f"{key}{'' if key in required else '?'}: {_schema_type(value)}"
            for key, value in schema.get("properties", {}).items()
        )
        result = tool.get("outputSchema")
        line = f"- {name}({args})"
        if result is not None:
            line += f" → {_schema_type(result)}"
            defaults.append(
                f"- {name}: `{json.dumps(_schema_default(result), ensure_ascii=False)}`"
            )
        if description := tool.get("description"):
            line += f"\n  {description}"
        lines.append(line)
    if defaults:
        lines.extend(("", "### Default values for Query results", "", *defaults))
    return "\n".join(lines)


def prompt(
    *,
    library: Library | LibrarySpec | None = None,
    tools: Tools | Sequence[str | Mapping[str, Any]] = (),
    tool_calls: bool | None = None,
    bindings: bool = True,
    builtin_functions: bool = True,
    edit_mode: bool = False,
    inline_mode: bool = False,
    preamble: str | None = None,
    examples: Sequence[str] | None = None,
    additional_rules: Sequence[str] = (),
) -> str:
    """Build an OpenUI system prompt from the active library.

    Tools may be Python callables, a provider, or names and schema descriptors.
    Query and Mutation instructions are enabled when tools are supplied, unless
    tool_calls is set explicitly.
    """
    if isinstance(tools, str):
        tools = (tools,)
    elif not isinstance(tools, Sequence) or not all(
        isinstance(tool, (str, Mapping)) for tool in tools
    ):
        from .tools import PythonTools

        tools = PythonTools(tools).describe()
    spec = library.spec if isinstance(library, Library) else library or library_spec()
    root = spec.root or "Component"
    options = spec.prompt_options
    bundled = _data()
    tool_calls = bool(tools) if tool_calls is None else tool_calls
    if preamble is None:
        preamble = (
            "Respond with prose and use fenced openui code blocks for interactive UI."
            if inline_mode
            else "Respond using OpenUI Lang. Return only the OpenUI program."
        )
    entry_rule = (
        f"When changing the entry, update `root = {root}(...)`."
        if edit_mode
        else f"Define `root = {root}(...)` on the first line."
    )
    sections = [
        preamble,
        f"""## Syntax Rules

1. Write one statement per line using `identifier = expression`.
2. {entry_rule}
3. Expressions include strings, numbers, booleans, null, arrays, objects and component calls.
4. Use references to other statements and include each displayed component in its parent's children. A statement defined without a path from root never renders.
5. Call components and functions with positional values only. Never write `name: value` or `name=value` inside a call. Use `key: value` only inside an object literal.
   Omit trailing optional arguments and pass null to skip an intermediate optional argument.
6. Use double-quoted strings with backslash escapes.
7. Use dot and index access, arithmetic, comparisons, &&, ||, ! and `condition ? yes : no`.
   Dot access on an array extracts the named field from each row.""",
    ]
    if bindings:
        sections[-1] += (
            "\n8. Declare mutable state with `$name = defaultValue`. Bind it through "
            "`$binding` props. Undeclared state begins as null."
        )
    sections.append(_component_signatures(spec))
    if builtin_functions:
        functions = "\n".join(
            _signature(item, "@") for item in bundled["builtinFunctions"].values()
        )
        sections.append(
            "## Built-in Functions\n\n"
            + functions
            + '\n\nInline the @Each template. Example: `@Each(rows, "item", TextContent(item.title))`.'
            " The loop variable is available only inside the third argument. Define any objects "
            "or components that read it inside that argument."
        )
    if spec.functions:
        sections.append(
            "## Library Functions\n\n"
            + "\n".join(
                _display_signature(name, signature, "@")
                for name, signature in spec.functions.items()
            )
        )

    if tool_calls:
        sections.append("""## Query and Mutation

- Fetch live data with `data = Query("read_tool", {filter: $filter}, {rows: []}, refreshSeconds?)`.
- Query defaults render before results arrive. Queries refresh when argument dependencies change.
- Connect every visible filter to the relevant Query arguments.
- Declare writes with `result = Mutation("write_tool", {name: $name})`.
- Run a query or mutation from an action with `@Run(result)`. A failed mutation halts the plan.
- Use regular identifiers for queries and mutations. Use their results to drive the UI.
- Use the declared tool names, required arguments, and exact result field names. For example, a schema with `{rows: {name: string}[]}` supports `data.rows.name`.
- Use Mutation only for a requested tool write. To send form details to the assistant, pass `@ToAssistant("Send details")` directly to Button. The form values are attached automatically.""")
    actions = [
        _signature(item, "- @")
        for name, item in bundled["builtinActions"].items()
        if (name != "Run" or tool_calls) and (name not in {"Set", "Reset"} or bindings)
    ]
    actions.extend(
        _display_signature(name, signature, "- @") for name, signature in spec.actions.items()
    )
    sections.append(
        '## Action — Button Behavior\n\nPass `@ToAssistant("Show details")` or a plan such as '
        '`Action([@Set($open, true), @ToAssistant("Show details")])`. Steps execute in order. '
        "A Button with no action sends its label to the assistant.\n\n" + "\n".join(actions)
    )
    if tools and tool_calls:
        sections.append(_tool_signatures(tools))

    sections.append("""## Streaming Rules

- Start with root and its main layout. Define its child references progressively in visual order.
- Keep large arrays, form controls and chart series in their own statements so they can appear incrementally.
- Before returning, trace every requested visual back to root. A chart and a table can be siblings in `root = Stack([title, chart, table])`.
- Check that every reference resolves, and keep names stable when updating an existing UI.""")
    if "Form" in spec.components:
        sections[-1] += (
            "\n- Form takes a Buttons reference as its second argument and "
            "FormControl references as its third."
        )
    if examples is None:
        examples = options.get("examples", ())
        if tool_calls:
            examples = [*examples, *options.get("toolExamples", ())]
    if examples:
        sections.append("## Examples\n\n" + "\n\n".join(examples))
    if edit_mode:
        sections.append(
            "## Edit Mode\n\nReturn only updated or new statements. Use `name = null` "
            "to delete a statement. Keep identifiers for unchanged parts of the program."
        )
    if inline_mode:
        sections.append(
            "## Inline Mode\n\nPut each OpenUI program in its own `openui` fenced block. "
            "Place prose outside the block."
        )
    rules = "\n".join(
        f"- {rule}" for rule in (*options.get("additionalRules", ()), *additional_rules)
    )
    if rules:
        sections.append("## Library Guidelines\n\n" + rules)
    return "\n\n".join(sections)
