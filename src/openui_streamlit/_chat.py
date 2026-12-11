"""Stream OpenUI answers into a native Streamlit conversation."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from typing import Any

import streamlit as st

from ._render import ActionHandler, ErrorHandler, StreamError, render, stream
from .lang import LibrarySpec, Runtime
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

    def retry(self) -> None:
        self.pending = True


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
) -> None:
    """Mount a native chat in the current container, keeping answer widgets live."""
    namespace = f"openui:chat:{key}"
    turns: list[_Turn] = st.session_state.setdefault(namespace, [])
    llm = _default_llm() if llm is None else llm
    instructions = (
        prompt(library=library, tools=tools or ()) if system_prompt is None else system_prompt
    )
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

    if question := (st.chat_input("Ask OpenUI", key=f"{namespace}:input") or "").strip():
        turns.append(_Turn(question, question))
        st.rerun()
