# OpenUI Lang conformance

The Python suite and wheel checks passed with Streamlit 1.40.0 on Python
3.10.22 and 3.12.16, with Streamlit 1.65.0 on Python 3.10.22, and with
Streamlit 1.68.0 on Python 3.12.16. The Chromium checks passed with
Streamlit 1.68.0 on Python 3.12.16. In one repeat during the Python suite,
the offline replay timed out waiting for the region menu to open.

Run the Python tests with `python -m pytest`. The browser checks use
`scripts/check_navigation.py` with the navigation app and offline replay running.

| ID | Behavior | Test | Status |
|---|---|---|---|
| C1 | OpenUI 1.0 programs and mounted interactions match the fixtures. | [test_level_one](tests/test_conformance.py) and [test_level_two_streamlit_widgets](tests/test_streamlit.py) | Pass |
| C2 | Required fields block submissions and mutations across button styles. Local state actions remain available. | [Signup and secondary form actions](tests/test_streamlit.py) | Pass |
| C4 | Page events include typed bound and unbound fields alongside state variables. | [Page events](tests/test_streamlit.py) | Pass |
| C5 | Failed mutations preserve the provider's message and recovery hint. | [Tool failures](tests/test_tools.py) | Pass |
| C6 | Invalid and aliased calls stay inert. Registered actions require validated calls. Omitted actions use the label. | [Button actions](tests/test_streamlit.py) | Pass |
| C10 | Deferred actions capture inline loop variables and resolve separate declarations in their own scope before and after serialization. | [Iteration and serialization](tests/test_conformance.py) | Pass |
| C13 | An unfinished binary expression keeps its text prefix and reports a missing operand at completion. | [Diagnostics](tests/test_diagnostics.py) | Pass |
| C15 | Completed streams match batch parsing. Stable statements retain compilation across chunks and late fences replace prior diagnostics. | [Chunk boundaries](tests/test_conformance.py) and [prefix reuse and diagnostics](tests/test_diagnostics.py) | Pass |
| C17 | Previews show text, disabled form fields and typed value changes. Row replacements and conditional updates remove obsolete children during producer pauses. | [Preview and signup tests](tests/test_streamlit.py) and [offline replay](scripts/check_navigation.py) | Pass |
| C21 | A late fence discards provisional defaults while preserving user edits. | [State during streaming](tests/test_patch.py) | Pass |
| C24 | Ordered deltas complete once. An interrupted stream reports failure and retains a nonfinal view. | [test_progressive_dashboard_finalizes_then_runs_queries](tests/test_streamlit.py) and [test_interrupted_first_stream_keeps_the_last_drawable_source_and_state](tests/test_patch.py) | Pass |
| C26 | Scalar children keep their order. Null entries stay in the data while tags, images and slider endpoints render. | [test_stack_renders_primitive_children_in_order_and_keeps_widget_keys](tests/test_streamlit.py) and [test_nullable_lists_preserve_data_and_render_siblings](tests/test_streamlit.py) | Pass |
| L1 | Object-valued conditionals end before the next statement. Multiline bindings can start at column one. Multiline strings decode JSON escapes across chunks. | [Parser and edit tests](tests/test_patch.py) | Pass |
| L2 | Patches preserve written state and independent tools and can append statements after an implicitly closed tail. | [Patch tests](tests/test_patch.py) | Pass |
| L3 | Argument edits and failed refreshes keep cached data visible and block dependent requests until fresh inputs are available. | [Query retry tests](tests/test_tools.py) | Pass |
| L4 | Library repairs and new streams clear prior issues and repeated responses report their final errors. | [Public callback tests](tests/test_diagnostics.py) | Pass |
| L5 | Shared scalar expressions evaluate once per frame. Long aliases resolve iteratively and repeated components remain independent. | [Evaluation and cycles](tests/test_conformance.py) | Pass |
| L6 | Function errors in query and mutation arguments block provider calls and clear after recovery. | [Tool arguments](tests/test_tools.py) | Pass |
| H1 | Native buttons distinguish four sizes and destructive styling while retaining keyboard activation and action dispatch. | [Button and nullable widget tests](tests/test_streamlit.py) and [Chromium measurements and interactions](scripts/check_navigation.py) | Pass |
| H2 | Extension registration checks names and schemas. Failed custom renders retain prior output and report changes through host callbacks. Incompatible replay APIs fall back to native placeholders. Library setup errors identify the resource and cause. | [Library tests](tests/test_library.py), [diagnostics](tests/test_diagnostics.py) and [custom renderer tests](tests/test_streamlit.py) | Pass |
| H3 | Push and pull request jobs pin the toolchain, verify dependency hashes, run the offline suite and import the wheel in a fresh environment. Error messages on stdout or stderr fail the job even when the command exits successfully. Nonzero exit codes are preserved and warnings alone pass. | [CI workflow](.github/workflows/ci.yml) and [test_ci_test_step](tests/test_ci.py) | Pass |
| H4 | The installed wheel supplies the renderer and schema. The streaming example delivers a click once on rerun. The offline replay updates totals and saves one handoff. | [Wheel installation](.github/check-wheel.sh), [example tests](tests/test_example.py) and [keyboard replay](scripts/check_navigation.py) | Pass |
| H5 | Chat preserves ordered previews and replacement text across chunked UTF-8 event streams. Protocol metadata stays out of history. Interrupted answers remain nonfinal and can be retried. | [Loopback chat delivery tests](tests/test_host_delivery.py) | Pass |
