"""Deliver sync and async chunks on the Streamlit script thread."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterable, Callable, Iterable
from contextvars import copy_context
from queue import Empty, Queue
from threading import Thread
from typing import Any

from streamlit.runtime.scriptrunner import add_script_run_ctx


def consume(
    chunks: Iterable[str] | AsyncIterable[str],
    push: Callable[[str], None],
    timeout: Callable[[], float | None],
    publish_preview: Callable[[], None],
) -> None:
    """Flush pending previews while waiting for the producer's next chunk."""

    async def consume_async() -> None:
        iterator = aiter(chunks)
        end = object()
        while True:
            delay = timeout()
            if delay is None:
                chunk = await anext(iterator, end)
            else:
                incoming = asyncio.ensure_future(anext(iterator, end))
                try:
                    done, _ = await asyncio.wait((incoming,), timeout=delay)
                    if not done:
                        publish_preview()
                    chunk = await incoming
                finally:
                    if not incoming.done():
                        incoming.cancel()
                        await asyncio.gather(incoming, return_exceptions=True)
            if chunk is end:
                return
            push(chunk)

    def consume_sync() -> None:
        end = object()
        requests: Queue[bool] = Queue()
        incoming: Queue[tuple[Any, BaseException | None]] = Queue()

        def read_chunks() -> None:
            try:
                iterator = iter(chunks)
                while requests.get():
                    chunk = next(iterator, end)
                    incoming.put((chunk, None))
                    if chunk is end:
                        return
            except BaseException as exc:
                incoming.put((end, exc))

        # Only the producer runs off-thread. Keep the caller's Streamlit and
        # Python contexts available to generators that read session state.
        worker = Thread(target=copy_context().run, args=(read_chunks,), daemon=True)
        add_script_run_ctx(worker)
        worker.start()
        try:
            while True:
                requests.put(True)
                try:
                    chunk, error = incoming.get(timeout=timeout())
                except Empty:
                    publish_preview()
                    chunk, error = incoming.get()
                if error is not None:
                    raise error
                if chunk is end:
                    return
                push(chunk)
        finally:
            requests.put(False)

    if isinstance(chunks, AsyncIterable):
        asyncio.run(consume_async())
    else:
        consume_sync()
