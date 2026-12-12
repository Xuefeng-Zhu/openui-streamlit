"""Bridge OpenUI runtime frames and Streamlit's rerun lifecycle."""

from __future__ import annotations

import asyncio
import inspect
import json
from collections import Counter, deque
from collections.abc import AsyncIterable, Callable, Iterable, Iterator, Mapping
from contextlib import nullcontext
from contextvars import copy_context
from dataclasses import asdict, dataclass, field, replace
from functools import lru_cache
from queue import Empty, Queue
from threading import Thread
from time import monotonic
from typing import Any

import streamlit as st
from streamlit.delta_generator import DeltaGenerator
from streamlit.runtime.scriptrunner import add_script_run_ctx

from ._components import COMPONENTS, web_url
from ._data import DATA_COMPONENTS
from ._inputs import FORM_COMPONENTS, fields_in
from ._streamlit_messages import NativeOutput, stage_messages
from ._theme import Theme, ThemeOverride, resolve_theme
from .lang import (
    Action,
    ActionStep,
    Binding,
    Element,
    Field,
    Frame,
    LibrarySpec,
    OpenUIError,
    ParseDiagnostic,
    Program,
    Runtime,
    StreamingParser,
)
from .lang.syntax import Kind
from .lang.values import string
from .library import Library, library_spec
from .tools import PythonTools, Tools

ActionHandler = Callable[[dict[str, Any]], Any]
Issue = OpenUIError | ParseDiagnostic
ErrorHandler = Callable[[Issue], None]
ErrorsHandler = Callable[[tuple[Issue, ...]], None]
Path = tuple[tuple[str, str, int], ...]
RENDERERS = {**COMPONENTS, **FORM_COMPONENTS, **DATA_COMPONENTS}
LINK_BUTTON_CALLBACKS = "on_click" in inspect.signature(st.link_button).parameters
_PREVIEW_INTERVAL = 1 / 30


class StreamError(RuntimeError):
    """An interrupted stream, with the runtime of any view still available."""

    def __init__(self, message: str, runtime: Runtime | None):
        super().__init__(message)
        self.runtime = runtime


def _flatten_children(value: Any) -> Iterator[Any]:
    if isinstance(value, (list, tuple)):
        for item in value:
            yield from _flatten_children(item)
    else:
        yield value


def elements(value: Any) -> Iterator[Element]:
    return (node for node in _flatten_children(value) if isinstance(node, Element))


@dataclass(frozen=True)
class _Preview:
    number: int
    source_length: int
    elapsed: float
    snapshot: dict[str, Any]


@dataclass
class _View:
    namespace: str
    runtime: Runtime
    pending: list[Callable] = field(default_factory=list)
    links: list[str] = field(default_factory=list)
    preview: int = 0
    reported: tuple[Issue, ...] = ()
    reported_list: tuple[Issue, ...] = ()
    setup_error: OpenUIError | None = None
    requested_source: str | None = None
    navigation: dict[str, Any] = field(default_factory=dict)
    trace: deque[_Preview] = field(default_factory=lambda: deque(maxlen=32))
    trace_source: str = ""
    native_output: dict[Path, NativeOutput] = field(default_factory=dict)

    def widget_key(self, path: Path, part: str, *, preview: bool = False) -> str:
        namespace = f"{self.namespace}:preview:{self.preview}" if preview else self.namespace
        return f"{namespace}:{json.dumps([path, part], separators=(',', ':'))}"


@dataclass(frozen=True)
class ComponentContext:
    """Draw children, resolve bindings and render actions from a custom component."""

    _view: _View
    _library: Library | LibrarySpec | None
    _handler: ActionHandler | None
    _path: Path
    theme: Theme
    disabled: bool = False
    form: str | None = None
    fields: tuple[Field, ...] = ()
    label: str = ""
    help: str = ""
    node: Element | None = None
    container: DeltaGenerator | None = None
    _errors: list[OpenUIError] = field(default_factory=list)
    _drawn_custom: set[Path] = field(default_factory=set)
    _staged_custom: dict[Path, NativeOutput] | None = None

    @property
    def runtime(self) -> Runtime:
        return self._view.runtime

    def read(self, value: Any) -> Any:
        return self.runtime.read(value)

    def widget_key(self, part: str = "widget") -> str:
        return self._view.widget_key(self._path, part, preview=self.disabled)

    def get_state(self, name: str) -> Any:
        """Read a $state key."""
        return self.runtime.read(Binding(name))

    def set_state(self, name: str, value: Any) -> None:
        """Set a $state key from a widget callback."""
        if not self.disabled:
            self.runtime.set_state(name, value)

    def dispatch(self, action: Action | dict[str, Any]) -> None:
        """Queue an action from a widget callback, using the containing form scope."""
        if not self.disabled:
            self._view.pending.append(lambda: self._dispatch(action))

    async def _dispatch(
        self, action: Any, *, validate: bool = True, show_link: bool = True
    ) -> None:
        await self.runtime.dispatch(
            action,
            form=self.form,
            fields=self.fields,
            validate=validate,
            on_event=lambda event: self._event(event, show_link=show_link),
        )

    def child_contexts(
        self,
        value: Any,
        *,
        slot: str,
        occurrences: Counter[str] | None = None,
        primitives: bool = False,
    ) -> Iterator[tuple[Element | str | int | float | bool, ComponentContext]]:
        counts = Counter() if occurrences is None else occurrences
        for node in _flatten_children(value):
            if not isinstance(node, Element):
                if primitives and isinstance(node, (str, int, float, bool)):
                    yield node, self
                continue
            identity = node.component_id or node.statement_id or node.type
            if node.type in {"TabItem", "AccordionItem"} and isinstance(
                item_id := node.props.get("value"), str
            ):
                identity = f"{node.type}:{item_id}"
            occurrence = counts[identity]
            counts[identity] += 1
            path = (*self._path, (slot, identity, occurrence))
            yield node, replace(self, _path=path)

    def children(self, value: Any, *, slot: str = "children") -> None:
        for node, child in self.child_contexts(value, slot=slot):
            child.draw(node)

    def draw(self, node: Element | str | int | float | bool) -> None:
        if not isinstance(node, Element):
            st.text(string(node))
            return
        custom = (
            self._library.factories.get(node.type) if isinstance(self._library, Library) else None
        )
        renderer = RENDERERS.get(node.type)
        context = replace(self, node=node)
        try:
            if custom is not None:
                context._draw_custom(custom, node)
            elif renderer is not None:
                renderer(context, node.props)
            else:
                st.warning(f"Unsupported OpenUI component: {node.type}", icon="⚠️")
        except Exception as exc:
            message = f"{node.type}: {exc or type(exc).__name__}"
            self._errors.append(
                OpenUIError("runtime", "render-error", message, node.statement_id, node.type)
            )
            st.error(message, icon="❌")

    def _draw_custom(self, factory: Callable, node: Element) -> None:
        # A replacement root may have a different component or statement identity.
        path = () if len(self._path) == 1 else self._path
        self._drawn_custom.add(path)
        children: dict[Path, NativeOutput] = {}

        def draw(container: DeltaGenerator) -> None:
            with container:
                factory(replace(self, container=container, _staged_custom=children), node.props)

        stage = None
        try:
            with stage_messages() as stage:
                if stage is None:
                    slot = st.empty()
                    try:
                        draw(slot.container())
                    except Exception:
                        slot.empty()
                        raise
                    return
                draw(st.container())
        except Exception:
            if stage is not None:
                stage.restore(self._view.native_output.get(path, ()))
            raise

        snapshot = stage.snapshot()
        stage.publish()
        output = self._view.native_output if self._staged_custom is None else self._staged_custom
        output.update(children)
        output[path] = snapshot

    def button(
        self,
        label: str,
        action: Any = None,
        *,
        primary: bool = True,
        part: str = "button",
        before: Callable[[], None] | None = None,
    ) -> None:
        if action is None:
            action = Action((ActionStep("ToAssistant", (label,)),))
        url = None
        is_link = False
        if isinstance(action, Action) and len(action.steps) == 1:
            step = action.steps[0]
            if step.name == "OpenUrl":
                is_link, url = True, web_url(step.args[0])
        if isinstance(action, dict) and action.get("type") == "open_url":
            is_link, url = True, web_url(action.get("url", (action.get("params") or {}).get("url")))

        validates = primary and self.form is not None and not is_link
        if validates and isinstance(action, Action):
            validates = any(self._submits(step) for step in action.steps)

        async def dispatch() -> None:
            if before is not None:
                before()
            await self._dispatch(action, validate=validates, show_link=not native_link)

        native_link = url is not None and LINK_BUTTON_CALLBACKS
        if native_link:
            callback = (
                {}
                if self.disabled
                else {"on_click": self._view.pending.append, "args": (dispatch,)}
            )
            st.link_button(
                label, url, key=self.widget_key(part), disabled=self.disabled, **callback
            )
            return

        disabled = self.disabled or (is_link and url is None)
        st.button(
            label,
            key=self.widget_key(part),
            type="primary" if primary else "secondary",
            disabled=disabled,
            on_click=None if disabled else self._view.pending.append,
            args=(dispatch,),
        )

    def _submits(self, step: ActionStep) -> bool:
        if step.name == "Run":
            statement = self.runtime.program.statements.get(step.args[0])
            return statement is not None and statement.kind == Kind.MUTATION
        return step.name not in {"Set", "Reset", "OpenUrl"}

    def _event(self, event: dict[str, Any], *, show_link: bool) -> Any:
        if event["type"] == "open_url":
            url = web_url(event["params"].get("url"))
            if url is None:
                return None
            if show_link and url not in self._view.links:
                self._view.links.append(url)
        handler = self._handler if self._handler is not None else self.runtime.on_event
        return handler(event) if handler is not None else None


@lru_cache(maxsize=1)
def _default_library() -> LibrarySpec:
    return library_spec()


def _view(
    key: str,
    library: Library | LibrarySpec | None,
    tools: Tools | None,
    supplied: Runtime | None,
) -> _View:
    namespace = f"openui:{key}"
    view = st.session_state.get(namespace)
    if supplied is not None:
        if view is None or view.runtime is not supplied:
            view = _View(namespace, supplied)
        if tools is not None:
            supplied.set_tool_provider(PythonTools(tools))
    else:
        try:
            spec = library.spec if isinstance(library, Library) else library or _default_library()
        except Exception as exc:
            resource = "openui-library.json" if library is None else "Library.spec"
            message = f"{resource}: {type(exc).__name__}: {exc}"
            issue = OpenUIError("runtime", "library-error", message, path=resource)
            if view is None or view.setup_error != issue:
                view = _View(namespace, Runtime(LibrarySpec({}, {}, {}, {})), setup_error=issue)
                view.runtime.load(Program({}, None, errors=(issue,)), source="")
                st.session_state[namespace] = view
            return view
        functions = library.functions if isinstance(library, Library) else None
        if view is None or view.setup_error or view.runtime.library != spec:
            previous = view
            view = _View(namespace, Runtime(spec, functions=functions))
            if previous and previous.setup_error:
                view.reported_list = previous.reported_list
        else:
            view.runtime.set_functions(functions)
        view.runtime.set_tool_provider(PythonTools(tools))
    st.session_state[namespace] = view
    return view


def _draw(
    slot, context: ComponentContext, frame: Frame, *, preview: bool = False
) -> list[OpenUIError]:
    if preview:
        context._view.preview += 1
    errors: list[OpenUIError] = []
    drawn_custom: set[Path] = set()
    # Keep a built-in root available if a custom replacement fails on the next run.
    factories = context._library.factories if isinstance(context._library, Library) else {}
    capture = bool(factories) and frame.root is not None and frame.root.type not in factories
    staging = stage_messages() if capture else nullcontext()
    with staging as stage, slot.container():
        fields = tuple(fields_in(frame.root, context.runtime))
        replace(
            context, disabled=preview, fields=fields, _errors=errors, _drawn_custom=drawn_custom
        ).children(frame.root, slot="root")
    if stage is not None:
        if not errors:
            context._view.native_output[()] = stage.snapshot()
        drawn_custom.add(())
        stage.publish()
    if not preview:
        output = context._view.native_output
        for path in output.keys() - drawn_custom:
            del output[path]
    return errors


_PREVIEW_SINGLE_ELEMENTS = {
    "TextContent",
    "MarkDownRenderer",
    "BarChart",
    "HorizontalBarChart",
    "LineChart",
    "AreaChart",
}
_PreviewValue = Element | str | int | float | bool


@dataclass
class _RetainedPreview:
    slot: DeltaGenerator
    path: Path | None = None
    value: _PreviewValue | None = None
    state: Mapping[str, Any] | None = None
    group: DeltaGenerator | None = None
    border: bool | None = None
    children: list[_RetainedPreview] = field(default_factory=list)

    def clear(self) -> None:
        if self.path is not None:
            self.slot.empty()
            self.path = None
            self.value = None
            self.state = None
            self.group = None
            self.border = None
            self.children.clear()


def _preview_border(node: _PreviewValue, *, custom: bool) -> bool | None:
    if not isinstance(node, Element) or custom:
        return None
    if node.type == "Stack" and node.props.keys() <= {"children"}:
        return False
    if node.type == "Card" and node.props.keys() <= {"children", "variant"}:
        return node.props.get("variant", "card") != "clear"
    return None


def _replace_preview_leaf(
    draw: Callable[[], None],
    slot: DeltaGenerator,
    errors: list[OpenUIError],
    *,
    preserve: bool,
) -> bool:
    count = len(errors)
    if not preserve:
        draw()
        return len(errors) == count

    with stage_messages() as stage:
        draw()
    if len(errors) != count:
        if stage is None:
            slot.empty()
        return False
    if stage is not None:
        if not stage.messages:
            slot.empty()
        stage.publish()
    return True


def _draw_retained(
    retained: _RetainedPreview,
    context: ComponentContext,
    node: _PreviewValue,
    state: Mapping[str, Any],
    custom_names: frozenset[str],
) -> None:
    custom = isinstance(node, Element) and node.type in custom_names
    border = _preview_border(node, custom=custom)
    if border is not None and isinstance(node, Element):
        if retained.group is None or retained.border != border:
            retained.clear()
            retained.group = retained.slot.container(border=border)
            retained.border = border
        retained.path = context._path
        children = list(
            context.child_contexts(node.props.get("children"), slot="children", primitives=True)
        )
        for index, (child, child_context) in enumerate(children):
            if index == len(retained.children):
                retained.children.append(_RetainedPreview(retained.group.empty()))
            _draw_retained(retained.children[index], child_context, child, state, custom_names)
        for removed in retained.children[len(children) :]:
            removed.clear()
        return

    single = not isinstance(node, Element) or (not custom and node.type in _PREVIEW_SINGLE_ELEMENTS)
    same_path = retained.path == context._path
    if (
        same_path
        and not custom
        and type(retained.value) is type(node)
        and retained.value == node
        and (single or retained.state == state)
    ):
        return

    def draw() -> None:
        target = retained.slot if single else retained.slot.container()
        with target:
            context.draw(node)

    preserve = same_path and (retained.value is not None or retained.group is not None)
    success = _replace_preview_leaf(draw, retained.slot, context._errors, preserve=preserve)
    if success or not preserve:
        retained.path = context._path
        retained.value = node if success else None
        retained.state = state
        retained.group = retained.border = None
        retained.children.clear()


def _draw_stream_preview(
    body: DeltaGenerator,
    context: ComponentContext,
    frame: Frame,
    retained: _RetainedPreview | None,
) -> tuple[list[OpenUIError], _RetainedPreview | None]:
    root = frame.root
    factories = context._library.factories if isinstance(context._library, Library) else ()
    custom_names = frozenset(factories)
    if (
        root is None
        or (retained is None and not root.props.get("children"))
        or _preview_border(root, custom=root.type in custom_names) is None
    ):
        return _draw(body, context, frame, preview=True), None

    errors: list[OpenUIError] = []
    context._view.preview += 1
    fields = tuple(fields_in(root, context.runtime))
    context = replace(context, disabled=True, fields=fields, _errors=errors)
    ((node, child),) = context.child_contexts(root, slot="root")
    retained = retained or _RetainedPreview(body)
    _draw_retained(retained, child, node, frame.state, custom_names)
    return errors, retained


def _loading(statuses: dict[str, str]) -> list[str]:
    return [name for name, status in statuses.items() if status in ("loading", "refetching")]


def _finish(
    body,
    context: ComponentContext,
    *,
    on_error: ErrorHandler | None,
    on_errors: ErrorsHandler | None,
    debug: bool,
    interruption: OpenUIError | None = None,
) -> None:
    runtime = context.runtime
    view = context._view
    status = st.empty()
    pending, view.pending = view.pending, []

    async def settle() -> None:
        previewed = False

        def publish(frame: Frame) -> None:
            nonlocal previewed
            loading = _loading(runtime.tool_statuses())
            if loading:
                status.info("Loading " + ", ".join(loading) + "…", icon="⏳")
                if not previewed:
                    _draw(body, context, frame, preview=True)
                    previewed = True

        unsubscribe = runtime.subscribe(publish)
        try:
            runtime.start(schedule_timers=False)
            for operation in pending:
                result = operation()
                if inspect.isawaitable(result):
                    await result
            await runtime.wait_idle(include_events=True)
        finally:
            unsubscribe()

    asyncio.run(settle())
    frame = runtime.frame
    assert frame is not None
    component_errors = _draw(body, context, frame, preview=not frame.program.final)
    with status.container():
        for error in frame.errors:
            if error.severity == "warning":
                st.warning(error.message, icon="⚠️")
            else:
                st.error(error.message, icon="❌")
            name = error.statement_id
            if error.source == "query" and name and error.code != "query-cycle":
                st.button(
                    f"Retry {name}",
                    key=view.widget_key((), f"retry:{name}"),
                    on_click=view.pending.append,
                    args=(lambda name=name: runtime.retry_query(name),),
                )
        for name, phase in runtime.tool_statuses().items():
            if phase == "success":
                st.caption(f"✓ {name} · Complete")
        for url in view.links:
            st.link_button("Open link", url)
    if component_errors:
        frame = replace(frame, errors=(*frame.errors, *component_errors))
    _inspect(view, frame, debug=debug)
    current = (*runtime.diagnostics, *frame.errors) if frame.program.final else ()
    if on_error is not None:
        for issue in dict.fromkeys(current):
            if issue not in view.reported:
                on_error(issue)
    view.reported = current if on_error is not None else ()
    _report_errors(view, (*current, interruption) if interruption else current, on_errors)
    delay = runtime.query_refresh_in()
    if delay is not None:
        _schedule_refresh(runtime, delay)


def _inspect(view: _View, frame: Frame, *, debug: bool) -> None:
    runtime = view.runtime
    diagnostics = runtime.diagnostics
    if diagnostics:
        count = len(diagnostics)
        label = f"Parser diagnostics · {count} rejected statement{'s' if count != 1 else ''}"
        with st.expander(label):
            for diagnostic in diagnostics:
                st.text(f"{diagnostic.line}:{diagnostic.column}  {diagnostic.reason}")
    if debug:
        with st.expander("OpenUI debug"):
            st.caption("Source")
            st.code(runtime.source, language=None)
            summary = frame.summary()
            st.caption("Tree, state, tool status and errors")
            st.json(
                {
                    "tree": summary["root"],
                    "state": summary["state"],
                    "formValues": runtime.form_values(),
                    "tools": runtime.tool_statuses(),
                    "errors": [*summary["errors"], *map(asdict, diagnostics)],
                },
                expanded=False,
            )
            if view.trace:
                frames = list(view.trace)
                first, last = frames[0].number, frames[-1].number
                selected = (
                    st.slider(
                        "Stream preview frame",
                        first,
                        last,
                        last,
                        key=view.widget_key((), "debug:frame"),
                    )
                    if first < last
                    else first
                )
                selected_frame = frames[selected - first]
                st.caption(f"Preview frame {selected} · {selected_frame.elapsed:.3f} s")
                st.code(view.trace_source[: selected_frame.source_length], language=None)
                st.json(selected_frame.snapshot, expanded=False)


def _report_errors(view: _View, current: tuple[Issue, ...], handler: ErrorsHandler | None) -> None:
    if handler is not None and current != view.reported_list:
        handler(current)
    view.reported_list = current if handler is not None else ()


def _schedule_refresh(runtime: Runtime, delay: float) -> None:
    mounted = False

    @st.fragment(run_every=max(delay, 0.05))
    def refresh() -> None:
        nonlocal mounted
        if mounted and runtime.query_refresh_in() == 0:
            st.rerun()
        mounted = True

    refresh()


def render(
    source_or_runtime: str | Runtime,
    *,
    key: str,
    library: Library | LibrarySpec | None = None,
    tools: Tools | None = None,
    on_action: ActionHandler | None = None,
    on_error: ErrorHandler | None = None,
    on_errors: ErrorsHandler | None = None,
    debug: bool = False,
    theme: ThemeOverride | None = None,
) -> Runtime:
    """Render a program and return its runtime. Notify hosts when final-frame issues change."""
    supplied = source_or_runtime if isinstance(source_or_runtime, Runtime) else None
    view = _view(key, library, tools, supplied)
    if (
        not view.setup_error
        and isinstance(source_or_runtime, str)
        and view.requested_source != source_or_runtime
    ):
        if view.runtime.frame is None or view.runtime.source != source_or_runtime:
            view.links.clear()
            view.pending.clear()
            view.runtime.load(source_or_runtime)
        view.requested_source = source_or_runtime
    context = ComponentContext(view, library, on_action, (), resolve_theme(theme))
    _finish(st.empty(), context, on_error=on_error, on_errors=on_errors, debug=debug)
    return view.runtime


def stream(
    chunks: Iterable[str] | AsyncIterable[str],
    *,
    key: str,
    library: Library | LibrarySpec | None = None,
    tools: Tools | None = None,
    on_action: ActionHandler | None = None,
    on_error: ErrorHandler | None = None,
    on_errors: ErrorsHandler | None = None,
    debug: bool = False,
    theme: ThemeOverride | None = None,
) -> Runtime:
    """Render deltas and return the final runtime, or raise StreamError on interruption."""
    view = _view(key, library, tools, None)
    runtime = view.runtime
    context = ComponentContext(view, library, on_action, (), resolve_theme(theme))
    if view.setup_error:
        _finish(st.empty(), context, on_error=on_error, on_errors=on_errors, debug=debug)
        return runtime
    parser = StreamingParser(runtime.library)
    preview = replace(view, runtime=runtime.preview(), native_output=view.native_output.copy())
    preview_context = replace(context, _view=preview)
    body = st.empty()
    previous: Frame | None = None
    last_drawable: tuple[Program, str] | None = None
    retained: _RetainedPreview | None = None
    view.trace.clear()
    view.trace_source = ""
    started = monotonic()
    pending: Program | None = None
    next_preview = 0.0

    def publish_preview() -> None:
        nonlocal last_drawable, previous, next_preview, pending, retained
        next_preview = monotonic() + _PREVIEW_INTERVAL
        program, pending = pending, None
        assert program is not None
        frame = preview.runtime.load(program, source=parser.source)
        if frame.root is not None:
            last_drawable = program, parser.source
        if previous is None or (frame.root, frame.state) != (previous.root, previous.state):
            errors, retained = _draw_stream_preview(body, preview_context, frame, retained)
            previous = frame
            if debug:
                view.trace_source = parser.source
                snapshot = replace(frame, errors=(*frame.errors, *errors)).summary()
                view.trace.append(
                    _Preview(preview.preview, len(parser.source), monotonic() - started, snapshot)
                )

    def push(chunk: str) -> None:
        nonlocal pending
        if not isinstance(chunk, str):
            raise TypeError("OpenUI stream chunks must be strings.")
        pending = parser.push(chunk)
        if monotonic() >= next_preview:
            publish_preview()

    async def consume_async() -> None:
        iterator = aiter(chunks)
        end = object()
        while True:
            if pending is None:
                chunk = await anext(iterator, end)
            else:
                incoming = asyncio.ensure_future(anext(iterator, end))
                try:
                    done, _ = await asyncio.wait((incoming,), timeout=next_preview - monotonic())
                    if not done:
                        publish_preview()
                    chunk = await incoming
                finally:
                    if not incoming.done():
                        incoming.cancel()
                        await asyncio.gather(incoming, return_exceptions=True)
            if chunk is end:
                return
            push(chunk)

    def consume_sync() -> None:
        end = object()
        requests: Queue[bool] = Queue()
        incoming: Queue[tuple[Any, BaseException | None]] = Queue()

        def read_chunks() -> None:
            try:
                iterator = iter(chunks)
                while requests.get():
                    chunk = next(iterator, end)
                    incoming.put((chunk, None))
                    if chunk is end:
                        return
            except BaseException as exc:
                incoming.put((end, exc))

        # Only the producer runs off-thread. Keep the caller's Streamlit and
        # Python contexts available to generators that read session state.
        worker = Thread(target=copy_context().run, args=(read_chunks,), daemon=True)
        add_script_run_ctx(worker)
        worker.start()
        try:
            while True:
                requests.put(True)
                timeout = max(0.0, next_preview - monotonic()) if pending is not None else None
                try:
                    chunk, error = incoming.get(timeout=timeout)
                except Empty:
                    publish_preview()
                    chunk, error = incoming.get()
                if error is not None:
                    raise error
                if chunk is end:
                    return
                push(chunk)
        finally:
            requests.put(False)

    try:
        if isinstance(chunks, AsyncIterable):
            asyncio.run(consume_async())
        else:
            consume_sync()
    except (Exception, asyncio.CancelledError) as exc:
        issue = OpenUIError("stream", "stream-interrupted", str(exc))
        has_final_view = runtime.frame is not None and runtime.program.final
        if pending is not None and not has_final_view:
            publish_preview()
        view.preview = preview.preview
        if has_final_view:
            _finish(
                body,
                context,
                on_error=on_error,
                on_errors=on_errors,
                debug=debug,
                interruption=issue,
            )
        elif last_drawable is not None:
            if preview.runtime.frame is None or preview.runtime.frame.root is None:
                program, source = last_drawable
                preview.runtime = runtime.preview()
                frame = preview.runtime.load(program, source=source)
                _draw(body, preview_context, frame, preview=True)
                view.preview = preview.preview
            view.runtime = preview.runtime
            view.native_output = preview.native_output
        elif runtime.frame is not None:
            _draw(body, context, runtime.frame, preview=True)
        if not has_final_view:
            _report_errors(view, (issue,), on_errors)
        if on_error is not None:
            on_error(issue)
        fallback = view.runtime if view.runtime.frame is not None else None
        raise StreamError(str(exc) or type(exc).__name__, fallback) from exc
    view.preview = preview.preview
    view.links.clear()
    view.pending.clear()
    for path, output in preview.native_output.items():
        view.native_output.setdefault(path, output)
    runtime.load(parser.end(), source=parser.source)
    view.requested_source = None
    # Streamlit 1.40 can merge queued updates at the same path, retaining preview
    # children. Give the final layout its own slot even when the stream is fast.
    body.empty()
    _finish(st.empty(), context, on_error=on_error, on_errors=on_errors, debug=debug)
    return runtime
