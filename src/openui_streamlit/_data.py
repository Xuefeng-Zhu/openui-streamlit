"""Chart and table mappings for the bundled OpenUI library."""

from __future__ import annotations

import json
import math
from collections.abc import Iterator
from dataclasses import replace
from datetime import date
from itertools import zip_longest
from typing import TYPE_CHECKING, Any

import altair as alt
import pandas as pd
import streamlit as st

from ._components import Props, Renderer
from .lang import Element, Field
from .lang.values import string

if TYPE_CHECKING:
    from ._render import ComponentContext

DATA_COMPONENTS: dict[str, Renderer] = {}


def _nodes(value: Any) -> Iterator[Element]:
    if isinstance(value, list):
        yield from (item for item in value if isinstance(item, Element))


def _number(value: Any) -> float | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value):
        return float(value)
    return None


def _cell_text(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, Element):
        for name in ("text", "label", "title", "value", "alt"):
            if name in value.props:
                return _cell_text(value.props[name])
        return value.type
    if isinstance(value, (dict, list)):
        return json.dumps(value, default=str, ensure_ascii=False)
    return string(value)


def _table(context: ComponentContext, props: Props) -> None:
    columns = list(context.child_contexts(props.get("columns"), slot="columns"))
    if not columns:
        return
    data, config, actions = {}, {}, {}
    for index, (column, child) in enumerate(columns):
        key = str(index)
        options = column.props
        label = string(options.get("label")).strip() or f"Column {index + 1}"
        values = options.get("data")
        if not isinstance(values, list):
            values = [] if values is None else [values]
        is_number = options.get("type") == "number" or (
            any(item is not None for item in values)
            and all(item is None or _number(item) is not None for item in values)
        )
        data[key] = [_number(value) if is_number else _cell_text(value) for value in values]
        config[key] = label
        for row, value in enumerate(values):
            if isinstance(value, Element) and value.type in {"Button", "IconButton", "Buttons"}:
                actions.setdefault(row, []).append((value, child))
    rows = list(zip_longest(*data.values()))
    st.dataframe(pd.DataFrame(rows, columns=list(data)), hide_index=True, column_config=config)
    if actions:
        with st.expander("Row actions"):
            for row, controls in actions.items():
                row_label = next((v for v in rows[row] if v is not None), None)
                st.caption(f"Row {row + 1}" + (f" · {row_label}" if row_label is not None else ""))
                for element, child in controls:
                    child.children(element, slot=f"row:{row}")


def _date(value: Any) -> date | None:
    if isinstance(value, str):
        try:
            return date.fromisoformat(value[:10])
        except ValueError:
            pass
    return None


def _column_config(kind: str, label: str, column: Props):
    if kind == "select":
        return st.column_config.SelectboxColumn(
            label,
            options=[option["value"] for option in column.get("options", ())],
        )
    column_type = {
        "number": st.column_config.NumberColumn,
        "date-single": st.column_config.DateColumn,
        "url": st.column_config.LinkColumn,
        "text": st.column_config.TextColumn,
    }.get(kind, st.column_config.TextColumn)
    return column_type(label)


def _edit_value(value: Any, kind: str):
    if kind == "number":
        return _number(value)
    if kind == "date-single":
        return _date(value)
    return _cell_text(value)


def _editable_table(context: ComponentContext, props: Props) -> None:
    columns = props.get("columns", [])
    if not columns:
        return
    name = string(props.get("name")) or "table"
    field = Field(name, "EditableTable", props.get("data", []))
    rows = context.runtime.read_field(field, form=name) or []
    keys = [str(index) for index in range(len(columns))]
    kinds = [column.get("type", "text") for column in columns]
    config = {
        key: _column_config(kind, column.get("header") or column.get("key") or key, column)
        for key, kind, column in zip(keys, kinds, columns, strict=True)
    }
    data = {
        key: [
            _edit_value(row["values"][index] if index < len(row["values"]) else None, kinds[index])
            for row in rows
        ]
        for index, key in enumerate(keys)
    }
    revision_key = context.widget_key("editor_revision")
    revision = st.session_state.get(revision_key, 0)
    editor = st.data_editor(
        pd.DataFrame(data),
        column_config=config,
        key=context.widget_key(f"editor:{revision}"),
        hide_index=True,
        disabled=context.disabled,
    )
    if context.disabled:
        return

    def discard() -> None:
        st.session_state[revision_key] = revision + 1

    def save() -> None:
        updated = []
        for row, values in zip(rows, editor.itertuples(index=False, name=None), strict=True):
            updated.append(
                {
                    "id": row["id"],
                    "values": [
                        ""
                        if pd.isna(value)
                        else value.isoformat()
                        if isinstance(value, date)
                        else value
                        for value in values
                    ],
                }
            )
        context.runtime.write_field(field, updated, form=name)
        discard()

    if not editor.equals(pd.DataFrame(data)):
        left, right = st.columns(2)
        with left:
            replace(context, form=name, fields=(field,)).button("Save Changes", before=save)
        with right:
            st.button("Discard edits", key=context.widget_key("discard"), on_click=discard)


def _series(props: Props) -> pd.DataFrame:
    labels = props.get("labels", [])
    records = []
    for series in _nodes(props.get("series")):
        series_values = series.props.get("values", [])
        for label, value in zip(labels, series_values):
            if (num := _number(value)) is not None:
                records.append((label, series.props.get("category", ""), num))
    return pd.DataFrame(records, columns=["Label", "Series", "Value"])


def _show_chart(context: ComponentContext, chart: alt.TopLevelMixin) -> None:
    theme = context.theme
    if theme.override_chart_style:
        text = theme.text_color
        chart = (
            chart.configure(background=theme.background_color)
            .configure_view(stroke=None)
            .configure_axis(
                labelColor=text,
                titleColor=text,
                domainColor=text,
                tickColor=text,
                gridColor=text,
                gridOpacity=0.2,
            )
            .configure_legend(labelColor=text, titleColor=text)
            .configure_title(color=text)
        )
    if theme.categorical_colors:
        chart = chart.configure_range(category=list(theme.categorical_colors))
    st.altair_chart(chart, theme=None if theme.override_chart_style else "streamlit")


def _cartesian(context: ComponentContext, props: Props) -> None:
    assert context.node is not None
    kind = context.node.type
    data = _series(props)
    if data.empty:
        return
    labels = list(dict.fromkeys(props.get("labels", [])))
    x_label, y_label = props.get("xLabel"), props.get("yLabel")
    height = int(props.get("height") or 300)
    variant = props.get("variant")

    if (
        context.theme.uses_native_charts
        and labels == sorted(labels)
        and kind in {"LineChart", "AreaChart"}
        and variant in (None, "linear")
    ):
        native = st.line_chart if kind == "LineChart" else st.area_chart
        native(
            data,
            x="Label",
            y="Value",
            color="Series",
            x_label=x_label,
            y_label=y_label,
            height=max(80, height),
        )
        return

    horizontal = kind == "HorizontalBarChart"
    categories = (
        alt.Y("Label:N", sort=labels, title=y_label)
        if horizontal
        else alt.X(
            "Label:N",
            sort=labels,
            title=x_label,
        )
    )
    stack = None if variant == "grouped" or kind == "LineChart" else "zero"
    values = (
        alt.X("Value:Q", title=x_label, stack=stack)
        if horizontal
        else alt.Y(
            "Value:Q",
            title=y_label,
            stack=stack,
        )
    )
    chart = alt.Chart(data).encode(
        categories,
        values,
        color=alt.Color("Series:N"),
        tooltip=["Label:N", "Series:N", "Value:Q"],
    )
    if kind in {"BarChart", "HorizontalBarChart"}:
        chart = chart.mark_bar()
        if variant == "grouped":
            chart = chart.encode(**{"yOffset" if horizontal else "xOffset": "Series:N"})
    else:
        interpolation = {"natural": "natural", "step": "step-after"}.get(variant, "linear")
        if kind == "LineChart":
            chart = chart.mark_line(interpolate=interpolation, point=True)
        else:
            chart = chart.mark_area(interpolate=interpolation, opacity=0.7)
    _show_chart(context, chart.properties(height=max(80, height)))


def _scatter(context: ComponentContext, props: Props) -> None:
    rows = []
    for group in _nodes(props.get("datasets")):
        for point in _nodes(group.props.get("points")):
            x, y, z = (_number(point.props.get(key)) for key in ("x", "y", "z"))
            if x is not None and y is not None:
                rows.append((group.props.get("name", ""), x, y, z))
    if not rows:
        return
    data = pd.DataFrame(rows, columns=["Series", "X", "Y", "Z"])
    the_size = None
    if data["Z"].notna().any():
        the_size = "Z"
        data["Z"] = data["Z"].fillna(data["Z"].median()).clip(lower=0)
    if context.theme.uses_native_charts:
        st.scatter_chart(
            data,
            x="X",
            y="Y",
            color="Series",
            size=the_size,
            x_label=props.get("xLabel"),
            y_label=props.get("yLabel"),
        )
    else:
        chart = (
            alt.Chart(data)
            .mark_circle()
            .encode(
                x=alt.X("X:Q", title=props.get("xLabel")),
                y=alt.Y("Y:Q", title=props.get("yLabel")),
                color="Series:N",
                tooltip=["Series:N", "X:Q", "Y:Q"],
            )
        )
        if the_size:
            chart = chart.encode(size="Z:Q", tooltip=["Series:N", "X:Q", "Y:Q", "Z:Q"])
        _show_chart(context, chart)


def _pie(context: ComponentContext, props: Props) -> None:
    assert context.node is not None
    kind = context.node.type
    pairs = [
        (label, value)
        for label, raw in zip(props.get("labels", []), props.get("values", []))
        if (value := _number(raw)) is not None
    ]
    if kind in {"PieChart", "RadialChart"}:
        pairs = [(label, value) for label, value in pairs if value > 0]
    if not pairs:
        return
    data = pd.DataFrame(pairs, columns=["Label", "Value"])
    chart = alt.Chart(data).encode(color="Label:N", tooltip=["Label:N", "Value:Q"])
    if kind == "SingleStackedBarChart":
        chart = chart.mark_bar().encode(x=alt.X("Value:Q", stack="zero")).properties(height=50)
    elif kind == "RadialChart":
        data["Weight"] = 1
        chart = (
            chart.mark_arc(innerRadius=18)
            .encode(
                theta=alt.Theta("Weight:Q", stack=True),
                radius=alt.Radius("Value:Q", scale=alt.Scale(type="sqrt", rangeMin=28)),
            )
            .properties(height=280)
        )
    else:
        theta = alt.Theta("Value:Q", stack=True)
        if props.get("appearance") == "semiCircular":
            theta = theta.scale(range=[-math.pi / 2, math.pi / 2])
        chart = (
            chart.mark_arc(innerRadius=52 if props.get("variant") == "donut" else 0)
            .encode(
                theta=theta,
            )
            .properties(height=280)
        )
    _show_chart(context, chart)


def _radar(context: ComponentContext, props: Props) -> None:
    data = _series(props)
    labels = list(dict.fromkeys(props.get("labels", [])))
    if data.empty or len(labels) < 3:
        return
    maximum = max(data["Value"].abs().max(), 1)
    angles = {label: 2 * math.pi * i / len(labels) for i, label in enumerate(labels)}
    axes = pd.DataFrame(
        [(label, math.sin(angle), math.cos(angle)) for label, angle in angles.items()],
        columns=["Label", "X", "Y"],
    )
    foreground = context.theme.text_color or alt.Undefined
    grid = (
        alt.Chart(axes)
        .mark_rule(color=foreground, opacity=0.35)
        .encode(
            x2="X:Q",
            y2="Y:Q",
            x=alt.datum(0),
            y=alt.datum(0),
        )
    )
    text = (
        alt.Chart(axes.assign(X=axes.X * 1.12, Y=axes.Y * 1.12))
        .mark_text(color=foreground)
        .encode(text="Label")
    )
    bounds = alt.Scale(domain=[-1.28, 1.28])
    data["Order"] = data.Label.map({label: index for index, label in enumerate(labels)})
    data["X"] = data.Label.map(lambda label: math.sin(angles[label])) * data.Value / maximum
    data["Y"] = data.Label.map(lambda label: math.cos(angles[label])) * data.Value / maximum
    shape = (
        alt.Chart(data)
        .mark_line(interpolate="linear-closed", point=True)
        .encode(
            color="Series:N",
            order="Order:Q",
            tooltip=["Series:N", "Label:N", "Value:Q"],
        )
    )
    chart = alt.layer(grid, text, shape).encode(
        x=alt.X("X:Q", scale=bounds, axis=None),
        y=alt.Y("Y:Q", scale=bounds, axis=None),
    )
    _show_chart(context, chart.properties(height=320))


def _record(context: ComponentContext, props: Props) -> None:
    assert context.node is not None
    kind = context.node.type
    if kind == "Col":
        _table(context, {"columns": [context.node]})
    elif kind == "ScatterSeries":
        _scatter(context, {"datasets": [context.node]})
    else:
        st.write(dict(props))


DATA_COMPONENTS.update(
    {
        **dict.fromkeys(("LineChart", "BarChart", "AreaChart", "HorizontalBarChart"), _cartesian),
        **dict.fromkeys(("PieChart", "RadialChart", "SingleStackedBarChart"), _pie),
        "RadarChart": _radar,
        "ScatterChart": _scatter,
        "Table": _table,
        "EditableTable": _editable_table,
        **dict.fromkeys(("Col", "Series", "Slice", "ScatterSeries", "Point"), _record),
    }
)
