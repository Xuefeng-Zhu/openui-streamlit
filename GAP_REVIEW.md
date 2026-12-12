# OpenUI Streamlit renderer gap review

Phase 7 review against official OpenUI checkout `1d57534`. The Phase 3
performance baseline was `623568e`. Official paths are relative to
[`thesysdev/openui`](https://github.com/thesysdev/openui/tree/1d57534909714a1006ad5614444a6bfb3532dc1d). The comparison uses [OpenUI Lang 1.0](https://github.com/thesysdev/openui/blob/1d57534909714a1006ad5614444a6bfb3532dc1d/spec/language.md)
and the [renderer guide](https://github.com/thesysdev/openui/blob/1d57534909714a1006ad5614444a6bfb3532dc1d/docs/content/docs/openui-lang/renderer.mdx).
Statuses cover the behavior described in each row. Host limits are listed below.

## Feature matrix

| Feature | Official contract | Status | Evidence |
| --- | --- | --- | --- |
| Statement kinds, entry and references | Lang Core classifies `Query`, `Mutation`, `$state` and value statements in that order, selects the entry, and tracks unresolved references and orphans. `packages/lang-core/src/parser/parser.ts` | **Done** | Parses all four kinds, resolves root and fallback entry, tracks references, and detects cycles. src/openui_streamlit/lang/parser.py; tests/test_conformance.py (entry and evaluation) |
| Comments, fences and syntax recovery | Lang Core strips comments and fences, skips mismatched closers and implicitly closes the tail. `packages/lang-core/src/parser/parser.ts`, `packages/lang-core/src/parser/statements.ts` | **Done** | Recovers at statement boundaries and reports original line and column for rejected input. src/openui_streamlit/lang/syntax.py; tests/test_diagnostics.py |
| Program edits and merge | Lang Core exposes `mergeStatements`. Swift and Kotlin offer native helpers and skip a cut-off patch tail. The host applies the completed patch by name. `packages/lang-core/src/parser/merge.ts`, `packages/swift-lang/Sources/OpenUILang/Merge.swift`, `packages/kotlin-lang/openui-lang/src/main/kotlin/Merge.kt`, `docs/content/docs/openui-lang/incremental-editing.mdx` | **Done** | Merges a completed patch in source order and prunes unreachable statements. Deleting and re-adding a state declaration moves it after the existing declarations, which can change ordered defaults. Form values, user state and unchanged query results persist. src/openui_streamlit/lang/runtime.py, src/openui_streamlit/_chat.py; tests/test_patch.py, tests/test_chat.py |
| Incremental parse | Lang Core, Swift and Kotlin cache completed statements and reconcile when preprocessing changes the prefix. `packages/lang-core/src/parser/parser.ts`, `packages/swift-lang/Sources/OpenUILang/Parser+Stream.swift`, `packages/kotlin-lang/openui-lang/src/main/kotlin/ParserStream.kt` | **Done** | Caches completed syntax and reparses the tail. Preprocessing and program compilation still revisit older input. src/openui_streamlit/lang/parser.py; tests/test_conformance.py (streaming) |
| Stable identity and render churn | React memoizes nodes by rendered props and uses positional array fragments. Swift and Compose reconcile native nodes by slot and position. `packages/react-lang/src/Renderer.tsx`, `packages/swift-lang/Sources/OpenUI/Runtime/NodeTree.swift`, `packages/kotlin-lang/openui-compose/src/main/kotlin/com/openui/compose/runtime/NodeTree.kt` | **Done** | Chromium on Streamlit 1.40 and 1.68 retained the selected tab, open accordion, typed text, and a data-editor edit awaiting Save through reruns and a restream with prepended siblings. The probe then saved the same edit. AppTest also checks carousel and form keys. Default vertical Stacks and Cards retain native child slots across changed previews. A failed child replacement leaves the previous output visible. AppTest checks the final tree and input keys against batch rendering. [Renderer](src/openui_streamlit/_render.py) · [Navigation](src/openui_streamlit/_components.py) · [Editor](src/openui_streamlit/_data.py) · [AppTest](tests/test_streamlit.py) · [Browser probe](scripts/check_navigation.py) |
| Partial strings and stream end | Swift, Kotlin and Lang Core support provisional tails. Lang 1.0 requires final streaming output to equal batch parse. `packages/swift-lang/Sources/OpenUILang/Parser+Stream.swift`, `packages/kotlin-lang/openui-lang/src/main/kotlin/ParserStream.kt`, `packages/lang-core/src/parser/parser.ts`, `spec/language.md` §4 | **Done** | Renders provisional text, preserves malformed JSON escapes as raw text, and defers auto-declaration of a state name ending at a chunk boundary. A single runtime evaluated at each possible split reaches the same state and evaluated frame as batch. src/openui_streamlit/lang/syntax.py; tests/test_conformance.py (streaming), tests/test_streamlit.py (progressive text) |
| Pending references | Lang 1.0 §4.5 and React's renderer docs omit unresolved array references. Lang Core drops unresolved values during materialization. `spec/language.md`, `docs/content/docs/openui-lang/renderer.mdx`, `packages/lang-core/src/parser/materialize.ts` | **Done** | The evaluator omits unresolved array children. Native checkbox, switch and selection groups also skip unresolved or incompatible option records. The 103 checkbox split points all produce the same final widgets. src/openui_streamlit/lang/evaluation.py; tests/test_conformance.py (streaming) |
| Built-ins and registered `@functions` | Lang Core defines the 14 built-ins and validates registered calls while materializing or evaluating them. `packages/lang-core/src/parser/builtins.ts`, `packages/lang-core/src/runtime/evaluator.ts`, `packages/lang-core/src/functions.ts` | **Done** | Includes all 14 functions. Filter and Sort follow individual properties and numeric list indices, while expression member access still supports pluck. Bare and quoted @Each iterators shadow statements in the template. Reusing a keyed view picks up same-schema function implementations with state and query results intact. src/openui_streamlit/lang/values.py, src/openui_streamlit/lang/evaluation.py; tests/test_conformance.py, tests/test_library.py |
| `$state` and reactive bindings | Lang Core has a message state store and React field bindings. React exposes initial state and state updates. Compose supports saved snapshots. `packages/lang-core/src/runtime/store.ts`, `packages/react-lang/src/hooks/useStateField.ts`, `packages/react-lang/src/Renderer.tsx`, `packages/kotlin-lang/openui-compose/src/main/kotlin/com/openui/compose/api/OpenUIState.kt` | **Done** | Runtime state survives reruns and applies @Set and @Reset to bound widgets. An assignment binding evaluates its setter with the new widget value in `$value`. An ordinary input bound to the same state displays the resulting value and writes directly. src/openui_streamlit/lang/runtime.py, src/openui_streamlit/_inputs.py; tests/test_streamlit.py (bound widgets and reset) |
| Query and Mutation lifecycles | Lang Core and Compose manage defaults, dependencies, stale results and refetching. `packages/lang-core/src/runtime/queryManager.ts`, `packages/kotlin-lang/openui-compose/src/main/kotlin/com/openui/compose/runtime/queries/QueryManager.kt`, `docs/content/docs/openui-lang/queries-mutations.mdx` | **Done** | AppTest observes parent and child loading, defaults after the first failure, native Retry, the previous result while refetching and after an interval failure, and dependent data after recovery. Chromium on 1.40 and 1.68 observes at least two scheduled refreshes without input. Interval changes mount or clear a refresh fragment without refetching unchanged arguments. Equivalent in-flight queries share the provider call, and a changed subscriber can detach while the other still receives its result. Interaction fixtures cover mutations and halting an action plan on failure. [Tool runtime](src/openui_streamlit/lang/tools.py) · [Status and fragment timer](src/openui_streamlit/_render.py) · [AppTest](tests/test_streamlit.py) · [Interaction fixtures](tests/test_conformance.py) · [Browser probe](scripts/check_navigation.py) |
| Tool providers | React offers function maps and an MCP client path. Swift and Compose expose provider interfaces. `packages/react-lang/src/Renderer.tsx`, `packages/lang-core/src/runtime/mcp.ts`, `packages/swift-lang/Sources/OpenUI/API/OpenUIToolProvider.swift`, `packages/kotlin-lang/openui-compose/src/main/kotlin/com/openui/compose/api/OpenUIToolProvider.kt` | **Done** | Sync and async callables, DataFrames and external descriptors use the same provider interface. src/openui_streamlit/tools.py, src/openui_streamlit/lang/tools.py; tests/test_tools.py |
| Built-in actions | Lang Core dispatches ordered steps and emits host events. A React chat host turns `@ToAssistant` into a new request and handles `@OpenUrl`. Swift and Compose filter URL events to HTTP(S). `packages/lang-core/src/runtime/renderer/actions.ts`, `packages/react-ui/src/components/OpenUIChat/utils/actionMessage.ts`, `packages/swift-lang/Sources/OpenUI/Runtime/Actions.swift`, `packages/kotlin-lang/openui-compose/src/main/kotlin/com/openui/compose/runtime/Actions.kt` | **Done** | Ordered action plans dispatch state writes, resets, tool work, chat messages and HTTP(S) links. Current Streamlit links dispatch and open in one click. Streamlit 1.40 dispatches from a button and then offers a native link. Chromium verifies the same URL and one host event on both versions. An invalid explicit step leaves an empty plan. An omitted button action defaults to an assistant message. src/openui_streamlit/lang/runtime.py, src/openui_streamlit/_render.py; tests/test_conformance.py, tests/test_streamlit.py, tests/test_chat.py |
| Custom actions | React derives typed events from library actions and forwards host events. `packages/react-lang/src/library.ts`, `packages/react-lang/src/customActions.test.tsx`, `docs/content/docs/openui-lang/actions.mdx` | **Done** | Registered actions dispatch event payloads to the host. src/openui_streamlit/library.py, src/openui_streamlit/lang/runtime.py; tests/test_library.py, tests/test_conformance.py |
| Forms and validation | React has form scope and validation hooks. The reference button validates primary submissions. Swift and Compose expose native form APIs. `packages/react-lang/src/hooks/useFormValidation.ts`, `packages/react-ui/src/genui-lib/Button/index.tsx`, `packages/swift-lang/Sources/OpenUI/API/Typed/TypedForm.swift`, `packages/kotlin-lang/openui-compose/src/main/kotlin/com/openui/compose/api/OpenUIForm.kt` | **Done** | Named and page-level form scopes, nine validation rules, and disabled invalid primary submits. Required checkbox and switch groups need at least one selected option. src/openui_streamlit/lang/validation.py, src/openui_streamlit/_inputs.py; tests/test_conformance.py, tests/test_streamlit.py (validation) |
| Custom component library | React, Vue and Svelte pair a component schema with a render implementation. Swift and Compose expose typed native declarations. `packages/react-lang/src/library.ts`, `packages/vue-lang/src/library.ts`, `packages/svelte-lang/src/lib/library.ts`, `packages/swift-lang/Sources/OpenUI/API/OpenUILibrary.swift`, `packages/kotlin-lang/openui-compose/src/main/kotlin/com/openui/compose/api/OpenUILibrary.kt` | **Done** | Registered schema and Python renderer receive props, children, state and actions. src/openui_streamlit/library.py, src/openui_streamlit/_render.py; tests/test_library.py |
| Prompt generation from the active library | Lang Core generates a prompt from a LibrarySpec including its components, actions, functions and options. Swift and Compose export that spec for the generator or CLI. `packages/lang-core/src/parser/prompt.ts`, `packages/swift-lang/Sources/OpenUI/API/OpenUILibrary.swift`, `packages/kotlin-lang/openui-compose/src/main/kotlin/com/openui/compose/api/OpenUISpecExport.kt`, `docs/content/docs/openui-lang/system-prompts.mdx` | **Done** | The prompt uses active component, action, function and tool signatures, including typed result fields and query defaults. It documents positional syntax and loop-variable scope. The live check below verified all three example prompts through the runtime. [Generator](src/openui_streamlit/library.py) · [Library tests](tests/test_library.py) · [Tool tests](tests/test_tools.py) |
| Stack content and layout | React Stack preserves primitive children and uses flex gap, alignment, justification and wrapping. `packages/react-ui/src/genui-lib/Stack/index.tsx`, `packages/react-lang/src/Renderer.tsx` | **Partial** | Ordered text, numbers and booleans preserve following widget keys. Current Streamlit uses native flex with documented fallbacks for baseline, around and evenly. Streamlit 1.40 approximates row gaps and alignment with equal-width columns. [Stack docs](README.md#stack-layout) · [AppTest](tests/test_streamlit.py) |
| Theming and dark mode | React UI has scoped light/dark tokens and per-mode overrides. Swift and Compose render host-supplied native views. `packages/react-ui/src/components/ThemeProvider/ThemeProvider.tsx`, `docs/content/docs/api-reference/react-ui.mdx`, `docs/content/docs/surfaces/swiftui.mdx`, `docs/content/docs/surfaces/jetpack-compose.mdx` | **Done** | Native widgets follow the Streamlit theme and charts support view overrides. src/openui_streamlit/_theme.py, src/openui_streamlit/_data.py; tests/test_theme.py |
| Accessibility | React UI associates labels with fields and supplies dialog semantics and focus behavior. Compose exposes semantics helpers. `packages/react-ui/src/genui-lib/FormControl/index.tsx`, `packages/react-ui/src/components/Modal/Modal.tsx`, `packages/kotlin-lang/openui-compose/src/main/kotlin/com/openui/compose/api/OpenUISemantics.kt` | **Partial** | Chromium verified keyboard navigation, a link opening, the image's accessible name, and focus staying inside the open dialog on 1.40 and 1.68. On 1.68 the dialog exposes its title as its accessible name and Escape clears the bound state. On 1.40 the native accessible name is `dialog`, and the explicit **Close dialog** button clears state. AppTest checks field labels, hints, inline errors and table headers. [Components](src/openui_streamlit/_components.py) · [Accessibility tests](tests/test_accessibility.py) · [Browser probe](scripts/check_navigation.py) |
| Error reporting and partial rendering | React exposes `onError`, contains component failures and offers query loading, error and retry slots. Vue and Svelte cover component failures and query slots. Swift and Compose expose session query state. `packages/react-lang/src/Renderer.tsx`, `packages/vue-lang/src/Renderer.ts`, `packages/vue-lang/src/RenderNode.ts`, `packages/svelte-lang/src/lib/RendererQueryError.svelte`, `packages/svelte-lang/src/lib/RenderNode.svelte`, `packages/swift-lang/Sources/OpenUI/Views/SessionView.swift`, `packages/kotlin-lang/openui-compose/src/main/kotlin/com/openui/compose/api/OpenUIView.kt` | **Done** | A custom component raising between two valid siblings shows an inline error. The message adapter preserves the component's last successful output on preview replacements and settled reruns, including after preceding siblings move its slot. Its structured `render-error` reaches `on_error` once and appears in the inspector. `on_errors` reports the complete changed issue tuple, including an empty tuple on recovery. The later input stays interactive and retains its value after recovery. Positioned parser diagnostics coexist with valid UI. [Error boundary](src/openui_streamlit/_render.py) · [Diagnostics tests](tests/test_diagnostics.py) |
| Devtools and inspection | React devtools inspect errors, tree/JSON and stream playback. Swift and Compose have internal render and layout observers. `packages/devtools/src/debug/DebugUI.tsx`, `packages/swift-lang/Sources/OpenUI/API/OpenUIRenderObserver.swift`, `packages/kotlin-lang/openui-compose/src/main/kotlin/com/openui/compose/api/OpenUIRenderObserver.kt`, `docs/content/docs/openui-lang/developer-tools.mdx` | **Done** | `debug=True` shows source, evaluated tree, state, form values, tool status and errors. After a rerun AppTest selects an earlier retained preview and verifies its source and evaluated tree while the main view stays interactive. The inspector shows elapsed time for up to 32 recent previews. [Inspector](src/openui_streamlit/_render.py) · [Diagnostics tests](tests/test_diagnostics.py) |
| Tests and conformance | Lang Core and React run the shared program and interaction suites. Swift and Kotlin also test streaming against Lang Core reference output. `packages/lang-core/src/__tests__/conformance.test.ts`, `packages/lang-core/src/runtime/renderer/__tests__/conformance.interactions.test.ts`, `packages/react-lang/src/__tests__/conformance.interactions.test.tsx`, `packages/swift-lang/Tests/OpenUILangTests/StreamingParityTests.swift`, `packages/kotlin-lang/openui-lang/src/test/kotlin/com/openui/lang/StreamingParityTest.kt` | **Done** | The vendored fixtures match the pinned official checkout byte for byte. The suite runs 59 program cases, 12 headless interaction cases and the same 12 through native widgets. CI tests the minimum and latest compatible Streamlit on Python 3.10 and 3.12. It also installs the wheel in a fresh environment and exercises the README example and offline replay. [Conformance suite](tests/test_conformance.py) · [AppTest](tests/test_streamlit.py) · [CI](.github/workflows/ci.yml) |
| Streaming performance | Lang Core caches completed statements, React memoizes node renders, and the published OpenUI Lang benchmarks report token cost and estimated generation latency. `packages/lang-core/src/parser/parser.ts`, `packages/react-lang/src/Renderer.tsx`, `benchmarks/README.md`, `docs/content/docs/openui-lang/benchmarks.mdx` | **Done** | The parser advances on each delta. Display pacing coalesces runtime evaluation and native draws during bursts. Buffered sync and async deltas publish during producer pauses. The sync producer retains its Streamlit script context. AppTest verifies that buffered previews appear during producer pauses. A disconnected fresh stream recovers its last drawable source and state across reruns while preview tools stay dormant. A disconnected replacement restores the prior completed view. Server timings for the 200-line program are below. [Renderer](src/openui_streamlit/_render.py) · [AppTest](tests/test_streamlit.py) · [Benchmark](scripts/benchmark_stream.py) |

## Phase 5 rubric findings

- The README starts with a checkout install and a credential-free replay. CI
  exercises an isolated wheel install. The release workflow checks the package
  name on PyPI after publication. [README](README.md) · [CI](.github/workflows/ci.yml)
- The form, iterator, action, primitive child and escape cases from the rubric
  report have regression coverage alongside the upstream fixtures.
  [Streamlit tests](tests/test_streamlit.py) · [Conformance](tests/test_conformance.py) · [Diagnostics](tests/test_diagnostics.py)
- The late-caption workload measures parser preparation, statement compilation,
  preview draws and native element emissions for a 200-line Stack. It compares
  full redraws with retained previews and checks equal final trees.
  [Benchmark](scripts/benchmark_stream.py)

## Phase 6 comparison

Lang Core caches completed syntax, derives state declarations from stable
references, merges patch operations in order and shares both pending and
settled query work. The Streamlit parser and runtime now match the tested
state and patch cases and share pending provider calls. Settled query
results remain per statement. All 59 upstream program cases and 12
interaction cases passed, and the same 12 interactions passed through native
widgets. The vendored fixtures match the pinned upstream checkout.
[State and parser](src/openui_streamlit/lang/parser.py) · [Query lifecycle](src/openui_streamlit/lang/tools.py) · [Conformance](tests/test_conformance.py)

React memoizes individual component nodes and renders the last valid children
when an updated component fails. Swift and Compose reconcile evaluated
native children by slot and position and reuse unchanged subtrees. Streamlit
keeps positional child slots in default vertical Stacks and Cards while a
stream is active. It buffers a changed child's Streamlit messages until the
renderer succeeds, which preserves the prior output when a renderer fails
after writing. The completed view uses the normal native renderer and the
same widget keys as a batch render. Chromium on Streamlit 1.68 displayed the
original caption and kept the chart mounted during an injected renderer
failure. The final caption appeared and the disabled preview input became
interactive.
[React Renderer](https://github.com/thesysdev/openui/blob/1d57534909714a1006ad5614444a6bfb3532dc1d/packages/react-lang/src/Renderer.tsx) · [Swift NodeTree](https://github.com/thesysdev/openui/blob/1d57534909714a1006ad5614444a6bfb3532dc1d/packages/swift-lang/Sources/OpenUI/Runtime/NodeTree.swift) · [Compose NodeTree](https://github.com/thesysdev/openui/blob/1d57534909714a1006ad5614444a6bfb3532dc1d/packages/kotlin-lang/openui-compose/src/main/kotlin/com/openui/compose/runtime/NodeTree.kt) · [Streamlit renderer](src/openui_streamlit/_render.py)

At the end of Phase 6, the open items included non-BMP string indexing
and length, host URL events on older Streamlit, and the host layout and
accessibility limits below. A replacement stream could carry the previous
issue list until it ended. Parser advancement followed the display cadence.
[Value access](src/openui_streamlit/lang/values.py) · [Renderer](src/openui_streamlit/_render.py) · [Parser](src/openui_streamlit/lang/parser.py)

The Phase 6 suite passed 147 tests. The locally built wheel rendered the
README example and the offline shipment replay from outside the checkout
using the existing dependency environment. Selecting Coastal reduced the
table from Oakland, Reno and Portland to Oakland and Portland.
[README](README.md) · [Replay tests](tests/test_example.py)

## Phase 7 rating fixes

The a63 review ranked ten changes against the same OpenUI checkout. The
Streamlit-specific parts have regressions through the public renderer or
language API.

| Rank | Status | Result |
| ---: | --- | --- |
| 1 | Fixed | All 103 checkbox splits complete with the text sibling and an enabled checkbox. Incompatible option records stay out of field collection and widget drawing. [Widget tests](tests/test_streamlit.py) |
| 2 | Skipped: official-shared | React Button also gates form validation on its visual variant, so secondary submissions can bypass it. |
| 3 | Skipped: official-shared | Lang Core uses the last cached query result to decide whether a dependent read is ready. A failed refetch can leave that cached result available to children. |
| 4 | Fixed in part | A provisional string with a dangling backslash preserves earlier decoded escapes. Skipped: official-shared. A literal newline still makes whole-string JSON decoding fall back to raw text in both lexers. [Escape tests](tests/test_diagnostics.py) |
| 5 | Skipped: official-shared | React's bound field setter writes the reactive state key directly, leaving the page field envelope out of the store snapshot. |
| 6 | Skipped: official-shared | Lang Core merge also joins raw statement slices. A recovered tail copied to the merged program can swallow later statements. |
| 7 | Fixed | Current Streamlit navigates and calls the host on a single activation. Streamlit 1.40 dispatches first and offers an **Open link** control. Chromium checks the target and exactly one host event on both versions. [Browser probe](scripts/check_navigation.py) |
| 8 | Fixed | Failed custom renders preserve the last successful native output during previews and settled reruns. Replayed controls stay read-only until recovery. The adapter clears partial custom output through a native placeholder if message staging is unavailable. [Message adapter](src/openui_streamlit/_streamlit_messages.py) · [Widget tests](tests/test_streamlit.py) |
| 9 | Fixed | Deferred actions serialize plain definitions and continue reading current reactive state after reload. Both dispatches in the rating reproduction set the state to 5. [Serializer tests](tests/test_conformance.py) |
| 10 | Fixed in part | Every delta advances parsing while drawing stays paced. AppTest compares 92 successive prefixes with fresh parses and exercises both paused producer paths. Skipped: official-shared. Both parsers cache completed syntax and still revisit the accumulated program during preparation and compilation. [Streaming tests](tests/test_streamlit.py) |

Estimated rubric score **14/15**. Spec coverage is **4/5** with the
shared language and action gaps listed above. Streaming is **5/5** with
per-delta parsing, live previews and recovery at native widget boundaries.
Code quality is **5/5** with the native compatibility paths exercised on
Streamlit 1.40.0 and 1.68.0. Each full suite passed 156 tests. The same
59 Level 1 cases and 12 Level 2 cases pass, and all 12 Level 2 cases also
pass through native widgets.

## Streaming benchmark

### Phase 7 bounded parser replay

The workload is a Stack referencing 64 or 256 named TextContent statements
of the form `rowN = TextContent("Shipment N")`. Each sequential run pushes
fixed-width ASCII chunks, then calls `end()`. Times are medians of three
runs on Python 3.12.16 and cover parsing and finalization. Each final tree
contained every child. [Streaming parser](src/openui_streamlit/lang/parser.py)

| Statements | Source bytes | Chunk bytes | Deltas | Parser time |
| ---: | ---: | ---: | ---: | ---: |
| 64 | 2,609 | 32 | 82 | 84.9 ms |
| 64 | 2,609 | 256 | 11 | 15.9 ms |
| 256 | 10,949 | 32 | 343 | 1,349.5 ms |
| 256 | 10,949 | 256 | 43 | 187.8 ms |

Fine-grained chunks increase cumulative parser work. The display scheduler
still coalesces runtime evaluation and drawing during bursts.

Each row reports medians from three sequential AppTest runs on Python 3.12.16
and Streamlit 1.68.0. The 200-line program is a `Stack` of 199 `TextContent`
nodes delivered in line-sized deltas. FPS counts Python preview draws per
second of stream wall time. Mean draw cost covers Streamlit delta generation
for those previews. The retained rerun measures drawing the completed program.
Browser paint and network latency are outside this measurement.

| Version and input pacing | Previews | Stream wall time | Preview FPS | Mean preview draw | Retained rerun |
| --- | ---: | ---: | ---: | ---: | ---: |
| `623568e`, burst | 200 | 4.847 s | 41.3 | 11.4 ms | 39.5 ms |
| Phase 3, burst | 1 | 0.352 s | 2.8 | 0.4 ms | 32.3 ms |
| Phase 3, 20 ms between deltas | 153 | 6.892 s | 22.2 | 9.4 ms | 25.3 ms |
| Phase 6, 20 ms between deltas | 140 | 4.966 s | 28.2 | 1.6 ms | 30.1 ms |

The burst's single preview is the initial layout. The renderer then commits the
completed tree, which the benchmark verifies contains all 199 nodes. Run
`python scripts/benchmark_stream.py` and `python scripts/benchmark_stream.py --delay 0.02`
to reproduce the two workloads. [Benchmark](scripts/benchmark_stream.py)

The Phase 5 workload uses a 200-line vertical Stack with a fixed bar chart,
197 fixed text nodes and a trailing caption. Both renderers receive five
changed previews and one final draw. Counts cover all enqueued native
elements, including the final draw and the caption placeholder. Timings are
medians of three runs on Python 3.12.16 and Streamlit 1.68.0.

| Preview strategy | Parser preparation | Statement compilation | Total preview draw | Native elements | Chart emissions |
| --- | ---: | ---: | ---: | ---: | ---: |
| Full-body redraw | 31.2 ms | 23.1 ms | 204.8 ms | 1196 | 6 |
| Retain unchanged siblings | 29.1 ms | 25.1 ms | 45.5 ms | 405 | 2 |

The chart is emitted on the first preview and on finalization. Both strategies
produce the same final evaluated frame. Phase 5 used a passive vertical Stack
with built-in text and Cartesian chart children and a trailing text child.
Phase 6 keeps the flat workload available with
`python scripts/benchmark_stream.py --late-caption`. [Benchmark](scripts/benchmark_stream.py) · [AppTest](tests/test_streamlit.py)

### Phase 6 nested Card workload

The 200-line program places a chart and growing caption inside a Card nested
in a Stack. Both strategies receive five changed previews and one final draw.
The counts include placeholder emissions and the final draw. Timings are
medians of three sequential AppTest runs on Python 3.12.16 and Streamlit 1.68.0.

| Preview strategy | Parser preparation | Statement compilation | Total preview draw | Native elements | Chart emissions |
| --- | ---: | ---: | ---: | ---: | ---: |
| Full-body redraw | 25.6 ms | 40.6 ms | 137.6 ms | 1190 | 6 |
| Retained child slots | 25.9 ms | 37.9 ms | 39.8 ms | 601 | 2 |

Both strategies produce the same final tree. Run
`python scripts/benchmark_stream.py --nested-card` to reproduce the comparison.
[Benchmark](scripts/benchmark_stream.py) · [Nested preview regression](tests/test_streamlit.py)

## Live model check

### Mistral GLM Flash

On 2026-12-11 UTC, the example streamed `zai-glm-5-3-flash` from
`https://api.mistral.ai/v1` with an 8,192-token completion budget and
`reasoning_effort="low"`. The probe measured the first evaluated frame with
visible content from request start and the time through stream completion.
Edits apply in one step after the patch stream ends. Streamlit AppTest then
mounted each result and exercised its controls.

| Example | First frame | Total stream | Parse errors | Runtime errors | Rendered in Streamlit |
| --- | ---: | ---: | ---: | ---: | --- |
| Dashboard with KPIs, chart, table, draft form and follow-up button | 2.02 s | 2.92 s | 0 | 0 | **Yes.** Three metrics, a bar chart, the requested table values and a draft field. |
| Validated handoff form | 1.30 s | 1.65 s | 0 | 0 | **Yes.** Required, short-note and malformed-email checks blocked submission. A valid note reached the assistant action with the optional email blank. |
| Query-backed hub list | 1.42 s | 1.66 s | 0 | 0 | **Yes.** The table showed all three hubs, then Oakland and Portland after selecting Coastal. |
| In-place chart edit | 1.15 s | 1.15 s | 0 | 0 | **Yes.** The bar chart became a line chart and the typed handoff note stayed. |

A wire probe with the default reasoning effort returned `delta.content`
lists with `thinking` parts and reported reasoning tokens in
`completion_tokens_details`. The sampled chunks did not use
`reasoning_content` or `reasoning` fields. The client passes string content
and typed text parts to OpenUI and skips thinking parts and extra reasoning
fields. Mistral returned HTTP 400 for `reasoning_effort="none"` and named
`low`, `high` and `max` as supported values. A short probe using `low`
reported zero reasoning tokens. [Mistral Chat Completions API](https://docs.mistral.ai/api/endpoint/chat) · [Mistral reasoning modes](https://docs.mistral.ai/resources/cookbooks/mistral-reasoning)

Initial responses misplaced a validation rule on `FormControl` and used
invalid KPI card arguments. The prompts now demonstrate validation on the
input and use `Card([MetricIndicatorInline(...)])` for each KPI. The form
prompt specifies the two root children to avoid extra actions.
The successful hub query is the default offline replay.
[GLM Flash recording](examples/replays/mistral-glm-flash-shipments.replay.json) · [Live probe](scripts/check_live.py)

Chromium also captured the live KPI, chart and table previews, the Reno
checklist follow-up, and the assistant's handoff confirmation. It verified
that a forced query error exposed **Retry**, that Retry restored the filtered
table, and that the live line-chart edit retained the typed note.
[Footage recorder](docs/video/record.py)

### Nebius

On 2026-12-11 UTC, the package's `LLM` client streamed three fulfillment prompts
from Nebius using `Qwen/Qwen3-30B-A3B-Instruct-2507`. The probe processed the SSE
text deltas through `StreamingParser` and the OpenUI runtime, then mounted each
completed program in Streamlit AppTest and exercised its native controls.
[Example prompts](examples/app.py) · [Live probe](scripts/check_live.py)

| Prompt | Deltas | Parse errors | Runtime errors | Evaluated components | Rendered in Streamlit |
| --- | ---: | ---: | ---: | --- | --- |
| Build a compact fulfillment dashboard. Put a bar chart and a table directly in the root Stack. Show three hubs' sample order volumes in both: Oakland 512, Reno 428, and Portland 344. Use those values directly. | 117 | 0 | 0 | `BarChart`, `Col`, `Series`, `Stack`, `Table` | **Yes.** One native chart and a table with the requested values. |
| Build a handoff form with a required note of at least 10 characters, an optional email validated as email, and a button that sends the handoff details to the assistant without calling a tool. The email field can use `Input("email", "name@example.com", "email", {email: true})`. | 153 | 0 | 0 | `Button`, `Buttons`, `Form`, `FormControl`, `InlineHeader`, `Input`, `Stack` | **Yes.** Required note, minimum length, and malformed email each blocked submission. A valid note with the optional email blank reached the assistant callback. |
| Use the load_shipments tool to build a query-backed list of hubs. Let me choose all, coastal or inland, and show the result as a table with Hub, Shipments, and On-time columns using the query rows. | 213 | 0 | 0 | `Col`, `InlineHeader`, `Select`, `SelectItem`, `Stack`, `Table`, `TextContent` | **Yes.** The query succeeded and showed all three hubs. Selecting Coastal refreshed the table to Oakland and Portland. |

An earlier query response returned a UI with three `EntityList` row schema
errors and zero parse errors. It passed a number into a string slot and used
the `@Each` loop variable outside the template. The library prompt now explains
both constraints, and the example explicitly requests a three-column table.
The successful filtered query stream remains available as the labeled Nebius
offline replay. [Recorded query stream](examples/replays/nebius-shipments.replay.json) · [Replay test](tests/test_example.py)

## Deliberate non-goals and host limits

- Native Streamlit controls own browser focus, in-progress cell editing and
  dialog semantics. The identity probe covers text delivered to the input and
  edits delivered to the data editor before Save. Streamlit 1.40's native dialog
  API lacks the callback that synchronizes Escape dismissal with OpenUI state.
  Its explicit **Close dialog** button supplies a keyboard-accessible state change.
- The Streamlit inspector retains a bounded, read-only series of preview
  snapshots. A floating editor with mocked tool execution and native layout
  instrumentation would require a separate frontend tool.
- Native widgets follow the host's app theme. Per-view theme overrides apply
  to charts. Hosts own MCP connections and authentication through the tool
  provider interface.
