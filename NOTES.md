# OpenUI Streamlit

## Run the replay

From the project checkout, install the package and launch the example.

```sh
uv venv
uv pip install -e .
.venv/bin/streamlit run examples/app.py
```

The sidebar starts in **Replay (offline)**. The saved stream uses sample shipment
data. Changing the region reruns the query. Saving a valid handoff runs a mutation,
adds a user turn to the chat, and clears the note.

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
- `stream(chunks, key=...)` accepts synchronous or asynchronous text deltas and
  draws previews into an `st.empty()` slot. The evaluator omits unresolved array
  children. Disabled preview widgets use distinct keys within the script run.
  Final widgets use the same identity keys as `render`, so a host can pass the
  returned runtime to `render` on subsequent reruns.
- The runtime starts queries at stream end, refreshes them on dependency changes,
  and awaits mutations in action order. The renderer shows loading, completion,
  and error status. Failed queries have a native **Retry** button. Timed query
  refresh uses `st.fragment`.
- Keyed form fields show inline errors for the nine OpenUI validation rules.
  Primary submit actions are enabled when the form is valid. The runtime handles
  `@Set`, `@Reset`, and `@Run`. `@ToAssistant` and custom events reach
  `on_action`. `@OpenUrl` uses an HTTP(S) link button. An action plan can surface
  a link after its preceding steps run.
- `Library` pairs a schema with optional Python functions and component
  renderers. `PythonTools` adapts sync and async callables, tool providers, and
  explicitly registered DataFrames.

## Component mapping

| OpenUI component | Streamlit primitive |
| --- | --- |
| `Stack`, `Card` | Current container, `st.columns` for rows, and `st.container` with an optional border for cards |
| `CardHeader`, `InlineHeader` | `st.subheader` and `st.caption` |
| `TextContent`, `MarkDownRenderer` | `st.markdown` or `st.caption` for small text |
| `Callout`, `TextCallout` | `st.info`, `st.success`, `st.warning`, or `st.error` |
| `Image`, `ImageBlock`, `ImageGallery` | `st.image` with captions, with `st.columns` for galleries |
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
| `Tabs`, `TabItem`, `Accordion`, `AccordionItem` | Content panes in `st.tabs` or `st.expander` |
| `Carousel` | Numbered `st.tabs` with a bordered slide container |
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
| Additional AppTest cases, including the offline example | 9 / 9 |
| Fixture directory matches the adjacent OpenUI checkout byte for byte | 1 / 1 |
| Total pytest | 93 / 93 |

The additional AppTest cases cover progressive text, disabled previews, final
batch equivalence, form validation, stable keys, state reset, range sliders,
query retry and refresh, and charts and tables. All 84 bundled component
signatures have a registered renderer. AppTest checks the native link and its
URL in the two fixtures with `@OpenUrl`. The headless cases verify the full
event payload and ordering. The fixture MIT notice is in `tests/fixtures/LICENSE`.

All tests pass on Python 3.12 with Streamlit 1.68.0 and on Python 3.10 with
Streamlit 1.40.0. Both expose `st.fragment`, `st.chat_input`, and `st.data_editor`.
Streamlit 1.40.0 emits an Altair theme deprecation warning. `uv build` produces
the wheel and source distribution, and the example renders and responds to a
region change with the wheel installed in a fresh virtual environment.

## Remaining work

- Phase 2 will wire the example's **Live LLM (Phase 2)** option to the
  OpenAI-compatible stream reader. The stub shows the configured endpoint and
  model, which default to Nebius Token Factory and
  `Qwen/Qwen3-30B-A3B-Instruct-2507`.
- Visual styling follows native Streamlit controls. Carousel navigation uses
  tabs, option cards use selection widgets, and React-specific styling props
  have limited equivalents. The renderer uses no custom frontend components.
- Browser verification is pending for tab navigation, dialog dismissal,
  editable cells, and opening links. On older Streamlit versions a standalone
  URL button opens the link without a Python click callback.
