import json
from types import SimpleNamespace

import streamlit as st
from streamlit.testing.v1 import AppTest

APP = """
import streamlit as st
from openui_streamlit import render

render('''
root = Stack([bar, line, radar, radial, scatter])
bars = Series("Requests", [2, 5, 6])
labels = ["A", "B", "C"]
bar = BarChart(labels, [bars])
line = LineChart(labels, [bars])
radar = RadarChart(labels, [bars])
radial = RadialChart(labels, [2, 5, 6])
scatter = ScatterChart([ScatterSeries("Events", [Point(1, 2, 5)])])
''', key="charts", theme=st.session_state.theme)
"""


def specs(app):
    charts = app.get("arrow_vega_lite_chart") or app.get("vega_lite_chart")
    return [json.loads(chart.proto.spec) for chart in charts]


def test_charts_follow_browser_mode_and_host_primary_color(monkeypatch):
    monkeypatch.setattr(st, "context", SimpleNamespace(theme=SimpleNamespace(type="dark")))
    get_option = st.get_option

    def option(name):
        if name == "theme.primaryColor":
            return "#7dd3fc"
        return get_option(name)

    monkeypatch.setattr(st, "get_option", option)
    app = AppTest.from_string(APP)
    app.session_state.theme = None
    app.run()
    assert not app.exception
    assert len(rendered := specs(app)) == 5
    assert all(spec["config"]["range"]["category"][0] == "#7dd3fc" for spec in rendered)
    assert rendered[2]["layer"][1]["mark"]["color"] == "#fafafa"
    assert "stroke" not in rendered[3]["mark"]


def test_view_theme_override_sets_dark_chart_colors():
    app = AppTest.from_string(APP)
    app.session_state.theme = {"base": "dark", "primaryColor": "#90defa", "textColor": "#eeeeee"}
    app.run()
    assert not app.exception
    assert len(rendered := specs(app)) == 5
    for chart in rendered:
        assert chart["config"]["background"] == "#0e1117"
        assert chart["config"]["axis"]["labelColor"] == "#eeeeee"
        assert chart["config"]["range"]["category"][0] == "#90defa"


def test_missing_browser_theme_leaves_radar_text_to_the_native_chart_theme(monkeypatch):
    monkeypatch.setattr(st, "context", SimpleNamespace())
    get_option = st.get_option

    def option(name):
        if name == "theme.base":
            return "https://example.test/streamlit-theme.toml"
        return get_option(name)

    monkeypatch.setattr(st, "get_option", option)
    app = AppTest.from_string(APP)
    app.session_state.theme = None
    app.run()
    assert not app.exception
    assert "color" not in specs(app)[2]["layer"][1]["mark"]
