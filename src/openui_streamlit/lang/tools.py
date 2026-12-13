"""Asynchronous query and mutation lifecycle for OpenUI hosts."""

from __future__ import annotations

import asyncio
import inspect
import math
from collections.abc import Callable, Mapping
from copy import deepcopy
from dataclasses import dataclass, field, replace
from graphlib import TopologicalSorter
from time import monotonic
from typing import Any, Protocol

from .evaluation import Context, Evaluator
from .model import ErrorSource, OpenUIError, Program
from .schema import json_equal
from .syntax import Call, Kind
from .values import MISSING, number, string

Tool = Callable[[dict[str, Any]], Any]


class ToolProvider(Protocol):
    """An adapter may implement this protocol for callable, remote or MCP tools."""

    def names(self) -> tuple[str, ...]: ...

    async def call(self, name: str, args: dict[str, Any]) -> Any: ...


class ToolCallError(Exception):
    """A provider can classify an error, including an MCP error."""

    def __init__(self, message: str, *, code: str = "tool-error", hint: str | None = None):
        super().__init__(message)
        self.code = code
        self.hint = hint


class CallableTools:
    """Expose a case-sensitive mapping of synchronous or asynchronous Python functions."""

    def __init__(self, tools: Mapping[str, Tool] | None = None):
        self.tools = dict(tools or {})

    def names(self) -> tuple[str, ...]:
        return tuple(self.tools)

    async def call(self, name: str, args: dict[str, Any]) -> Any:
        tool = self.tools[name]
        if inspect.iscoroutinefunction(tool):
            return await tool(args)
        result = await asyncio.to_thread(tool, args)
        return await result if inspect.isawaitable(result) else result


@dataclass
class _Query:
    expr: Call
    inputs: dict[str, Any] | None = None
    result: Any = MISSING
    task: asyncio.Task[None] | None = None
    interval: float = 0
    timer: asyncio.TimerHandle | None = None
    refresh_at: float | None = None
    error: OpenUIError | None = None


@dataclass
class _QueryRequest:
    inputs: dict[str, Any]
    subscribers: dict[str, _Query] = field(default_factory=dict)


@dataclass
class _Mutation:
    expr: Call
    status: str = "idle"
    data: Any = None
    error: OpenUIError | None = None

    def result(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "data": self.data,
            "error": self.error.message if self.error else None,
        }


class ToolManager:
    """Own in-flight work and discard completions from an obsolete input or program."""

    def __init__(
        self,
        provider: ToolProvider,
        evaluator: Callable[[], Evaluator],
        publish: Callable[[], Any],
    ):
        self.provider = provider
        self.evaluator = evaluator
        self.publish = publish
        self.program = Program({}, None)
        self._queries: dict[str, _Query] = {}
        self._query_order: tuple[str, ...] = ()
        self._mutations: dict[str, _Mutation] = {}
        self._loop: asyncio.AbstractEventLoop | None = None
        self._tasks: set[asyncio.Task[Any]] = set()
        self._requests: dict[asyncio.Task[None], _QueryRequest] = {}
        self._schedule_timers = True

    def load(self, program: Program) -> None:
        self.program = program
        queries, mutations = {}, {}
        for name, statement in program.statements.items():
            if not isinstance(statement.value, Call):
                continue
            if statement.kind == Kind.QUERY:
                former = self._queries.get(name)
                if not former or former.expr.args[:1] != statement.value.args[:1]:
                    former = _Query(statement.value)
                else:
                    # refresh() compares evaluated inputs and detaches stale
                    # requests. Keep the last result during an argument edit.
                    former.expr = statement.value
                queries[name] = former
            elif statement.kind == Kind.MUTATION:
                previous = self._mutations.get(name)
                if not previous or previous.expr != statement.value or not program.final:
                    previous = _Mutation(statement.value)
                mutations[name] = previous
        for name, query in self._queries.items():
            if not program.final or queries.get(name) is not query:
                self._cancel_query(name, query)
                query.inputs = None
                query.error = None
        self._queries, self._mutations = queries, mutations
        if not program.final or not queries:
            self._query_order = ()
            return
        # Visit parents first even for forward references. Cycles are already
        # diagnosed by the parser and never become ready.
        graph = {
            name: () if name in program.cyclic_queries else program.query_dependencies.get(name, ())
            for name in queries
        }
        self._query_order = tuple(TopologicalSorter(graph).static_order())

    def start(self, *, schedule_timers: bool = True) -> None:
        loop = asyncio.get_running_loop()
        if loop is not self._loop or not schedule_timers:
            for query in self._queries.values():
                self._cancel_timer(query)
        self._loop = loop
        self._schedule_timers = schedule_timers
        self.refresh()
        now = monotonic()
        due = tuple(
            name
            for name, query in self._queries.items()
            if query.refresh_at is not None and query.refresh_at <= now
        )
        for name in due:
            if self._queries[name].refresh_at is not None:
                self.refresh(force=name)

    def refresh_in(self) -> float | None:
        deadlines = [
            query.refresh_at for query in self._queries.values() if query.refresh_at is not None
        ]
        return max(0.0, min(deadlines) - monotonic()) if deadlines else None

    async def wait_idle(self) -> None:
        """Wait for current fetches, including work started by their completions."""
        while self._tasks:
            batch = tuple(self._tasks)
            await asyncio.gather(*batch, return_exceptions=True)
            self._tasks.difference_update(batch)

    async def close(self) -> None:
        self._loop = None
        for name, query in self._queries.items():
            self._cancel_query(name, query)
            query.inputs = None
        for task in tuple(self._tasks):
            task.cancel()
        await self.wait_idle()

    def snapshot(self) -> tuple[dict[str, Any], dict[str, Any]]:
        return (
            deepcopy(
                {name: q.result for name, q in self._queries.items() if q.result is not MISSING}
            ),
            deepcopy({name: m.result() for name, m in self._mutations.items()}),
        )

    def query_status(self, name: str) -> dict[str, Any]:
        query = self._queries[name]
        return {
            "__openui_loading": query.result is MISSING and self._query_pending(name),
            "__openui_refetching": query.task is not None and query.result is not MISSING,
            "__openui_errors": [query.error.as_dict()] if query.error else [],
        }

    def errors(self) -> tuple[OpenUIError, ...]:
        return tuple(
            item.error
            for item in (*self._queries.values(), *self._mutations.values())
            if item.error
        )

    def statuses(self) -> dict[str, str]:
        result = {name: mutation.status for name, mutation in self._mutations.items()}
        for name, query in self._queries.items():
            if query.task is not None:
                result[name] = "loading" if query.result is MISSING else "refetching"
            elif query.error is not None:
                result[name] = "error"
            elif query.result is MISSING and self._query_pending(name):
                result[name] = "loading"
            else:
                result[name] = "idle" if query.result is MISSING else "success"
        return result

    def _query_pending(self, name: str) -> bool:
        pending = [name]
        seen: set[str] = set()
        while pending:
            current = pending.pop()
            if current in seen:
                continue
            seen.add(current)
            if self._queries[current].task is not None:
                return True
            pending.extend(
                dep
                for dep in self.program.query_dependencies.get(current, ())
                if self._queries[dep].result is MISSING
            )
        return False

    def retry_query(self, name: str) -> None:
        query = self._queries.get(name)
        if query is not None and query.error is not None and query.task is None:
            self.refresh(force=name)
            self.publish()

    def refresh(self, force: str | None = None) -> None:
        if (
            self._loop is None
            or self._loop.is_closed()
            or not self.program.final
            or not self._queries
        ):
            return
        evaluator = self.evaluator()
        ready: set[str] = set()
        for name in self._query_order:
            query = self._queries[name]
            deps = self.program.query_dependencies.get(name, ())
            if name in self.program.cyclic_queries or not ready.issuperset(deps):
                # Keep a future poll's deadline. If it comes due while blocked,
                # invalidate the inputs so it runs once the parent recovers.
                if query.task is not None or force == name or name in self.program.cyclic_queries:
                    query.inputs = None
                    self._cancel_query(name, query)
                continue
            invocation = self._invocation(query.expr, name, evaluator)
            if isinstance(invocation, OpenUIError):
                self._cancel_query(name, query)
                query.inputs = None
                query.error = invocation
                continue
            tool, args = invocation
            state_reads = self.program.query_state_reads.get(name, ())
            inputs = {
                "tool": tool,
                "args": args,
                "state": {key: evaluator.state.get(key) for key in state_reads},
                "queries": {dep: self._queries[dep].result for dep in deps},
            }
            if json_equal(inputs, query.inputs) and (force != name or query.task is not None):
                if query.task is None:
                    # A cached result can remain visible after a failed refresh,
                    # but only a current success can supply another tool's inputs.
                    if query.error is None and query.result is not MISSING:
                        ready.add(name)
                    self._reconcile_refresh(name, query, evaluator)
                continue
            self._cancel_query(name, query)
            if query.error and query.error.source == "runtime":
                query.error = None
            query.inputs = deepcopy(inputs)
            self._subscribe_query(name, query, tool, args)

    async def run(self, name: str) -> bool:
        """Schedule a query or await a mutation and report whether the action may continue."""
        if not self.program.final:
            return False
        if name in self._queries:
            if self._loop is None or self._loop.is_closed():
                self.start()
            self.refresh(force=name)
            self.publish()
            return True
        mutation = self._mutations.get(name)
        if mutation is None or mutation.status == "loading":
            return False
        invocation = self._invocation(mutation.expr, name, self.evaluator())
        if isinstance(invocation, OpenUIError):
            mutation.status, mutation.data, mutation.error = "error", None, invocation
            self.publish()
            return False
        tool, args = invocation
        mutation.status, mutation.data, mutation.error = "loading", None, None
        self.publish()
        try:
            data, error = await self._call("mutation", name, tool, args)
        except asyncio.CancelledError:
            mutation.status = "idle"
            if self._mutations.get(name) is mutation:
                self.publish()
            raise
        if self._mutations.get(name) is not mutation or not self.program.final:
            return False
        mutation.data, mutation.error = data, error
        mutation.status = "error" if error else "success"
        self.refresh()
        self.publish()
        return error is None

    def _track(self, task: asyncio.Task[Any]) -> None:
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    def _subscribe_query(self, name: str, query: _Query, tool: str, args: dict[str, Any]) -> None:
        loop, inputs = self._loop, query.inputs
        assert loop is not None and inputs is not None
        for task, request in self._requests.items():
            if task.get_loop() is loop and json_equal(request.inputs, inputs):
                break
        else:
            request = _QueryRequest(inputs)
            task = loop.create_task(self._fetch(name, request, tool, args))
            self._requests[task] = request
            self._track(task)
        request.subscribers[name] = query
        query.task = task

    def _cancel_query(self, name: str, query: _Query) -> None:
        query.refresh_at = None
        if (task := query.task) is not None:
            query.task = None
            request = self._requests[task]
            request.subscribers.pop(name)
            if not request.subscribers:
                self._requests.pop(task)
                task.cancel()
        self._cancel_timer(query)

    @staticmethod
    def _cancel_timer(query: _Query) -> None:
        if query.timer:
            query.timer.cancel()
            query.timer = None

    def _reconcile_refresh(self, name: str, query: _Query, evaluator: Evaluator) -> None:
        interval = 0.0
        if len(query.expr.args) > 3:
            value = number(evaluator.value(query.expr.args[3], Context(name, stack=(name,))))
            if value > 0 and math.isfinite(value):
                interval = value
        if interval != query.interval:
            self._cancel_timer(query)
            query.refresh_at = None
            query.interval = interval
        if not interval:
            return
        now = monotonic()
        if query.refresh_at is None:
            query.refresh_at = now + interval
        if self._schedule_timers and query.timer is None and self._loop is not None:
            query.timer = self._loop.call_later(
                max(0, query.refresh_at - now), self._refresh_one, name
            )

    @staticmethod
    def _invocation(
        expr: Call, name: str, evaluator: Evaluator
    ) -> tuple[str, dict[str, Any]] | OpenUIError:
        start = len(evaluator.errors)
        ctx = Context(name, stack=(name,))
        tool = evaluator.value(expr.args[0], ctx) if expr.args else None
        args = evaluator.value(expr.args[1], ctx) if len(expr.args) > 1 else None
        if len(evaluator.errors) > start:
            return evaluator.errors[start]
        return string(tool), args if isinstance(args, dict) else {}

    async def _call(
        self, source: ErrorSource, name: str, tool: str, args: dict[str, Any]
    ) -> tuple[Any, OpenUIError | None]:
        try:
            names = self.provider.names()
            if tool not in names:
                return None, OpenUIError(
                    source,
                    "tool-not-found",
                    f"No tool named {tool!r}",
                    name,
                    hint=f"Available tools: {', '.join(names) or '(none)'}",
                    tool_name=tool,
                )
            return await self.provider.call(tool, deepcopy(args)), None
        except Exception as exception:
            code = exception.code if isinstance(exception, ToolCallError) else "tool-error"
            hint = exception.hint if isinstance(exception, ToolCallError) else None
            return None, OpenUIError(source, code, str(exception), name, hint=hint, tool_name=tool)

    async def _fetch(
        self, name: str, request: _QueryRequest, tool: str, args: dict[str, Any]
    ) -> None:
        task = asyncio.current_task()
        assert task is not None
        try:
            data, error = await self._call("query", name, tool, args)
        except asyncio.CancelledError:
            if self._requests.pop(task, None) is not None:
                for query in request.subscribers.values():
                    query.task = None
                    query.inputs = None
            raise
        if self._requests.pop(task, None) is None:
            return
        for statement, query in request.subscribers.items():
            query.task = None
            query.error = replace(error, statement_id=statement) if error else None
            if error is None:
                query.result = data
        self.refresh()
        self.publish()

    def _refresh_one(self, name: str) -> None:
        self.refresh(force=name)
        self.publish()
