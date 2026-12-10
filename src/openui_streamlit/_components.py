"""Native mappings for the OpenUI component library."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import TYPE_CHECKING, Any

import streamlit as st

from .lang.values import string

if TYPE_CHECKING:
    from ._render import ComponentContext

Props = Mapping[str, Any]
Renderer = Callable[["ComponentContext", Props], None]
COMPONENTS: dict[str, Renderer] = {}


def component(*names: str):
    def register(renderer: Renderer) -> Renderer:
        COMPONENTS.update({name: renderer for name in names})
        return renderer

    return register


def layout(context: ComponentContext, value: Any, *, slot: str, row: bool = False) -> None:
    children = list(context.child_contexts(value, slot=slot))
    if row and len(children) > 1:
        for column, (node, child) in zip(st.columns(len(children)), children, strict=True):
            with column:
                child.draw(node)
    else:
        for node, child in children:
            child.draw(node)


@component("Stack")
def stack(context: ComponentContext, props: Props) -> None:
    layout(context, props.get("children"), slot="children", row=props.get("direction") == "row")


@component("Card")
def card(context: ComponentContext, props: Props) -> None:
    with st.container(border=props.get("variant", "card") != "clear"):
        stack(context, props)


@component("CardHeader", "InlineHeader")
def heading(context: ComponentContext, props: Props) -> None:
    if title := props.get("title", props.get("heading")):
        st.subheader(title)
    if subtitle := props.get("subtitle", props.get("description")):
        st.caption(subtitle)


@component("TextContent", "MarkDownRenderer")
def markdown(context: ComponentContext, props: Props) -> None:
    text = string(props.get("text", props.get("textMarkdown")))
    match props.get("size"):
        case "large-heavy":
            st.markdown(f"### {text}")
        case "large" | "small-heavy":
            st.markdown(f"**{text}**")
        case "small":
            st.caption(text)
        case _:
            st.markdown(text)


@component("Button", "IconButton", "FollowUpItem")
def button(context: ComponentContext, props: Props) -> None:
    label = string(props.get("label", props.get("name", props.get("text"))))
    context.button(
        label or "Continue",
        props.get("action", props.get("share")),
        primary=props.get("variant", "primary") == "primary",
    )


@component("Buttons")
def buttons(context: ComponentContext, props: Props) -> None:
    layout(
        context, props.get("buttons"), slot="buttons", row=props.get("direction", "row") == "row"
    )
