"""Native mappings for the OpenUI component library."""

from __future__ import annotations

import hashlib
import inspect
from collections import Counter
from collections.abc import Callable, Mapping
from contextlib import nullcontext
from dataclasses import replace
from html import escape
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

import streamlit as st
from streamlit.errors import StreamlitAPIException

from .lang import Action, ActionStep, Binding, Element
from .lang.values import string

if TYPE_CHECKING:
    from ._render import ComponentContext

Props = Mapping[str, Any]
Renderer = Callable[["ComponentContext", Props], None]
COMPONENTS: dict[str, Renderer] = {}
IMAGE_ALT_TEXT = "alt" in inspect.signature(st.image).parameters
STATEFUL_TABS = "on_change" in inspect.signature(st.tabs).parameters
STATEFUL_EXPANDER = "on_change" in inspect.signature(st.expander).parameters
FLEX_OPTIONS = inspect.signature(st.container).parameters
STACK_GAPS = {
    "none": None,
    "xs": "xxsmall",
    "s": "xsmall",
    "m": "small",
    "l": "medium",
    "xl": "large",
    "2xl": "xlarge",
}
COLUMN_GAPS = {"l": "medium", "xl": "large", "2xl": "large"}
VERTICAL_ALIGNMENT = {"center": "center", "end": "bottom"}


def web_url(value: Any) -> str | None:
    if not isinstance(value, str) or any(ch.isspace() or ord(ch) < 32 for ch in value):
        return None
    try:
        parsed = urlsplit(value)
        if parsed.scheme in ("http", "https") and parsed.hostname:
            return value
    except ValueError:
        pass
    return None


def _plain_markdown(value: str) -> str:
    return "".join(f"\\{char}" if char in r"\[]*_`!" else char for char in value)


def component(*names: str):
    def register(renderer: Renderer) -> Renderer:
        COMPONENTS.update({name: renderer for name in names})
        return renderer

    return register


def layout(
    context: ComponentContext,
    value: Any,
    *,
    slot: str,
    row: bool = False,
    primitives: bool = False,
    gap: str = "small",
    vertical_alignment: str = "top",
) -> None:
    children = list(context.child_contexts(value, slot=slot, primitives=primitives))
    if row and len(children) > 1:
        columns = st.columns(len(children), gap=gap, vertical_alignment=vertical_alignment)
        for column, (node, child) in zip(columns, children, strict=True):
            with column:
                child.draw(node)
    else:
        for node, child in children:
            child.draw(node)


@component("Stack")
def stack(context: ComponentContext, props: Props) -> None:
    row = props.get("direction") == "row"
    children = props.get("children")
    gap, align, justify = props.get("gap", "m"), props.get("align"), props.get("justify")
    if "horizontal" not in FLEX_OPTIONS or (
        not row and not {"gap", "align", "justify"}.intersection(props)
    ):
        layout(
            context,
            children,
            slot="children",
            row=row,
            primitives=True,
            gap=COLUMN_GAPS.get(gap, "small"),
            vertical_alignment=VERTICAL_ALIGNMENT.get(align, "top"),
        )
        return
    wrap = bool(props.get("wrap"))
    horizontal = {"center": "center", "end": "right"}.get(justify if row else align, "left")
    vertical = VERTICAL_ALIGNMENT.get(align if row else justify, "top")
    if justify == "between" and not wrap:
        if row:
            horizontal = "distribute"
        else:
            vertical = "distribute"
    if row and align == "stretch":
        vertical = "distribute"
    options = {
        "horizontal": row,
        "horizontal_alignment": horizontal,
        "vertical_alignment": vertical,
        "gap": STACK_GAPS.get(gap, "small")
        if "wrap" in FLEX_OPTIONS
        else (None if gap == "none" else COLUMN_GAPS.get(gap, "small")),
    }
    if row and "wrap" in FLEX_OPTIONS:
        options["wrap"] = wrap
    with st.container(**options):
        layout(context, children, slot="children", primitives=True)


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


BUTTON_SIZES = {
    "extra-small": (26, 8, 12),
    "small": (32, 12, 14),
    "medium": (40, 16, 16),
    "large": (48, 20, 18),
}


def _button_container(context: ComponentContext, props: Props):
    size = BUTTON_SIZES.get(props.get("size"))
    destructive = props.get("type") == "destructive"
    if not size and not destructive:
        return nullcontext()

    # Keep host keys and program text out of CSS, including during streaming previews.
    digest = hashlib.sha256(context.widget_key("button").encode()).hexdigest()
    # Streamlit 1.40 truncates container CSS classes at the first hyphen.
    key = f"openui_button_{digest}"
    control = f".st-key-{key} :is(button, a)"
    rules = []
    if size:
        height, padding, font = size
        rules.append(
            f"{control} {{min-height: {height}px; padding: 0 {padding}px;}}"
            f"{control}, {control} p {{font-size: {font}px; line-height: 1.25;}}"
        )
    if destructive:
        rules.append(
            f"{control} {{background-color: #b42318; border-color: #b42318; color: white;}}"
            f"{control}:hover {{background-color: #912018; border-color: #912018; color: white;}}"
        )
    st.html(f"<style>{''.join(rules)}</style>")
    options = {"width": "content"} if "width" in FLEX_OPTIONS else {}
    return st.container(key=key, **options)


@component("Button", "IconButton", "FollowUpItem")
def button(context: ComponentContext, props: Props) -> None:
    label = string(props.get("label", props.get("name", props.get("text"))))
    with _button_container(context, props):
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


@component("Callout", "TextCallout")
def callout(context: ComponentContext, props: Props) -> None:
    if context.read(props.get("visible", True)) is False:
        return
    title, description = props.get("title"), props.get("description")
    message = "\n\n".join(text for text in (f"**{title}**" if title else "", description) if text)
    if message:
        display, icon = {
            "error": (st.error, "❌"),
            "danger": (st.error, "❌"),
            "warning": (st.warning, "⚠️"),
            "success": (st.success, "✅"),
        }.get(props.get("variant"), (st.info, "ℹ️"))
        display(message, icon=icon)


def _image(src: Any, alt: Any = None) -> None:
    if url := web_url(src):
        description = "Image" if alt is None else string(alt)
        if IMAGE_ALT_TEXT:
            st.image(url, alt=description)
        else:
            st.html(
                f'<img src="{escape(url)}" alt="{escape(description)}" '
                'style="max-width:100%;height:auto" loading="lazy">'
            )
    elif alt:
        st.caption(alt)


@component("Image", "ImageBlock")
def image(context: ComponentContext, props: Props) -> None:
    _image(props.get("src"), props.get("alt"))


@component("ImageGallery")
def gallery(context: ComponentContext, props: Props) -> None:
    images = [item for item in props.get("images", ()) if item is not None]
    for offset in range(0, len(images), 3):
        row = images[offset : offset + 3]
        for pane, item in zip(st.columns(len(row)), row, strict=True):
            with pane:
                _image(item.get("src"), item.get("alt"))
                if details := item.get("details"):
                    st.caption(details)


@component("CodeBlock")
def code(context: ComponentContext, props: Props) -> None:
    st.code(props.get("codeString", ""), language=props.get("language"))


@component("Separator")
def separator(context: ComponentContext, props: Props) -> None:
    st.divider()


@component("Tabs", "Accordion")
def panels(context: ComponentContext, props: Props) -> None:
    items = list(context.child_contexts(props.get("items"), slot="items"))
    if not items:
        return
    labels = [
        node.props.get("trigger") or node.props.get("value") or "Details" for node, _ in items
    ]
    assert context.node is not None
    if context.node.type == "Tabs":
        paths = [child._path for _, child in items]
        for index, pane in _tab_panes(context, labels, paths, "Tabs"):
            with pane:
                node, child = items[index]
                child.draw(node)
    else:
        for label, (node, child) in zip(labels, items, strict=True):
            _accordion_item(child, node, label)


def _tab_panes(context: ComponentContext, labels: list[str], identities: list, name: str):
    navigation = context._view.navigation
    key = context.widget_key("tabs")
    state_key = context._view.widget_key(context._path, "selected-tab")
    # Streamlit stores the rendered label. Retain the OpenUI identity so a label
    # change or a newly resolved pane can move an existing selection.
    by_label = {}
    for label, identity in zip(labels, identities, strict=True):
        unique = label
        suffix = 2
        while unique in by_label:
            unique = f"{label} ({suffix})"
            suffix += 1
        by_label[unique] = identity
    labels = list(by_label)
    selected = next(
        (label for label, identity in by_label.items() if identity == navigation.get(state_key)),
        labels[0],
    )

    def change() -> None:
        navigation[state_key] = by_label[st.session_state[key]]

    if STATEFUL_TABS:
        if not context.disabled and st.session_state.get(key) != selected:
            st.session_state[key] = selected
        yield from enumerate(
            st.tabs(
                labels,
                default=selected,
                key=key,
                on_change="ignore" if context.disabled else change,
            )
        )
    else:
        st.session_state[key] = selected
        current = st.radio(
            name,
            labels,
            key=key,
            horizontal=True,
            label_visibility="collapsed",
            on_change=None if context.disabled else change,
            disabled=context.disabled,
        )
        yield labels.index(current), st.container()


def _accordion_item(context: ComponentContext, node: Element, label: str) -> None:
    navigation = context._view.navigation
    key = context.widget_key("expander")
    state_key = context._view.widget_key(context._path, "expanded")
    expanded = navigation.get(state_key, False)

    def change() -> None:
        navigation[state_key] = st.session_state[key]

    if STATEFUL_EXPANDER:
        if not context.disabled and st.session_state.get(key) != expanded:
            st.session_state[key] = expanded
        with st.expander(
            label, expanded=expanded, key=key, on_change="ignore" if context.disabled else change
        ):
            context.draw(node)
    else:
        st.session_state[key] = expanded
        if st.toggle(
            label,
            key=key,
            on_change=None if context.disabled else change,
            disabled=context.disabled,
        ):
            context.draw(node)


@component("TabItem", "AccordionItem")
def content(context: ComponentContext, props: Props) -> None:
    context.children(props.get("content"), slot="content")


@component("Carousel")
def carousel(context: ComponentContext, props: Props) -> None:
    slides = props.get("children", ())
    if not slides:
        return
    labels = [f"Page {index + 1}" for index in range(len(slides))]
    occurrences: Counter[str] = Counter()
    groups = [
        list(context.child_contexts(slide, slot="slides", occurrences=occurrences))
        for slide in slides
    ]
    identities = [
        group[0][1]._path if group else ("empty-slide", index) for index, group in enumerate(groups)
    ]
    for index, pane in _tab_panes(context, labels, identities, "Pages"):
        with pane, st.container(border=True):
            for node, child in groups[index]:
                child.draw(node)


@component("Text", "BoldText", "Label", "IconText", "ImageText", "ImageTextLarge")
def text(context: ComponentContext, props: Props) -> None:
    assert context.node is not None
    kind = context.node.type
    value = string(props.get("title", props.get("value", props.get("text"))))
    subtitle = props.get("subtitle", props.get("subtext"))
    if kind in {"ImageText", "ImageTextLarge"}:
        _image(props.get("src"), props.get("alt") or value)
    if kind == "IconText":
        context.children(props.get("icon"), slot="icon")
    if value:
        if kind == "BoldText" or props.get("bold"):
            st.markdown(f"**{value}**")
        else:
            st.text(value)
    if subtitle:
        st.caption(subtitle)


@component("Icon")
def icon(context: ComponentContext, props: Props) -> None:
    name = string(props.get("name")).lower()
    material = {
        "alert-circle": "error",
        "arrow-down": "arrow_downward",
        "arrow-up": "arrow_upward",
        "bar-chart": "bar_chart",
        "calendar": "calendar_today",
        "check": "check",
        "circle-check": "check_circle",
        "clock": "schedule",
        "download": "download",
        "external-link": "open_in_new",
        "globe": "language",
        "help-circle": "help",
        "home": "home",
        "info": "info",
        "mail": "mail",
        "plus": "add",
        "search": "search",
        "settings": "settings",
        "star": "star",
        "trending-down": "trending_down",
        "trending-up": "trending_up",
        "users": "group",
        "x": "close",
    }.get(name)
    if material:
        st.markdown(f":material/{material}:")
    elif name:
        st.caption(name.replace("-", " "))


def _tag(value: Any, variant: Any = None) -> None:
    text = _plain_markdown(string(value))
    if text:
        color, icon = {
            "info": ("blue", "ℹ️"),
            "success": ("green", "✅"),
            "warning": ("orange", "⚠️"),
            "danger": ("red", "❌"),
        }.get(variant, ("gray", ""))
        if icon:
            text = f"{icon} {text}"
        st.markdown(f":{color}-badge[{text}]")


@component("Tag")
def tag(context: ComponentContext, props: Props) -> None:
    _tag(props.get("text"), props.get("variant"))


@component("TagBlock")
def tags(context: ComponentContext, props: Props) -> None:
    labels = [
        f":gray-badge[{_plain_markdown(string(value))}]"
        for value in props.get("tags", [])
        if value is not None
    ]
    if labels:
        st.markdown(" ".join(labels))


@component("MetricIndicatorInline", "MetricIndicatorWithStrikethrough", "Metric")
def metric(context: ComponentContext, props: Props) -> None:
    trend = props.get("trend") or {}
    delta = None
    if isinstance(trend, dict) and trend.get("value") is not None:
        sign = "-" if trend.get("direction") == "down" else "+"
        delta = sign + string(abs(trend["value"]))
    label = props.get("label") or props.get("subtext") or "Value"
    st.metric(label, string(props.get("value")), delta=delta)
    if previous := props.get("previousValue"):
        st.caption(f"Previous · ~~{previous}~~")


@component("EntityList")
def entities(context: ComponentContext, props: Props) -> None:
    header, footer = props.get("header"), props.get("footer")
    for row in (header, *props.get("rows", ()), footer):
        if not isinstance(row, Mapping):
            continue
        left, right = st.columns(2)
        for key, column in (("left", left), ("right", right)):
            label = string(row.get(key))
            if row is header or row is footer:
                column.markdown(f"**{_plain_markdown(label)}**")
            else:
                column.text(label)


@component("Steps", "ListBlock")
def listings(context: ComponentContext, props: Props) -> None:
    assert context.node is not None
    steps = context.node.type == "Steps"
    for index, (node, child) in enumerate(context.child_contexts(props.get("items"), slot="items")):
        item = node.props
        if steps or props.get("variant", "number") == "number":
            item = {**item, "title": f"{index + 1}. {item.get('title', '')}"}
        child.draw(replace(node, props=item))


@component(
    "ListItem",
    "StepsItem",
    "SelectItem",
    "RadioItem",
    "CheckBoxItem",
    "SwitchItem",
    "ChipItem",
    "OptionCard",
)
def item(context: ComponentContext, props: Props) -> None:
    if graphic := props.get("image"):
        _image(graphic.get("src"), graphic.get("alt"))
    context.children(props.get("topContent", props.get("icon")), slot="image")
    title = props.get("title", props.get("label", props.get("value", props.get("name"))))
    if title:
        st.markdown(f"**{_plain_markdown(title)}**")
    if subtitle := props.get("subtitle", props.get("details", props.get("description"))):
        st.caption(subtitle)
    if action := props.get("action"):
        context.button(props.get("actionLabel") or title or "Open", action, primary=False)


@component("FollowUpBlock")
def followups(context: ComponentContext, props: Props) -> None:
    context.children(props.get("items"), slot="items")


@component(
    "SnippetCardItem", "OverviewCardItem", "ContextCardItem", "CompositeCardItem", "VisualCardItem"
)
def card_item(context: ComponentContext, props: Props) -> None:
    with st.container(border=True):
        _image(props.get("bgImageSrc"), props.get("bgImageAlt"))
        for slot in ("lhs", "rhs", "top", "bottom", "header", "title", "body", "tag"):
            entry = props.get(slot)
            if isinstance(entry, str):
                st.markdown(f"**{_plain_markdown(entry)}**" if slot == "title" else entry)
            else:
                context.children(entry, slot=slot)
        for key, entry in props.get("footer", {}).items():
            context.children(entry, slot=f"footer:{key}")


@component(
    "SnippetCardBlock",
    "OverviewCardBlock",
    "ContextCardBlock",
    "CompositeCardBlock",
    "VisualCardBlock",
)
def cards(context: ComponentContext, props: Props) -> None:
    items = list(context.child_contexts(props.get("items"), slot="items"))
    carousel = props.get("layout") == "carousel"
    if carousel and items:
        labels = [f"Card {index + 1}" for index in range(len(items))]
        panes = _tab_panes(context, labels, [child._path for _, child in items], "Cards")
    else:
        panes = enumerate(
            column
            for offset in range(0, len(items), 3)
            for column in st.columns(min(3, len(items) - offset))
        )
    for index, pane in panes:
        node, child = items[index]
        with pane:
            child.draw(node)
            if action := props.get("action"):
                child.button("View details", _item_action(action, node, index), primary=False)


def _item_action(action: Any, node: Element, index: int) -> Any:
    if not isinstance(action, Action):
        return action
    props = node.props
    title = props.get("title", props.get("top", props.get("header", props.get("body"))))
    if isinstance(title, Element):
        title = title.props.get("title", title.props.get("text", title.props.get("value")))
    details = {"itemIndex": index, "itemId": props.get("id"), "itemTitle": title}
    details = {key: value for key, value in details.items() if value is not None}
    steps = []
    for step in action.steps:
        if step.name == "ToAssistant":
            existing = step.args[1] if len(step.args) > 1 else {}
            existing = dict(existing) if isinstance(existing, Mapping) else {"context": existing}
            step = ActionStep(step.name, (step.args[0], {**existing, **details}), step.params)
        steps.append(step)
    return Action(tuple(steps))


@component("Modal")
def modal(context: ComponentContext, props: Props) -> None:
    binding = props.get("open")
    if context.read(binding) is not True:
        return
    title = props.get("title") or "Details"
    # Native dialog widgets rerun a fragment. Re-enter the main script so
    # actions inside the dialog can also update the rest of the OpenUI frame.
    drawn = False
    dismissed_key = context.widget_key("dismissed")
    if st.session_state.get(dismissed_key):
        return

    def dismiss() -> None:
        if isinstance(binding, Binding):
            context.runtime.set_state(binding.name, False)
        else:
            st.session_state[dismissed_key] = True

    def draw(show_close: bool = True) -> None:
        nonlocal drawn
        if drawn:
            st.rerun()
        drawn = True
        context.children(props.get("children"), slot="children")
        if show_close:
            st.button(
                "Close dialog",
                key=context.widget_key("close"),
                on_click=dismiss,
                disabled=context.disabled,
            )

    if not context.disabled:
        options = {"width": "large" if props.get("size") == "lg" else "small"}
        if "on_dismiss" in inspect.signature(st.dialog).parameters:
            options["on_dismiss"] = dismiss
        try:
            st.dialog(title, **options)(draw)(show_close="on_dismiss" not in options)
            return
        except StreamlitAPIException as error:
            if "only one dialog" not in str(error).lower():
                raise
    with st.expander(title, expanded=True):
        draw()
