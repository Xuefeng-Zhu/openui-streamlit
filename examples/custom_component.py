"""Run with `streamlit run examples/custom_component.py`."""

import streamlit as st

from openui_streamlit import Library, prompt, render

NUMBER = {"type": "number"}
SCORE = {"type": "object", "properties": {"score": NUMBER}, "required": ["score"]}
SOURCE = """
$score = 3
root = Stack([Feedback("How useful was this?", [summary], @RecordScore($score))])
summary = TextContent("Doubled score: " + @DoubleScore($score))
"""


def feedback(ctx, props, children):
    key = ctx.widget_key("score")
    st.session_state[key] = ctx.get_state("$score")
    ctx.container.slider(
        props["label"],
        min_value=1,
        max_value=5,
        key=key,
        disabled=ctx.disabled,
        on_change=lambda: ctx.set_state("$score", st.session_state[key]),
    )
    ctx.children(children)
    ctx.container.button(
        "Record score",
        key=ctx.widget_key("record"),
        disabled=ctx.disabled,
        on_click=ctx.dispatch,
        args=(props["action"],),
    )


def make_library():
    library = Library()
    library.register(
        "Feedback",
        {
            "label": {"type": "string"},
            "children": {"type": "array", "items": {"$ref": "#/$defs/TextContent"}},
            "action": {"$ref": "#/$defs/ActionExpression"},
        },
        render=feedback,
        description="A labeled feedback slider with a record action.",
    )

    @library.function("DoubleScore", params=SCORE, returns=NUMBER)
    def double_score(args):
        return args["score"] * 2

    library.action("RecordScore", params=SCORE)
    return library


def on_action(event):
    if event["type"] == "RecordScore":
        st.session_state.recorded_score = event["params"]["score"]


def main():
    st.title("Feedback")
    library = make_library()
    render(SOURCE, key="feedback", library=library, on_action=on_action)
    if "recorded_score" in st.session_state:
        st.success(f"Recorded score: {st.session_state.recorded_score}")
    with st.expander("System prompt"):
        with st.container(height=320, border=False):
            st.code(prompt(library=library), language=None)


if __name__ == "__main__":
    main()
