"""Stage Streamlit deltas until a native renderer completes."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from functools import lru_cache
from threading import get_ident

from streamlit.proto.ForwardMsg_pb2 import ForwardMsg
from streamlit.runtime.scriptrunner import get_script_run_ctx

NativeOutput = tuple[ForwardMsg, ...]


@dataclass
class StagedMessages:
    _enqueue: Callable[[ForwardMsg], None]
    messages: list[ForwardMsg] = field(default_factory=list)
    _thread: int = field(default_factory=get_ident)

    def capture(self, message: ForwardMsg) -> None:
        if get_ident() == self._thread:
            self.messages.append(message)
        else:
            self._enqueue(message)

    def publish(self) -> None:
        for message in self.messages:
            self._enqueue(message)

    def _container(self) -> ForwardMsg | None:
        return next(
            (message for message in self.messages if message.delta.HasField("add_block")),
            None,
        )

    def snapshot(self) -> NativeOutput:
        container = self._container()
        if container is None:
            return ()
        path = tuple(container.metadata.delta_path)
        output = []
        for message in self.messages:
            if not message.HasField("delta"):
                continue
            target = tuple(message.metadata.delta_path)
            if len(target) <= len(path) or target[: len(path)] != path:
                continue
            copy = ForwardMsg()
            copy.CopyFrom(message)
            del copy.metadata.delta_path[: len(path)]
            output.append(copy)
        return tuple(output)

    def restore(self, output: NativeOutput) -> None:
        container = self._container()
        if container is None or not output:
            return
        self._enqueue(container)
        path = tuple(container.metadata.delta_path)
        for message in output:
            restored = ForwardMsg()
            restored.CopyFrom(message)
            restored.metadata.delta_path[:0] = path
            element = restored.delta.new_element
            kind = element.WhichOneof("type")
            if kind is not None:
                payload = getattr(element, kind)
                if hasattr(payload, "disabled"):
                    payload.disabled = True
                elif getattr(payload, "id", ""):
                    # A replayed widget has no registered callback in this run.
                    continue
            self._enqueue(restored)


@lru_cache(maxsize=1)
def _supports_replay(message_type: type[ForwardMsg]) -> bool:
    """Probe the protobuf operations needed to relocate a saved subtree."""
    try:
        probe = message_type()
        probe.CopyFrom(message_type())
        probe.HasField("delta")
        probe.delta.HasField("add_block")
        probe.delta.new_element.WhichOneof("type")
        path = probe.metadata.delta_path
        path[:0] = (0, 1)
        del path[:1]
        return tuple(path) == (1,)
    except (AttributeError, TypeError, ValueError, NotImplementedError):
        return False


@contextmanager
def stage_messages() -> Iterator[StagedMessages | None]:
    # Intercept before Streamlit hashes messages, so snapshots can be moved to
    # a new delta path. Streamlit 1.40 and 1.68 both route deltas through enqueue.
    script = get_script_run_ctx(suppress_warning=True)
    enqueue = getattr(script, "enqueue", None)
    attributes = getattr(script, "__dict__", None)
    if not callable(enqueue) or attributes is None or not _supports_replay(ForwardMsg):
        yield None
        return

    stage = StagedMessages(enqueue)
    previous = attributes.get("enqueue")
    try:
        script.enqueue = stage.capture
    except (AttributeError, TypeError):
        yield None
        return

    try:
        yield stage
    finally:
        if previous is None:
            del script.enqueue
        else:
            script.enqueue = previous
