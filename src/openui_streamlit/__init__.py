"""Native Streamlit rendering for OpenUI Lang."""

from typing import TYPE_CHECKING

from .lang import Runtime
from .library import Library, library_spec, prompt

if TYPE_CHECKING:
    from ._render import ComponentContext, render, stream

__all__ = ["ComponentContext", "Library", "Runtime", "library_spec", "prompt", "render", "stream"]


def __getattr__(name: str):
    if name in {"ComponentContext", "render", "stream"}:
        from . import _render

        return getattr(_render, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
