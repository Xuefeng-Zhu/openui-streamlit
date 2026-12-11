"""Expose Python functions and explicitly registered DataFrames as OpenUI tools."""

from __future__ import annotations

import inspect
import json
from collections.abc import Callable, Mapping, Sequence
from typing import Any, get_args, get_origin, get_type_hints, is_typeddict

from pandas import DataFrame

from .lang.tools import CallableTools, ToolProvider

PythonTool = Callable[..., Any]
Tools = Mapping[str, PythonTool] | Sequence[PythonTool] | PythonTool | ToolProvider


def _schema(annotation: Any, seen: frozenset[Any] = frozenset()) -> dict[str, Any]:
    kind = get_origin(annotation) or annotation
    if is_typeddict(kind):
        if kind in seen:
            return {"type": "object"}
        try:
            fields = get_type_hints(kind)
        except (NameError, TypeError):
            return {"type": "object"}
        return {
            "type": "object",
            "properties": {name: _schema(value, seen | {kind}) for name, value in fields.items()},
            "required": [name for name in fields if name in kind.__required_keys__],
        }
    if kind in (str, "str"):
        return {"type": "string"}
    if kind in (int, float, "int", "float"):
        return {"type": "number"}
    if kind in (bool, "bool"):
        return {"type": "boolean"}
    if kind in (list, tuple, Sequence, "list", "tuple"):
        item_types = get_args(annotation)
        return {"type": "array", "items": _schema(item_types[0], seen) if item_types else {}}
    if kind in (dict, Mapping, "dict"):
        return {"type": "object"}
    types = tuple(item for item in get_args(annotation) if item is not type(None))
    return _schema(types[0], seen) if len(types) == 1 else {}


def _register(
    name: str, function: PythonTool, *, allow_dict: bool
) -> tuple[PythonTool, dict[str, Any]]:
    signature = inspect.signature(function)
    parameters = signature.parameters
    try:
        annotations = get_type_hints(function)
    except (NameError, TypeError):
        annotations = {}
    positional = (
        inspect.Parameter.POSITIONAL_ONLY,
        inspect.Parameter.POSITIONAL_OR_KEYWORD,
    )
    dictionary = (
        allow_dict and len(parameters) == 1 and next(iter(parameters.values())).kind in positional
    )
    legacy = dictionary and next(iter(parameters)) in {"args", "arguments", "params", "payload"}

    def call(args: dict[str, Any]) -> Any:
        if legacy:
            return function(args)
        try:
            bound = signature.bind(**args)
        except TypeError:
            if dictionary:
                return function(args)
            raise
        return function(*bound.args, **bound.kwargs)

    named = tuple(
        param
        for param in parameters.values()
        if param.kind not in (inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD)
    )
    descriptor = {
        "name": name,
        "description": inspect.getdoc(function) or "",
        "inputSchema": {
            "type": "object",
            "properties": {
                param.name: _schema(annotations.get(param.name, param.annotation))
                for param in named
                if not legacy
            },
            "required": [
                param.name
                for param in named
                if not legacy and param.default is inspect.Parameter.empty
            ],
        },
    }
    schema = _schema(annotations.get("return", signature.return_annotation))
    if schema:
        descriptor["outputSchema"] = schema
    if inspect.iscoroutinefunction(function):

        async def call_async(args: dict[str, Any]) -> Any:
            return await call(args)

        return call_async, descriptor
    return call, descriptor


def _frame_query(namespace: Mapping[str, Any], name: str) -> PythonTool:
    def query(
        where: dict[str, Any] | None = None,
        columns: list[str] | None = None,
        limit: int = 100,
    ) -> dict[str, Any]:
        frame = namespace[name]
        if not isinstance(limit, int) or isinstance(limit, bool) or limit < 0:
            raise ValueError("limit must be a non-negative integer")
        column_names = {str(column): column for column in frame.columns}
        if len(column_names) != len(frame.columns):
            raise ValueError("DataFrame column names must be unique when converted to strings")
        for column, value in (where or {}).items():
            series = frame[column_names[column]]
            frame = frame[series.isna() if value is None else series.eq(value).fillna(False)]
        selected = list(column_names) if columns is None else columns
        rows = frame.loc[:, [column_names[column] for column in selected]].head(limit)
        # pandas supplies JSON nulls for missing values and ISO text for dates.
        rows = rows.set_axis(selected, axis="columns")
        return {
            "rows": json.loads(rows.to_json(orient="records", date_format="iso")),
            "total": len(frame),
        }

    columns = ", ".join(map(str, namespace[name].columns))
    query.__doc__ = (
        f"Read DataFrame {name!r}. Columns: {columns}. Filter by exact equality with "
        "where={column: value}. Select columns and limit rows (default 100). "
        "Returns {rows: [...], total: <matching row count>}."
    )
    return query


class PythonTools:
    """Tool provider with prompt descriptions for Python functions and DataFrames."""

    def __init__(
        self,
        tools: Tools | None = None,
        *,
        dataframes: Mapping[str, DataFrame] | None = None,
    ):
        self._provider: ToolProvider | None = None
        functions: dict[str, PythonTool] = {}
        self._descriptions: list[dict[str, Any]] = []
        if tools is None:
            entries = ()
        elif isinstance(tools, Mapping):
            entries = tools.items()
        elif hasattr(tools, "names") and hasattr(tools, "call"):
            self._provider = tools
            entries = ()
        else:
            entries = (
                (function.__name__, function)
                for function in ([tools] if callable(tools) else tools)
            )
        for name, function in entries:
            if name in functions:
                raise ValueError(f"Duplicate OpenUI tool name {name!r}")
            functions[name], descriptor = _register(
                name, function, allow_dict=isinstance(tools, Mapping)
            )
            self._descriptions.append(descriptor)

        if dataframes:
            provider_names = self._provider.names() if self._provider is not None else ()
            for variable, value in dataframes.items():
                name = f"query_{variable}"
                if (
                    isinstance(value, DataFrame)
                    and variable.isidentifier()
                    and not variable.startswith("_")
                    and name not in functions
                    and name not in provider_names
                ):
                    functions[name], descriptor = _register(
                        name, _frame_query(dataframes, variable), allow_dict=False
                    )
                    descriptor["outputSchema"] = {
                        "type": "object",
                        "properties": {"rows": {"type": "array"}, "total": {"type": "number"}},
                        "required": ["rows", "total"],
                    }
                    descriptor["inputSchema"]["properties"] = {
                        "where": {"type": "object"},
                        "columns": {"type": "array", "items": {"type": "string"}},
                        "limit": {"type": "number"},
                    }
                    self._descriptions.append(descriptor)
        self._callables = CallableTools(functions)

    def names(self) -> tuple[str, ...]:
        upstream = self._provider.names() if self._provider is not None else ()
        return (*self._callables.names(), *upstream)

    def describe(self) -> list[str | dict[str, Any]]:
        describe = getattr(self._provider, "describe", None)
        if callable(describe):
            upstream = describe()
        else:
            upstream = self._provider.names() if self._provider is not None else ()
        return [*self._descriptions, *upstream]

    async def call(self, name: str, args: dict[str, Any]) -> Any:
        if name in self._callables.tools:
            return await self._callables.call(name, args)
        if self._provider is None:
            raise KeyError(name)
        return await self._provider.call(name, args)
