import json

from streamlit.testing.v1 import AppTest

from openui_streamlit._components import IMAGE_ALT_TEXT


def test_native_labels_hints_validation_table_headers_and_image_alternatives():
    app = AppTest.from_string("""
from openui_streamlit import render
render('''
root = Stack([entry, unnamed, status, tag, photo, data])
entry = FormControl("Email address", Input("email", "", "email", {required: true}), "Work email")
unnamed = Input("", "Type here")
status = Callout("warning", "Delayed", "The report is late.")
tag = Tag("Pending", null, null, "warning")
photo = Image("Portland loading bay", "https://example.test/dock.png")
data = Table([Col("Hub", ["Portland"]), Col("", [42])])
''', key="accessible")
""").run()
    assert not app.exception
    field, unnamed = app.text_input
    assert field.label == "Email address"
    assert field.proto.help == "Work email"
    assert unnamed.label == "Input"
    assert app.error[0].value == "Email address: This field is required"
    assert app.error[0].proto.icon
    elements = list(app.main)
    assert elements[elements.index(field) + 1] is app.error[0]
    assert "Delayed" in app.warning[0].value and app.warning[0].proto.icon
    assert "⚠️ Pending" in app.markdown[0].value
    if IMAGE_ALT_TEXT:
        [image] = (app.get("image") or app.get("imgs"))[0].proto.imgs
        assert image.alt == "Portland loading bay"
    else:
        assert 'alt="Portland loading bay"' in app.get("html")[0].proto.body
    columns = json.loads(app.dataframe[0].proto.columns)
    assert columns["0"]["label"] == "Hub"
    assert columns["1"]["label"] == "Column 2"


def test_image_alt_fallback_escapes_hostile_attribute_characters(monkeypatch):
    monkeypatch.setattr("openui_streamlit._components.IMAGE_ALT_TEXT", False)
    app = AppTest.from_string(r"""
from openui_streamlit import render

render(
    'root = Image("Portland \\"dock\\" <east>", "https://example.test/file?a=1&b=2")',
    key="image",
)
""").run()
    assert not app.exception and len(app.get("html")) == 1
    assert 'alt="Portland &quot;dock&quot; &lt;east&gt;"' in app.get("html")[0].proto.body
    assert 'src="https://example.test/file?a=1&amp;b=2"' in app.get("html")[0].proto.body
