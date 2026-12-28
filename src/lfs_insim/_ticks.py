"""The every() functions of an InSim, and their loops while it is connected (internal)."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Any

from lfs_insim._handlers import Handlers


class Ticks:
    """What insim.every() registers. Each connection has loops of its own."""

    def __init__(self, handlers: Handlers) -> None:
        self._handlers = handlers
        self.every: list[tuple[float, Callable[[], Any]]] = []
        self._loops: list[asyncio.Task[None]] = []

    def add(
        self, seconds: float, handler: Callable[[], Any], running: Callable[[], bool] | None
    ) -> None:
        """Keep the function; with `running` (LFS has accepted this connection) it starts now."""
        self.every.append((seconds, handler))
        if running is not None:
            self._start(seconds, handler, running)

    def start(self, running: Callable[[], bool]) -> None:
        """Start a loop for each function, for as long as `running()`."""
        for seconds, handler in self.every:
            self._start(seconds, handler, running)

    def _start(
        self, seconds: float, handler: Callable[[], Any], running: Callable[[], bool]
    ) -> None:
        self._loops.append(asyncio.create_task(self._handlers.repeat(seconds, handler, running)))

    async def stop(self, keep: asyncio.Task[Any] | None = None) -> None:
        """Cancel the loops and wait for them; not `keep`, the one that calls close(): it ends by
        itself, because the connection it was started for is gone."""
        loops, self._loops = self._loops, []
        loops = [loop for loop in loops if loop not in (keep, asyncio.current_task())]
        for loop in loops:
            loop.cancel()
        await asyncio.gather(*loops, return_exceptions=True)
