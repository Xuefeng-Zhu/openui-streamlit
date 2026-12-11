"""Stream OpenUI answers into a native Streamlit conversation."""

from __future__ import annotations

import asyncio
import json
import os
from dataclasses import dataclass
from typing import Any

import streamlit as st

from ._render import ActionHandler, ErrorHandler, StreamError, render, stream
from ._theme import ThemeOverride
from .lang import LibrarySpec, OpenUIError, Runtime
from .lang.syntax import message_content
from .library import Library, prompt
from .llm import LLM, Message
from .tools import Tools


def _setting(name: str) -> str | None:
    if value := os.getenv(name):
        return value
    try:
        return st.secrets.get(name)
    except FileNotFoundError:
        return None


def _default_llm() -> LLM:
    return LLM(
        base_url=_setting("OPENUI_BASE_URL"),
        api_key=_setting("OPENUI_API_KEY"),
        model=_setting("OPENUI_MODEL"),
    )


@dataclass
class _Turn:
    label: str
    content: str
    runtime: Runtime | None = None
    pending: bool = True
    failure: str | None = None
    edit_failure: str | None = None
    edit_instruction: str = ""

    def retry(self) -> None:
        self.pending = True


def _edit_answer(
    turn: _Turn,
    *,
    key: str,
    llm: LLM,
    history: list[Message],
    system_prompt: str,
    on_error: ErrorHandler | None,
) -> None:
    with st.expander("Edit this answer", expanded=turn.edit_failure is not None):
        with st.form(f"{key}:edit-form", clear_on_submit=True):
            instruction = st.text_input("Describe the change", key=f"{key}:edit")
            submitted = st.form_submit_button("Apply edit")
        status, retry_slot = st.empty(), st.empty()
        retry = turn.edit_failure is not None and retry_slot.button(
            "Retry edit", key=f"{key}:retry-edit"
        )
        if submitted and instruction.strip():
            turn.edit_instruction = instruction.strip()
        elif not retry:
            if turn.edit_failure is not None:
                status.error(f"Edit failed. {turn.edit_failure}", icon="⚠️")
            return
        retry_slot.empty()

        async def collect() -> str:
            request: Message = {"role": "user", "content": turn.edit_instruction}
            deltas = llm.stream([*history, request], system_prompt=system_prompt)
            return "".join([delta async for delta in deltas])

        turn.edit_failure = "The edit was interrupted."
        try:
            with st.spinner("Generating edit…"):
                patch = asyncio.run(collect())
        except (Exception, asyncio.CancelledError) as error:
            turn.edit_failure = str(error) or type(error).__name__
            if on_error is not None:
                on_error(OpenUIError("stream", "edit-interrupted", turn.edit_failure))
        else:
            assert turn.runtime is not None
            turn.runtime.apply_patch(patch)
            turn.edit_failure = None
            turn.edit_instruction = ""
        st.rerun()


def chat(
    *,
    key: str = "chat",
    llm: LLM | None = None,
    library: Library | LibrarySpec | None = None,
    tools: Tools | None = None,
    system_prompt: str | None = None,
    on_action: ActionHandler | None = None,
    on_error: ErrorHandler | None = None,
    debug: bool = False,
    theme: ThemeOverride | None = None,
) -> None:
    """Mount a native chat in the current container, keeping answer widgets live."""
    namespace = f"openui:chat:{key}"
    turns: list[_Turn] = st.session_state.setdefault(namespace, [])
    llm = _default_llm() if llm is None else llm
    prompt_options = {"library": library, "tools": tools if tools is not None else ()}
    instructions = prompt(**prompt_options) if system_prompt is None else system_prompt
    edit_instructions = prompt(**prompt_options, edit_mode=True, preamble=system_prompt)
    history: list[Message] = []

    def handle_action(event: dict[str, Any]) -> Any:
        if event["type"] != "continue_conversation":
            return on_action(event) if on_action is not None else None
        label = event["humanFriendlyMessage"] or "Continue"
        context = {"formState": event["formState"], **event["params"]}
        if "formName" in event:
            context["formName"] = event["formName"]
        content = f"{label}\n\nOpenUI action context:\n{json.dumps(context, ensure_ascii=False, default=str)}"
        turns.append(_Turn(label, content))
        return None

    for index, turn in enumerate(turns):
        with st.chat_message("user"):
            st.markdown(turn.label)
        with st.chat_message("assistant"):
            answer_key = f"{namespace}:answer:{index}"
            options = dict(
                key=answer_key,
                library=library,
                tools=tools,
                on_action=handle_action,
                on_error=on_error,
                debug=debug,
                theme=theme,
            )
            user: Message = {"role": "user", "content": turn.content}
            if turn.pending:
                turn.pending = False
                turn.failure = "The answer was interrupted."
                try:
                    with st.spinner("Generating answer…"):
                        turn.runtime = stream(
                            llm.stream([*history, user], system_prompt=instructions), **options
                        )
                except StreamError as error:
                    turn.failure, turn.runtime = str(error), error.runtime
                else:
                    turn.failure = None
            elif turn.runtime is not None:
                render(turn.runtime, **options)
            if turn.failure is not None:
                st.error(f"Answer failed. {turn.failure}", icon="⚠️")
                st.button("Retry answer", key=f"{answer_key}:retry", on_click=turn.retry)

            if turn.runtime is not None and turn.runtime.program.final:
                source = message_content(turn.runtime.source).strip()
                history.extend((user, {"role": "assistant", "content": source}))
                _edit_answer(
                    turn,
                    key=answer_key,
                    llm=llm,
                    history=history,
                    system_prompt=edit_instructions,
                    on_error=on_error,
                )

    if question := (st.chat_input("Ask OpenUI", key=f"{namespace}:input") or "").strip():
        turns.append(_Turn(question, question))
        st.rerun()
