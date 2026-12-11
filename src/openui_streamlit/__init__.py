"""Native Streamlit rendering for OpenUI Lang."""

from typing import TYPE_CHECKING

from .lang import Runtime
from .library import Library, library_spec, prompt
from .llm import LLM

if TYPE_CHECKING:
    from ._chat import chat
    from ._render import ComponentContext, StreamError, render, stream

__all__ = [
    "LLM",
    "ComponentContext",
    "Library",
    "Runtime",
    "StreamError",
    "chat",
    "library_spec",
    "prompt",
    "render",
    "stream",
]


def __getattr__(name: str):
    if name == "chat":
        from ._chat import chat

        return chat
    if name in {"ComponentContext", "StreamError", "render", "stream"}:
        from . import _render

        return getattr(_render, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
