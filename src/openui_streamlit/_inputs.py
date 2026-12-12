"""Streamlit widgets with OpenUI-shaped field values and inline validation."""

from __future__ import annotations

import math
from collections.abc import Callable, Iterator, Mapping
from dataclasses import replace
from datetime import date
from typing import TYPE_CHECKING, Any

import streamlit as st

from ._components import Props
from .lang import Element, Field, Runtime, validate_field
from .lang.values import string

if TYPE_CHECKING:
    from ._render import ComponentContext

INPUTS = {
    "Input",
    "TextArea",
    "Select",
    "RadioGroup",
    "Chips",
    "OptionCards",
    "DatePicker",
    "Slider",
    "CheckBoxGroup",
    "SwitchGroup",
}
_OPTION_TYPES = {
    "CheckBoxGroup": "CheckBoxItem",
    "SwitchGroup": "SwitchItem",
    "Select": "SelectItem",
    "RadioGroup": "RadioItem",
    "Chips": "ChipItem",
    "OptionCards": "OptionCard",
}


def _options(kind: str, props: Props) -> Iterator[Props]:
    item_type = _OPTION_TYPES[kind]
    key = "name" if kind in {"CheckBoxGroup", "SwitchGroup"} else "value"
    for item in props.get("items") or ():
        if (
            isinstance(item, Element)
            and item.type == item_type
            and isinstance(item.props.get(key), str)
            and not item.props.get("disabled")
        ):
            yield item.props


def _slider_limits(props: Props) -> tuple[float, float, float]:
    lower, upper = sorted((float(props.get("min", 0)), float(props.get("max", 1))))
    step = float(props.get("step") or (1 if props.get("variant") == "discrete" else 0.01))
    if not (math.isfinite(step) and step > 0):
        step = 1
    return lower, upper, step


def _field(kind: str, props: Props) -> Field:
    value = props.get("value", props.get("defaultValue"))
    if value is None and kind == "Slider":
        lower, _, _ = _slider_limits(props)
        value = [lower]
    if value is None and kind in {"CheckBoxGroup", "SwitchGroup"}:
        value = {item["name"]: bool(item.get("defaultChecked")) for item in _options(kind, props)}
    return Field(string(props.get("name")), kind.lower(), value, props.get("rules"))


def fields_in(value: Any, runtime: Runtime) -> Iterator[Field]:
    """Collect fields reachable in the current scope, excluding nested forms."""
    if isinstance(value, Element):
        if value.type == "Form" or (
            value.type == "Modal" and not runtime.read(value.props.get("open"))
        ):
            return
        if value.type in INPUTS:
            try:
                field = _field(value.type, value.props)
            except (TypeError, ValueError, OverflowError):
                # Drawing the widget reports invalid props at its component boundary.
                return
            yield field
        else:
            yield from fields_in(value.props, runtime)
    elif isinstance(value, Mapping):
        yield from fields_in(list(value.values()), runtime)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from fields_in(item, runtime)


def _widget(
    context: ComponentContext,
    fn: Callable,
    label: str,
    current: Any,
    changed: Callable[[Any], None],
    *,
    part: str = "input",
    **options: Any,
) -> None:
    key = context.widget_key(part)
    # OpenUI owns the value. This also applies an @Set or @Reset before the
    # widget is instantiated, including when several inputs share a binding.
    st.session_state[key] = current

    def update() -> None:
        changed(st.session_state[key])

    fn(
        label,
        key=key,
        disabled=context.disabled,
        on_change=None if context.disabled else update,
        **options,
    )


def _as_date(value: Any) -> date | None:
    if isinstance(value, str):
        try:
            return date.fromisoformat(value[:10])
        except ValueError:
            return None
    return None


def _single_date(value: date | None) -> str | None:
    return value.isoformat() if value is not None else None


def _calendar(context, label, value, changed, help_text, *, is_range):
    if not is_range:
        _widget(
            context,
            st.date_input,
            label,
            _as_date(value),
            lambda day: changed(_single_date(day)),
            value=None,
            help=help_text,
        )
        return
    dates = dict(value) if isinstance(value, dict) else {}

    def edited(part, day):
        updated = {**dates, part: _single_date(day)}
        changed({key: val for key, val in updated.items() if val is not None} or None)

    for column, part in zip(st.columns(2), ("from", "to"), strict=True):
        with column:
            _widget(
                context,
                st.date_input,
                f"{label} — {part}",
                _as_date(dates.get(part)),
                lambda day, part=part: edited(part, day),
                value=None,
                help=help_text,
                part=part,
            )


def _input(context: ComponentContext, props: Props) -> None:
    assert context.node is not None
    kind = context.node.type
    field = _field(kind, props)
    runtime = context.runtime
    value = runtime.read_field(field, form=context.form)
    label = (
        context.label.strip() or string(props.get("label")).strip() or field.name.strip() or kind
    )
    help_text = context.help.strip() or None

    def changed(new: Any) -> None:
        runtime.write_field(field, new, form=context.form)

    if kind in {"Input", "TextArea"}:
        placeholder = string(props.get("placeholder")) or None
        if kind == "TextArea":
            kwargs = {"height": max(68, min(600, int(props.get("rows") or 3) * 22 + 24))}
            fn = st.text_area
        else:
            kwargs = {"type": "password" if props.get("type") == "password" else "default"}
            fn = st.text_input
        _widget(
            context,
            fn,
            label,
            string(value),
            changed,
            help=help_text,
            placeholder=placeholder,
            **kwargs,
        )
    elif kind == "DatePicker":
        _calendar(context, label, value, changed, help_text, is_range=props.get("mode") == "range")
    elif kind == "Slider":
        lower, upper, step = _slider_limits(props)
        values = [item for item in value if item is not None] if isinstance(value, list) else []
        values = [max(lower, min(upper, float(item))) for item in values[:2]] or [lower]
        selected = values[0] if len(values) == 1 else tuple(sorted(values))
        if lower == upper:
            st.caption(f"{label} · {lower:g}")
        else:
            _widget(
                context,
                st.slider,
                label,
                selected,
                lambda val: changed(list(val) if isinstance(val, tuple) else [val]),
                min_value=lower,
                max_value=upper,
                step=step,
                help=help_text,
            )
    elif kind in {"CheckBoxGroup", "SwitchGroup"}:
        _checks(context, props, kind, label, value, changed, help_text)
    else:
        _selection(context, props, kind, label, value, changed, help_text)

    if not context.disabled and (error := validate_field(value, field.rules)):
        st.error(f"{label}: {error}", icon="⚠️")


def _checks(context, props, kind, label, value, changed, help_text):
    st.markdown(f"**{label}**")
    values = dict(value) if isinstance(value, dict) else {}
    options = list(_options(kind, props))
    defaults = {item["name"]: bool(item.get("defaultChecked")) for item in options}
    values = {**defaults, **values}
    fn = st.toggle if kind == "SwitchGroup" else st.checkbox
    for item in options:
        name = item["name"]
        _widget(
            context,
            fn,
            string(item.get("label")).strip() or name.strip() or label,
            values[name],
            lambda checked, name=name: changed({**values, name: checked}),
            part=f"check:{name}",
            help=item.get("description") or help_text,
        )


def _selection(context, props, kind, label, value, changed, help_text):
    options = {
        item["value"]: item.get("label") or item.get("title") or item["value"]
        for item in _options(kind, props)
    }
    kwargs = {"options": list(options), "format_func": options.__getitem__, "help": help_text}
    if kind in {"Chips", "OptionCards"} and props.get("type") == "multiple":
        selected = value if isinstance(value, list) else ([] if value is None else [value])
        _widget(
            context,
            st.multiselect,
            label,
            [item for item in selected if item in options],
            changed,
            **kwargs,
        )
    else:
        selected = value if isinstance(value, str) and value in options else None
        if kind == "Select":
            fn = st.selectbox
            kwargs["placeholder"] = string(props.get("placeholder")) or "Choose an option"
        else:
            fn = st.radio
            kwargs["horizontal"] = kind == "Chips"
        _widget(context, fn, label, selected, changed, index=None, **kwargs)


def _form(context: ComponentContext, props: Props) -> None:
    content = [props.get("children"), props.get("fields"), props.get("buttons")]
    form = replace(
        context,
        form=string(props.get("name")),
        fields=tuple(fields_in(content, context.runtime)),
    )
    with st.container(border=True):
        for slot in ("children", "fields", "buttons"):
            form.children(props.get(slot), slot=slot)


def _form_control(context: ComponentContext, props: Props) -> None:
    control = replace(context, label=string(props.get("label")), help=string(props.get("hint")))
    control.children(props.get("input"), slot="input")
    if control.help:
        st.caption(control.help)


FORM_COMPONENTS = {
    **dict.fromkeys(INPUTS, _input),
    "Form": _form,
    "FormControl": _form_control,
}
