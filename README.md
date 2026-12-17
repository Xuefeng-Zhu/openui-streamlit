# OpenUI Streamlit

Render [OpenUI Lang](https://github.com/thesysdev/openui) as native Streamlit
widgets. Mount an existing program, replay text chunks, or stream answers from
an OpenAI-compatible endpoint into a chat.

[OpenUI Lang conformance](CONFORMANCE.md)

## Quickstart

Use Python 3.10 or newer with pip and venv. From the checkout, run these
commands in Bash. Pip installs Streamlit, Altair, pandas, HTTPX and pyuca
with the version constraints in [pyproject.toml](pyproject.toml). The wheel
includes the OpenUI library schema. The offline app reads recordings from
`examples/fulfillment.replay.json` and `examples/replays/` beside the app.

```sh
python -m venv .venv
source .venv/bin/activate
python -m pip install .
python -m streamlit run examples/app.py
```

Once the package is published to PyPI, `python -m pip install openui-streamlit`
will be available.

To try a small program, save this as `hello.py` and run
`python -m streamlit run hello.py`.

```python
import streamlit as st
from openui_streamlit import render

st.title("OpenUI in Streamlit")
source = """
root = Stack([title, name])
title = TextContent("Welcome")
name = Input("name", "Type your name")
"""
render(source, key="welcome")
```

### Stream once and handle clicks on reruns

Call `stream` once per response. It starts a new preview and clears pending
widget actions when the response finishes. Save the returned runtime in session
state and call `render` with the same key and handler on subsequent runs so a
click reaches the handler once. Try this in place of the Hello program.

```python
import streamlit as st
from openui_streamlit import render, stream

events = st.session_state.setdefault("events", [])
if "answer" not in st.session_state:
    chunks = ['root = Button("Continue", ', '@ToAssistant("Next"))']
    st.session_state.answer = stream(chunks, key="welcome", on_action=events.append)
else:
    render(st.session_state.answer, key="welcome", on_action=events.append)

st.write(f"Events received = {len(events)}")
```

Form buttons that send events or run mutations validate fields regardless of
button style. Use `@Reset` or `@Set` for a local cancel action that can run
while a field is invalid. Page-level events include both raw state variables
and named fields with their values and component types. A form event includes
only that form's fields. Use the positional `@Name(...)` syntax for registered
actions. Legacy event objects cannot dispatch a registered action.

### Export and test a wheel

From the checkout with the virtual environment active, build a wheel for
another project. In a fresh environment, install the resulting `.whl` with
`python -m pip install /path/to/file.whl` and run the Hello program above.

```sh
python -m pip install build pytest
python -m build --wheel
python -m pytest -q tests/test_example.py
```

To repeat the clean installation check on Linux with Python 3.12, use
the commands below from the checkout in a fresh virtual environment.
Use `minimum.txt` in place of `latest.txt` to check Streamlit 1.40.
The check builds a new wheel, downloads hash-verified packages, then installs
the wheel and its dependencies offline in a temporary environment. It checks
the installed modules and schema against the checkout and runs Hello and
the replay outside the checkout without credentials.

```sh
requirements=.github/requirements/latest.txt
python -m pip install --require-hashes --only-binary=:all: -r "$requirements"
.github/check.sh bash .github/check-wheel.sh "$requirements"
```

### Stack layout

```openui
root = Stack([TextContent("Oakland"), TextContent("Portland")], "row", "l", "center", "end", true)
```

Current Streamlit uses native flex layout for Stack rows, with gaps, alignment,
justification and wrapping. Baseline alignment and around and evenly
justification use the native start position. A wrapping row with between
justification also uses start, matching React.

On Streamlit 1.40, Stack rows use equal-width columns. Row gaps map to the
available small (`none` through `m`), medium (`l`), and large (`xl` and `2xl`)
gaps. Row alignment supports top, center, and bottom, with baseline and stretch
using top. Justification follows the fixed column widths. Narrow screens follow
native column stacking regardless of the wrap setting. Vertical Stacks use
Streamlit's default vertical flow and spacing. [Streamlit 1.40 columns](https://docs.streamlit.io/1.40.0/develop/api-reference/layout/st.columns)

## Replay and live chat

**Replay (offline)** streams a recorded Mistral GLM Flash response. Change the
region to refetch the sample shipment rows. Choose **Sample replay ·
Fulfillment and handoff** to try form validation and save a handoff note
through a Python tool. The replays need no API credentials.

Watch the region controls appear while the form loads. Once the controls
are enabled, select **Coastal**. The order count changes from 1284 to 856.
Enter `Check the Portland backlog.` and click **Save handoff**. The note
appears under **Saved handoffs** with the selected region. The form keeps
the saved text so you can review it. Clearing the note brings back the
required-field warning.

### Live mode

**Live LLM** uses Mistral's GLM Flash demo model with the same Python tools. Say what
you want to see in the chat input. Fill a generated form and use a follow-up
button to send its values back to the model. Use **Edit this answer** for local
changes to an existing answer. A failed request offers a retry, while any
completed answer remains interactive. The sidebar's **System prompt** shows
the instructions sent for new answers.

Set your Mistral API key and run the example, then select **Live LLM**.
The example defaults to the endpoint and model shown below. You can also set
these values in `.streamlit/secrets.toml`. Environment variables take precedence.

```sh
export OPENUI_BASE_URL=https://api.mistral.ai/v1
export OPENUI_MODEL=zai-glm-5-3-flash
export OPENUI_API_KEY=your-mistral-api-key
streamlit run examples/app.py
```

For Nebius, set `OPENUI_BASE_URL=https://api.tokenfactory.nebius.com/v1`,
`OPENUI_MODEL=Qwen/Qwen3-30B-A3B-Instruct-2507`, and your Nebius API key.
The **Recording** menu includes the earlier Nebius response for offline use.

For your own live chat, call `openui_streamlit.chat(key="my-chat", tools=my_tools)`.
Pass `llm=LLM(base_url=..., api_key=..., model=...)` to configure a client
explicitly.

## Demo screenshots

| Dashboard streamed from GLM Flash | Inline form validation |
| --- | --- |
| ![Shipment metrics, bar chart, hub table and follow-up button](docs/screenshots/dashboard.png) | ![Malformed email with an inline error and disabled submit button](docs/screenshots/validation.png) |
| **Query-backed region filter** | **In-place chart edit** |
| ![Coastal filter showing Oakland and Portland](docs/screenshots/query.png) | ![Line chart and preserved handoff draft](docs/screenshots/edit.png) |
| **Custom feedback component** | **Dark mode** |
| ![Feedback slider and its component definition in the system prompt](docs/screenshots/custom-component.png) | ![Sample fulfillment replay in dark mode](docs/screenshots/dark-theme.png) |

### Record the demo

With Playwright, Chromium and `ffprobe` installed, run
`python docs/video/record.py`. Set `OPENUI_API_KEY` to your Mistral API key
for the live shots. Set `OPENUI_PLAYWRIGHT_BROWSERS` or `OPENUI_CHROME_LIBS` to use a
custom Chromium install. To record selected scenes, pass their names,
for example `python docs/video/record.py dashboard edit`.

The recorder writes 1920×1080 WebM files, cue JSON and `SHOTS.md` to the sibling
`openui-streamlit-videos/footage/` directory, or to `OPENUI_VIDEO_OUTPUT`. Videos are
never committed. It saves the README screenshots in
`docs/screenshots/`.

## Feature matrix

| Feature | Streamlit behavior |
| --- | --- |
| Components | Native layouts, charts, tables, dialogs, forms, and buttons for the bundled library |
| Streaming | Progressive previews with controls enabled after the stream finishes |
| Actions and forms | Persistent values, `$state`, validation, tool mutations, and `@ToAssistant` with form context |
| Patches | `view.apply_patch(text)` implements OpenUI Lang §7 and preserves form values, state, and unchanged query results |
| Tools | Sync and async callables, opt-in pandas DataFrame queries, and custom providers |
| Extensions | `Library.register`, `Library.function`, and `Library.action` extend the parser and the system prompt |
| Theming | Native controls follow Streamlit. Chart overrides accept `theme="dark"` or a mapping with `base`, `primaryColor`, `textColor`, or `backgroundColor` |
| Accessibility | Native field labels and help, named inline validation, status icons and text, table headers, and image alt text or captions |
| Diagnostics | Positioned parser rejections, issue callbacks, and a `debug=True` inspector |

`render` and `stream` return the view's runtime. Call `apply_patch` from a widget
callback to display the patched program on the next rerun. Pass
`on_error(issue)` as a callback to receive each new `ParseDiagnostic` or
`OpenUIError`. Pass `on_errors(issues)` to `render` or `stream` for the
complete tuple when the issue list changes, including component render errors,
stream interruptions and an empty tuple after recovery. The **OpenUI debug**
expander shows source, tree, state, tool status, and errors.

Register a component with `Library.register("ComponentName", props, render=fn)`.
The function receives `(ctx, props, children)`. Use `ctx.container` for native
widgets, `ctx.widget_key()` for stable keys, `ctx.get_state()` and
`ctx.set_state()` for state, `ctx.dispatch()` for actions, and
`ctx.children(children)` to render child components. Pass the same library to
`render`, `stream`, `chat`, and `prompt(library=..., tools=...)`. Run
`streamlit run examples/custom_component.py` to try a custom slider, function,
and action.

If a custom renderer fails, the view reports a render error and replays its
last successful output with interactive controls disabled or omitted. On
Streamlit versions without compatible message staging, a native placeholder
clears partial output. Siblings remain visible, and the failed component can
render again on the next rerun.

## Tools and MCP

Pass a callable, a sequence of named callables, or a name-to-callable mapping
as `tools=`. Arguments are taken from OpenUI `Query` and `Mutation` objects.
Tool type hints and docstrings generate the model-facing descriptions. Use
`async def` for tools that access Streamlit session state because synchronous
tools run in a worker thread. When a patch changes a query's arguments, its
last successful result stays visible while the new request runs. Runtime
errors evaluating tool arguments prevent the call and reach the issue
callbacks.

`PythonTools(my_tools, dataframes={"shipments": df})` adds
`query_shipments(where=..., columns=..., limit=...)`. It returns `rows` and
`total`, the number of rows matching the filters before applying the limit.

For an MCP server, connect an MCP client and pass a provider that returns the
available tool names from `names()` and implements
`async call(name, args)`. Return the tool's JSON-compatible result or raise an
exception for a failed call. Implement `describe()` to supply the tool
descriptors with `name`, `description`, `inputSchema`, and `outputSchema` for
prompt generation. The caller owns the MCP connection, authentication, and
session lifetime.

See [CONFORMANCE.md](CONFORMANCE.md) for verification results.
