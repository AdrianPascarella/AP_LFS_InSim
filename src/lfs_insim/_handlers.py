"""Handlers registered by packet type: shared by InSim, OutSim and OutGauge."""

from __future__ import annotations

import asyncio
import contextlib
import contextvars
import functools
import inspect
import logging
from collections.abc import Callable, Iterable, Iterator
from typing import Any, Literal

log = logging.getLogger("lfs_insim")

Errors = Literal["log", "raise"]
"""What a failing handler does: "log" (logged, the rest goes on) or "raise" (everything stops)."""


CLOSING_PATIENCE = 30.0
"""Seconds that close() waits for on_disconnect and on_close functions still running: one of them
may be waiting for the very task that called close(), and neither would ever end."""


class Closing(RuntimeError):
    """connect() where the InSim is closing. It ends an on_disconnect that connects again, and is
    not a failure of it."""


def check_errors(errors: object) -> None:
    if errors not in ("log", "raise"):
        raise ValueError(f"errors must be 'log' or 'raise', not {errors!r}")


class Handlers:
    """The handlers of each packet type, and the tasks of the `async def` ones still running."""

    def __init__(
        self, errors: Errors = "log", fail: Callable[[Exception], None] | None = None
    ) -> None:
        check_errors(errors)
        self.errors = errors
        self._fail = fail  # with errors="raise": called once, with the first error
        self.error: Exception | None = None
        """With errors="raise", the first error of a handler; after it, no handler runs."""
        # (handler, subtypes): subtypes is None, or the SubT values that the handler wants
        self._by_type: dict[type[Any], list[tuple[Callable[..., Any], frozenset[int] | None]]] = {}
        self._tasks: set[asyncio.Task[None]] = set()
        self.cut: set[asyncio.Task[Any]] = set()
        """Tasks cancelled by the closing, which waits for them: they must not wait for it."""

    def add(
        self,
        packet_type: type[Any],
        handler: Callable[..., Any],
        subtypes: frozenset[int] | None = None,
    ) -> None:
        self._by_type.setdefault(packet_type, []).append((handler, subtypes))

    def dispatch(self, packet: Any) -> None:
        """Call every handler of the packet's type, in the order they were registered.

        A handler registered for some subtypes (SubT) is skipped for the others.
        """
        for handler, subtypes in self._by_type.get(type(packet), []):
            if subtypes is not None and packet.SubT not in subtypes:
                continue
            self.call(handler, (packet,), type(packet).__name__)

    def call(self, handler: Callable[..., Any], args: tuple[Any, ...], event: str) -> None:
        """Run a handler: a `def` now, an `async def` as a task. Errors: see _failed."""
        if self.error is not None:
            return
        try:
            result = handler(*args)
        except Exception as error:
            self._failed(handler, event, error)
            return
        if inspect.isawaitable(result):
            task = asyncio.ensure_future(result)
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)
            task.add_done_callback(functools.partial(self._report, handler, event))

    async def call_and_wait(
        self, handler: Callable[..., Any], args: tuple[Any, ...], event: str
    ) -> None:
        """Run a handler and, if it is `async def`, wait for it. Errors: see _failed."""
        if self.error is not None:
            return
        try:
            result = handler(*args)
            if inspect.isawaitable(result):
                await result
        except Closing as closing:
            log.info("handler %s ended on %s: %s", _name(handler), event, closing)
        except Exception as error:
            self._failed(handler, event, error)

    def _failed(self, handler: Callable[..., Any], event: str, error: Exception) -> None:
        """Log the error; with errors="raise", keep the first one and tell the owner to close."""
        log.error("handler %s failed on %s", _name(handler), event, exc_info=error)
        if self.errors == "raise" and self.error is None:
            self.error = error
            if self._fail is not None:
                self._fail(error)

    def _report(self, handler: Callable[..., Any], event: str, task: asyncio.Future[Any]) -> None:
        if not task.cancelled() and isinstance(error := task.exception(), Exception):
            self._failed(handler, event, error)

    async def repeat(
        self, seconds: float, handler: Callable[[], Any], running: Callable[[], bool]
    ) -> None:
        """Call a handler every `seconds` while `running()`; an `async def` one is awaited.

        After an error the next call still comes (unless errors="raise"). A call that takes too
        long does not cause a burst of calls to catch up: the missed ones are skipped.
        """
        loop = asyncio.get_running_loop()
        due = loop.time() + seconds
        while True:
            await asyncio.sleep(due - loop.time())
            if not running():
                return
            await self.call_and_wait(handler, (), f"every({seconds})")
            if self.error is not None:
                return
            due += seconds
            if due < loop.time():
                due = loop.time() + seconds

    async def cancel(self, keep: asyncio.Task[Any] | None = None) -> None:
        """Cancel the `async def` handlers still running (not `keep`) and wait for them."""
        await self.cut_short(self._tasks, keep)

    async def cut_short(
        self, tasks: Iterable[asyncio.Task[Any]], keep: asyncio.Task[Any] | None
    ) -> None:
        """Cancel these tasks (not `keep`, nor the current one) and wait for them."""
        cut = {task for task in tasks if task not in (keep, asyncio.current_task())}
        self.cut |= cut
        try:
            for task in cut:
                task.cancel()
            await asyncio.gather(*cut, return_exceptions=True)
        finally:
            self.cut -= cut


def _name(handler: Callable[..., Any]) -> str:
    return getattr(handler, "__qualname__", repr(handler))


class _Awaited:
    """Code of the program that a closing waits for (an on_disconnect, an on_close)."""

    def __init__(self, owner: object) -> None:
        self.owner = owner
        self.running = True


_awaited: contextvars.ContextVar[tuple[_Awaited, ...]] = contextvars.ContextVar(
    "lfs_insim_awaited", default=()
)
"""The awaited code that the current task runs in, or was started from."""


class StopsOnError:
    """How InSim, OutSim and OutGauge close: once, in a task of its own.

    However many times close() is called (from a handler, from `async with`, from an error), one
    task does the closing and every caller waits for it: a second close() cannot cancel the first
    half way. With errors="raise", a handler's error starts it too, and `wait_closed()` and leaving
    `async with` raise that error (and so does run()).
    """

    _handlers: Handlers
    _closing: asyncio.Task[None] | None = None  # the closing, once started
    _awaiting_now = 0  # how many on_disconnect or on_close rounds are running
    _failure: Exception | None = None  # what ended the connection for good, not a handler's error

    async def _close(self, caller: asyncio.Task[Any] | None) -> None:
        """Close for good; `caller` (the task that asked) is not cancelled."""
        raise NotImplementedError

    async def close(self) -> None:
        if self._closing is None:
            self._closing = asyncio.ensure_future(self._close(asyncio.current_task()))
        if self._is_awaited():
            return
        while not (await asyncio.wait([self._closing], timeout=CLOSING_PATIENCE))[0]:
            if self._awaiting_now:
                log.warning(
                    "close() returns before the closing ends: an on_disconnect or on_close function"
                    " has not finished in %s s (does it wait for the task that called close()?)",
                    CLOSING_PATIENCE,
                )
                return
        await self._closing  # its error, if it failed

    @contextlib.contextmanager
    def _awaiting(self) -> Iterator[None]:
        """Around the code of the program that the closing waits for."""
        awaited = _Awaited(self)
        token = _awaited.set((*_awaited.get(), awaited))
        self._awaiting_now += 1
        try:
            yield
        finally:
            awaited.running = False
            self._awaiting_now -= 1
            _awaited.reset(token)

    def _is_awaited(self) -> bool:
        """Whether the caller is code that the closing waits for: it must not wait for the
        closing. Another task may, even while that code runs."""
        if asyncio.current_task() in self._handlers.cut:
            return True
        return any(each.owner is self and each.running for each in _awaited.get())

    async def _wait_closing(self) -> None:
        """Wait for the closing, if it has started."""
        if self._closing is not None and not self._is_awaited():
            await asyncio.shield(self._closing)

    def _fail(self, error: Exception) -> None:
        if self._closing is None:
            self._closing = asyncio.ensure_future(self._close(None))

    async def _raise_error(self) -> None:
        await self._wait_closing()
        error = self._handlers.error or self._failure
        if error is not None:
            raise error

    async def _exit(self, exc: BaseException | None) -> None:
        """The end of `async with`: close, and raise the handler's error if nothing else is."""
        await self.close()
        await self._wait_closing()  # however long it takes: the program may end after this
        if exc is None:
            await self._raise_error()
