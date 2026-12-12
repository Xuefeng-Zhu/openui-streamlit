# OpenUI Streamlit

## Run the replay

From the project checkout, install the package and launch the example.

```sh
uv venv
uv pip install -e .
.venv/bin/streamlit run examples/app.py
```

The sidebar starts in **Replay (offline)** with the **Model replay · Shipment
hubs** recording from Nebius Qwen3-30B. Changing the region reruns the query
against sample shipment data. Select **Sample replay · Fulfillment and handoff**
to exercise validation and mutations. Saving a valid handoff adds a user turn
to the chat and clears the note.

Select **Live LLM** to generate answers with an OpenAI-compatible endpoint.
Configuration and the custom component example are in [README.md](README.md).

## Architecture

The framework-free parser, runtime, prompt generator, Python tool adapters, and
Chat Completions stream reader come from Xuefeng Zhu's MIT-licensed Python renderer.
The bundled library contains 82 default component signatures and two chat follow-up
signatures from the OpenUI TypeScript library export at
`1e48099628c80956c88a495553ab64945b6db6cb`.
[openui-jupyter at `5e99af2`](https://github.com/Xuefeng-Zhu/openui-jupyter/commit/5e99af2)

- `render(source_or_runtime, key=...)` mounts a frame in the current container.
  Each view stores its runtime, including `$state` and form values, under its
  key in `st.session_state`. Native widget callbacks write through to the runtime.
  Widget keys use the component or statement identity, its path, and its occurrence.
  Tab selection and accordion expansion use the OpenUI item identity. Keyed
  radios and toggles provide equivalent navigation on older Streamlit versions.
- `stream(chunks, key=...)` accepts synchronous or asynchronous text deltas and
  draws previews into an `st.empty()` slot. A separate, tool-free runtime renders
  provisional frames and omits unresolved array children. The renderer coalesces
  bursts and flushes buffered asynchronous deltas during a pause. Disabled preview
  widgets use distinct keys. A successful stream commits to the mounted runtime
  and uses the same widget keys as `render`. On interruption, `StreamError.runtime`
  carries the completed view or the last drawable preview.
- The runtime starts queries at stream end, refreshes them on dependency changes,
  and awaits mutations in action order. Dependent queries show loading while
  waiting for their first inputs. Refreshes retain the last successful data.
  Failed queries have a native **Retry** button. Timed refresh uses `st.fragment`.
- Keyed form fields show inline errors for the nine OpenUI validation rules.
  Primary submit actions are enabled when the form is valid. The runtime handles
  `@Set`, `@Reset`, and `@Run`. `@ToAssistant` and custom events reach
  `on_action`. `@OpenUrl` dispatches to the host and opens an HTTP(S) link.
  Streamlit 1.40 dispatches from a button and then offers a native link. An
  action plan can surface a link after its preceding steps run.
- `chat` retains each turn's runtime and renders the transcript with native chat
  messages and input. `@ToAssistant` adds a user turn with the form snapshot and
  action context. Retry reuses the failed request's conversation prefix. Edits
  send the current source with edit-mode instructions and apply a completed patch
  to the same runtime. Existing fields, state, and unchanged query results survive.
- `Library.register` pairs a schema with a native renderer. The prompt generator
  reads the active component, function, and action signatures. `PythonTools`
  adapts sync and async callables, tool providers, and explicitly registered
  DataFrames, and supplies tool descriptions for the prompt.
- The parser diagnostics expander shows original source positions. A failing
  component shows an inline error while its siblings stay usable. `on_error`
  reports new issues. The opt-in debug expander shows the source, evaluated tree,
  state, form values, tool statuses, and errors. It retains source, timing, and
  tree snapshots for the most recent 32 rendered stream previews.

## Component mapping

| OpenUI component | Streamlit primitive |
| --- | --- |
| `Stack`, `Card` | Current container, `st.columns` for rows, and `st.container` with an optional border for cards |
| `CardHeader`, `InlineHeader` | `st.subheader` and `st.caption` |
| `TextContent`, `MarkDownRenderer` | `st.markdown` or `st.caption` for small text |
| `Callout`, `TextCallout` | `st.info`, `st.success`, `st.warning`, or `st.error` |
| `Image`, `ImageBlock`, `ImageGallery` | `st.image` with alt text or an escaped HTML image on older Streamlit, and `st.columns` for galleries |
| `CodeBlock`, `Separator` | `st.code` and `st.divider` |
| `Table`, `Col` | `st.dataframe` with native column headers and a row-actions expander when needed |
| `EditableTable` | `st.data_editor` with typed columns and save/discard buttons |
| `BarChart`, `HorizontalBarChart` | Altair bars for category order, grouping, and stacking |
| `LineChart`, `AreaChart` | `st.line_chart` / `st.area_chart` for sorted linear series, Altair for other orders and interpolations |
| `RadarChart`, `PieChart`, `RadialChart`, `SingleStackedBarChart` | Altair layers, arcs, and bars via `st.altair_chart` |
| `ScatterChart` | `st.scatter_chart` with group color and optional point size |
| `Series`, `Slice`, `ScatterSeries`, `Point` | Chart data, with `st.write` for standalone records and a scatter view for a standalone series |
| `Form`, `FormControl` | Bordered container, labeled keyed inputs, inline `st.error`, and `st.caption` for hints |
| `Input`, `TextArea`, `DatePicker`, `Slider` | `st.text_input`, `st.text_area`, `st.date_input`, and `st.slider` |
| `Select`, `RadioGroup`, `Chips`, `OptionCards` | `st.selectbox`, `st.radio`, and `st.multiselect` for multiple choices |
| `CheckBoxGroup`, `SwitchGroup` | `st.checkbox` and `st.toggle` |
| `SelectItem`, `RadioItem`, `CheckBoxItem`, `SwitchItem`, `ChipItem`, `OptionCard` | Options for the parent input, with native text and images for standalone items |
| `Button`, `Buttons`, `IconButton` | `st.button`, `st.columns` for groups, and `st.link_button` for URL actions |
| `Tabs`, `TabItem`, `Accordion`, `AccordionItem` | Keyed `st.tabs` and `st.expander`, with radio and toggle fallbacks |
| `Carousel` | Numbered tabs or a radio selector with a bordered slide container |
| `Steps`, `StepsItem`, `ListBlock`, `ListItem`, `EntityList` | Native text, images, and action buttons, with columns for entity rows |
| `TagBlock`, `Tag`, `Icon`, `Label` | Markdown badges and Material icons, and plain text labels |
| `Text`, `BoldText`, `IconText`, `ImageText`, `ImageTextLarge` | `st.text`, `st.caption`, `st.markdown`, and `st.image` |
| `MetricIndicatorInline`, `MetricIndicatorWithStrikethrough` | `st.metric` with a caption for a previous value |
| `SnippetCardItem`, `OverviewCardItem`, `ContextCardItem`, `CompositeCardItem`, `VisualCardItem` | Bordered containers with native text, image, and child components |
| `SnippetCardBlock`, `OverviewCardBlock`, `ContextCardBlock`, `CompositeCardBlock`, `VisualCardBlock` | Native columns or tabs with an optional details button |
| `Modal` | `st.dialog` with an `st.expander` fallback during previews or when another dialog is open |
| `FollowUpBlock`, `FollowUpItem` | A group of `st.button` follow-up actions |

## Verification

| Suite | Passing |
| --- | ---: |
| OpenUI Lang 1.0 Level 1, including streaming/batch equivalence | 59 / 59 |
| OpenUI Lang 1.0 Level 2, headless runtime | 12 / 12 |
| OpenUI Lang 1.0 Level 2, native widget AppTest | 12 / 12 |
| Additional Phase 1 AppTest cases, including the offline example | 9 / 9 |
| Fixture directory matches the adjacent OpenUI checkout byte for byte | 1 / 1 |
| Phase 2 tests | 19 / 19 |
| Additional Phase 3 tests | 9 / 9 |
| Additional Phase 4–7 tests | 35 / 35 |
| Total pytest | 156 / 156 |

The additional AppTest cases cover progressive text, disabled previews, final
batch equivalence, form validation, stable keys, state reset, range sliders,
query retry and refresh, and charts and tables. All 84 bundled component
signatures have a registered renderer. AppTest checks the native link and its
URL in the two fixtures with `@OpenUrl` and verifies dispatch on the legacy
path. The headless cases verify the full event payload and ordering. Chromium
opens the target and observes exactly one host event on both Streamlit versions. The fixture MIT notice is in `tests/fixtures/LICENSE`.

Phase 2 covers the live chat and its retries with an in-process `httpx` SSE
transport. AppTest checks the edit flow, parser recovery, debug output,
custom components, theme settings, and native accessibility attributes. Tool
tests exercise sync and async callables, DataFrames, and provider descriptors.

| Python | Minimum Streamlit | Latest compatible Streamlit |
| --- | --- | --- |
| 3.10.22 | 1.40.0 | 1.65.0 |
| 3.12.16 | 1.40.0 | 1.68.0 |

All four combinations passed locally. Streamlit 1.40.0 emits an Altair theme
deprecation warning. Ruff lint and format checks passed. `uv build --offline`
produced the wheel and source distribution.

Chromium verified keyboard navigation, focus inside native dialogs, an image
with an accessible name, opening a link, and retaining the tab, accordion,
typed text, and editor changes across a restream on Streamlit 1.40 and 1.68.
The browser also observed at least two timed dependent-query updates without
input on each version.
Nebius Qwen3-30B produced a dashboard, a validating form, and a query-backed
list with zero parse or runtime errors on the verified run. The live probe
checked form submission and the query filter. The 200-line AppTest benchmark
recorded 153 previews at 22.2 FPS with 20 ms between deltas and a 25.3 ms
retained rerun. [Browser probe](scripts/check_navigation.py) · [Gap review and live results](GAP_REVIEW.md)

## Host limits

- Streamlit 1.40 gives dialogs a generic accessible name. Its explicit
  **Close dialog** button updates the bound state. Current Streamlit exposes the
  dialog title and updates the state on native dismissal.
- Native widgets follow the Streamlit app theme. Per-view theme overrides apply
  to charts. The browser's selected theme is available to Python on Streamlit
  versions that expose `st.context.theme`.
- MCP callers provide their own client through the documented tool-provider
  protocol. Option cards use native selection widgets.
