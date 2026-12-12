# OpenUI Lang conformance

These results cover the local renderer on Python 3.12 and Streamlit 1.68.0.
Run the linked tests with `python -m pytest`. Additional local checks exercised
the action variants, chunk boundaries and interrupted streams described below.

| ID | Behavior | Test | Status |
|---|---|---|---|
| C1 | OpenUI 1.0 programs and mounted interactions match the fixtures. | [test_level_one](tests/test_conformance.py) and [test_level_two_streamlit_widgets](tests/test_streamlit.py) | Pass |
| C2 | Signup rejects empty and malformed input, then submits only the corrected form. | [test_stream_signup_enables_both_buttons_and_validates_on_click](tests/test_streamlit.py) | Pass |
| C6 | Rejected actions emit no events. Omitting an action uses the button label. | [test_invalid_explicit_action_does_not_trigger_the_default_button_action](tests/test_streamlit.py) | Pass |
| C15 | Completed streams match batch parsing for whole inputs, single characters and every two-part split. | [test_level_one](tests/test_conformance.py) and [test_streaming_runtime_defers_state_names_at_every_chunk_boundary](tests/test_conformance.py) | Pass |
| C17 | Text and form fields appear during streaming. Submit and Cancel become available on completion. | [test_stream_signup_enables_both_buttons_and_validates_on_click](tests/test_streamlit.py) and [test_sync_stream_publishes_buffered_text_while_its_producer_is_paused](tests/test_streamlit.py) | Pass |
| C24 | Ordered deltas complete once. An interrupted stream reports failure and retains a nonfinal view. | [test_progressive_dashboard_finalizes_then_runs_queries](tests/test_streamlit.py) and [test_interrupted_first_stream_keeps_the_last_drawable_source_and_state](tests/test_patch.py) | Pass |
| C26 | Scalar children keep their order. Null entries stay in the data while tags, images and slider endpoints render. | [test_stack_renders_primitive_children_in_order_and_keeps_widget_keys](tests/test_streamlit.py) and [test_nullable_lists_preserve_data_and_render_siblings](tests/test_streamlit.py) | Pass |
| H1 | Native buttons distinguish four sizes and destructive styling while retaining keyboard activation and action dispatch. | [Button and nullable widget tests](tests/test_streamlit.py) and [Chromium measurements and interactions](scripts/check_navigation.py) | Unverified |
| H2 | Extension registration checks names and schemas. Failed custom renders retain prior output and report changes through host callbacks. Library setup errors identify the resource and cause. | [Library tests](tests/test_library.py), [diagnostics](tests/test_diagnostics.py) and [custom renderer tests](tests/test_streamlit.py) | Unverified |
| H3 | Push and pull request jobs pin the toolchain, verify dependency hashes, run the offline suite and import the wheel in a fresh environment. Error messages on stdout or stderr fail the job even when the command exits successfully. Nonzero exit codes are preserved and warnings alone pass. | [CI workflow](.github/workflows/ci.yml) and [test_ci_test_step](tests/test_ci.py) | Pass |
| H4 | A fresh wheel supplies the renderer and schema in a blank environment. The README example renders native text and input. The offline replay shows progress, refreshes regional totals and displays the saved handoff. | [Wheel installation](.github/check-wheel.sh) and [example tests](tests/test_example.py) | Unverified |
| H5 | Chat preserves ordered previews and replacement text across chunked UTF-8 event streams. Protocol metadata stays out of history. Interrupted answers remain nonfinal and can be retried. | [Loopback chat delivery tests](tests/test_host_delivery.py) | Unverified |
