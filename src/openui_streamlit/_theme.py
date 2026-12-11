"""Resolve chart colors and theme options for native Streamlit views."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

import streamlit as st

ThemeOverride = Literal["light", "dark"] | Mapping[str, str]


@dataclass(frozen=True)
class Theme:
    """The host theme and per-view chart colors exposed to custom components."""

    base: str
    primary_color: str | None
    text_color: str | None
    background_color: str
    categorical_colors: tuple[str, ...]
    override_chart_style: bool

    @property
    def uses_native_charts(self) -> bool:
        return not self.override_chart_style and self.primary_color is None


def _option(base: str, name: str):
    try:
        per_mode = st.get_option(f"theme.{base}.{name}")
    except RuntimeError:
        per_mode = None
    if per_mode is not None:
        return per_mode
    try:
        return st.get_option(f"theme.{name}")
    except RuntimeError:
        return None


def resolve_theme(theme: ThemeOverride | None) -> Theme:
    overrides = {"base": theme} if isinstance(theme, str) else theme or {}
    active = getattr(getattr(st.context, "theme", None), "type", None)
    configured_base = st.get_option("theme.base")
    host_base = next(
        (mode for mode in (active, configured_base) if mode in ("light", "dark")), None
    )
    base = overrides.get("base", host_base or "light")
    if base not in ("light", "dark"):
        raise ValueError("Theme base must be 'light' or 'dark'.")
    dark = base == "dark"
    override_style = bool({"base", "textColor", "backgroundColor"} & overrides.keys())

    def color(name: str, default: str | None = None):
        if name in overrides:
            return overrides[name]
        if base == (host_base or "light"):
            return _option(base, name) or default
        return default

    primary = color("primaryColor")
    configured = _option(base, "chartCategoricalColors") if base == (host_base or "light") else None
    # Keep alternate series legible against the selected background.
    palette = (
        ("#60a5fa", "#fbbf24", "#34d399", "#f472b6", "#a78bfa", "#22d3ee", "#fb923c")
        if dark
        else ("#2563eb", "#a64f00", "#067d61", "#b31e69", "#7040a0", "#067789", "#bc3434")
    )
    categorical = tuple(configured or palette) if override_style or primary else ()
    if primary:
        categorical = tuple(dict.fromkeys([primary, *categorical]))
    text_fallback = ("#fafafa" if dark else "#31333f") if host_base or override_style else None
    return Theme(
        base=base,
        primary_color=primary,
        text_color=color("textColor", text_fallback),
        background_color=color("backgroundColor", "#0e1117" if dark else "#ffffff"),
        categorical_colors=categorical,
        override_chart_style=override_style,
    )
