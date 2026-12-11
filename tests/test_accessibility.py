import json

from streamlit.testing.v1 import AppTest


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
    [image] = (app.get("image") or app.get("imgs"))[0].proto.imgs
    assert (getattr(image, "alt", "") or image.caption) == "Portland loading bay"
    columns = json.loads(app.dataframe[0].proto.columns)
    assert columns["0"]["label"] == "Hub"
    assert columns["1"]["label"] == "Column 2"
