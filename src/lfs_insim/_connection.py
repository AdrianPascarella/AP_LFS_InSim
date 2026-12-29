"""The InSim connection: TCP to LFS, the IS_ISI greeting and handlers for each packet type."""

from __future__ import annotations

import asyncio
import contextlib
import inspect
import logging
from collections.abc import Awaitable, Callable
from types import TracebackType
from typing import Any, Self

from lfs_insim import _requests, _say
from lfs_insim._asking import Instruct, Request, RequestAll
from lfs_insim._handlers import Closing, Errors, Handlers, StopsOnError
from lfs_insim._own_lines import OwnLines
from lfs_insim._plugins import Plugins, T
from lfs_insim._shortcuts import On, Send
from lfs_insim._stream import PacketStream
from lfs_insim._ticks import Ticks
from lfs_insim.packets import (
    IS_ISI,
    IS_MSL,
    IS_TINY,
    IS_VER,
    ISF,
    TINY,
    PacketError,
)
from lfs_insim.packets._directions import InstructionPacket
from lfs_insim.packets._structure import InSimPacket

log = logging.getLogger("lfs_insim")

INSIM_VERSION = 10
"""The InSim version this library speaks (INSIM_VERSION in InSim.txt)."""

SILENCE_TIMEOUT = 70.0
"""Seconds without data after which the connection is taken for dead. LFS sends a keepalive
packet every 30 s, and itself closes a connection that is silent for 70 s (InSim.txt)."""

RETRY_DELAYS = (1.0, 2.0, 4.0, 8.0, 10.0)
"""Seconds between attempts to reach LFS; the last one repeats for as long as LFS is away."""

REFUSED = (
    "LFS closed the connection before answering IS_ISI "
    "(a wrong admin password, or 8 InSim programs already connected?)"
)

ConnectHandler = Callable[[], None] | Callable[[], Awaitable[None]]
PacketWatcher = Callable[[InSimPacket], None]


class InSim(StopsOnError):
    """A connection to LFS over InSim (TCP).

    Register handlers with `@insim.on.IS_XXX`, then call `insim.run()`. From code that already
    runs an asyncio event loop, use `async with insim:` instead. Both keep the connection up: if
    LFS is not running yet, or closes, they try again until `close()` (or Ctrl+C).
    """

    def __init__(
        self,
        name: str = "lfs_insim",
        admin_password: str = "",
        *,
        host: str = "127.0.0.1",
        port: int = 29999,
        flags: int = 0,
        interval_ms: int = 0,
        prefix: str = "",
        udp_port: int = 0,
        errors: Errors = "log",
    ) -> None:
        """Prepare the connection; nothing is sent until it is opened.

        name: a short name for your program, shown in LFS (up to 15 characters).
        admin_password: the admin password, if one is set in LFS.
        host, port: where LFS listens (`/insim 29999` in LFS opens the port).
        flags: ISF options, e.g. `ISF.MCI | ISF.LOCAL`.
        interval_ms: time between IS_MCI or IS_NLP packets (0 = none).
        prefix: the special host message prefix character, e.g. "!": as host, LFS hides what
            users type starting with it from the others. The chat commands use it by default.
        udp_port: where LFS sends OutSim and OutGauge after `SMALL_SSP` / `SMALL_SSG` (listen
            with OutSim / OutGauge on it). LFS then sends IS_MCI and IS_NLP there too, which
            InSim does not read, so ISF.MCI and ISF.NLP raise ValueError with it.
        errors: what happens when a handler fails. "log" (the default): the error is logged and
            everything goes on. "raise", for development: the first error closes the connection
            and is raised again by `run()`, `wait_closed()` and `async with`.
        """
        if len(prefix) > 1:
            raise ValueError(f"prefix must be one character, not {prefix!r}")
        self.host = host
        self.port = port
        self._isi = IS_ISI(
            ReqI=1,  # non-zero: LFS answers with IS_VER
            Flags=flags,
            InSimVer=INSIM_VERSION,
            Prefix=ord(prefix) if prefix else 0,
            Interval=interval_ms,
            Admin=admin_password,
            IName=name,
            UDPPort=udp_port,
        )
        self._check_udp(flags)
        self._isi.pack()  # fail now, not when connecting, if a name is too long
        self._handlers = Handlers(errors, self._fail)
        self._plugins = Plugins(self)
        self._own_lines = OwnLines()  # IS_MSL sent: LFS gives them back (for Commands)
        self._requests = _requests.Requests()
        self._connect_handlers: list[ConnectHandler] = []
        self._disconnect_handlers: list[ConnectHandler] = []
        self._close_handlers: list[ConnectHandler] = []
        self._connections = 0  # connections opened by `async with` / run(), for `reconnected`
        self._announced = False  # on_connect ran for this connection, so on_disconnect will
        self._endings: set[asyncio.Task[None]] = set()  # connections ending: see _end
        self._ticks = Ticks(self._handlers)
        self._writer: asyncio.StreamWriter | None = None
        self._reader_task: asyncio.Task[None] | None = None
        self._supervisor: asyncio.Task[None] | None = None
        self._accepted = False  # LFS answered IS_ISI with IS_VER on this connection
        self._silence_timeout = SILENCE_TIMEOUT
        self._retry_delays: tuple[float, ...] = RETRY_DELAYS
        self._watch_before: list[PacketWatcher] = []
        self._watch_after: list[PacketWatcher] = []
        self.on = On(self._handlers.add)
        """Handlers: `@insim.on.IS_NPL` (the editor lists what LFS sends), or `@insim.on(IS_NPL)`.

        The function gets the packet; it may be `def` (it runs at once, so it should be quick) or
        `async def` (it runs as a task and may await). An exception in it is logged and does not
        stop the others. Packets that LFS never sends raise TypeError.
        """
        self.send = Send(self._write)
        """Send: `insim.send.IS_MST(Msg="hi")` (the editor lists what a program sends), or
        `insim.send(IS_MST(Msg="hi"), ...)` for packets already built, several at once.

        Raises ConnectionError if there is no connection, and TypeError for packets that only
        LFS sends.
        """
        self.request = Request(self._requests, self.send)
        """Ask and wait: `state = await insim.request.IS_STA()` (the editor lists what LFS sends on
        request), or `await insim.request(IS_STA)`. TimeoutError after `timeout` seconds."""
        self.request_all = RequestAll(self._requests, self.send)
        """Ask for packets that come in several: `players = await insim.request_all.IS_NPL()`."""
        self.instruct = Instruct(self._requests, self.send)
        """Send an instruction and wait for LFS's reply: `await insim.instruct.IS_RIP(RName="r")`.
        Only IS_RIP and IS_SSH, the ones that LFS answers."""

    def use(self, plugin: Callable[..., T], /, **options: Any) -> T:
        """A plugin (a class or a function), called the first time with this InSim and the options:
        `roster = insim.use(Roster)`. Later calls give the same; other options raise ValueError.
        """
        return self._plugins.use(plugin, options)

    def reserve_click_ids(self, count: int) -> range:
        """ClickIDs for the buttons of one plugin, none of them given to another: `ids =
        insim.reserve_click_ids(10)`, then `IS_BTN(ClickID=ids[0], ...)`. There are 240 (0 to 239).
        """
        return self._plugins.reserve_click_ids(count)

    def need(self, *, flags: int = 0, interval_ms: int = 0) -> None:
        """What a plugin needs in IS_ISI, added to what InSim() and other plugins asked for:
        `insim.need(flags=ISF.MCI, interval_ms=100)`. Flags are added up; of the intervals, the
        shortest is kept (0 asks for none). LFS reads them on connecting: asked for later, they
        count from the next connection (a warning says so).
        """
        if interval_ms < 0:
            raise ValueError(f"interval_ms must be 0 or more, not {interval_ms}")
        self._check_udp(flags)
        self._isi.Flags |= flags
        if interval_ms and (not self._isi.Interval or interval_ms < self._isi.Interval):
            self._isi.Interval = interval_ms
        if self._supervisor is not None:
            log.warning("IS_ISI options asked for while connected count from the next connection")

    def _check_udp(self, flags: int) -> None:
        if self._isi.UDPPort and flags & (ISF.MCI | ISF.NLP):
            raise ValueError("with udp_port, LFS sends IS_MCI / IS_NLP by UDP: use another InSim")

    def on_connect(self, handler: ConnectHandler) -> ConnectHandler:
        """Decorator: call the function (no arguments) after every connection and reconnection.

        IS_ISI has been sent, so it may send requests: the place to ask LFS for the initial state.
        Registered while connected, it is also called at once for this connection, so a plugin
        made late (`insim.use(Roster)`) still asks LFS.
        """
        self._connect_handlers.append(handler)
        if self._announced:  # the others already ran for this connection; on_disconnect will
            self._handlers.call(handler, (), "on_connect")
        return handler

    def on_disconnect(self, handler: ConnectHandler) -> ConnectHandler:
        """Decorator: call the function (no arguments) when a connection ends.

        Once for each on_connect: when LFS closes or is lost, and when you close. The connection
        is already gone, so it cannot send; a reconnection follows unless you closed. An
        `async def` one is awaited, also when closing.
        """
        self._disconnect_handlers.append(handler)
        return handler

    def on_close(self, handler: ConnectHandler) -> ConnectHandler:
        """Decorator: call the function (no arguments) once, when the InSim is closed (close(),
        the end of `async with` or of run(), Ctrl+C): the place for a plugin to save what it keeps.

        After the last on_disconnect, with the other handlers stopped; an `async def` one is
        awaited. It runs even if LFS never answered.
        """
        self._close_handlers.append(handler)
        return handler

    def watch(
        self, *, before: PacketWatcher | None = None, after: PacketWatcher | None = None
    ) -> None:
        """See every packet from LFS before and after the handlers: to keep state they read.

        `before(packet)` runs before the answers to request() and the handlers, so they see the
        state with the packet in it; `after(packet)` runs after the handlers (and after the first
        step of the `async def` ones), so they still see the state from before, as Roster does
        when someone leaves. Both must be plain `def`: they run to the end, in the order given.
        """
        if before is None and after is None:
            raise TypeError("watch() needs before=, after= or both")
        for name, watcher in (("before", before), ("after", after)):
            if inspect.iscoroutinefunction(watcher):
                raise TypeError(f"watch({name}=...) must be a plain def, not async def")
        if before is not None:
            self._watch_before.append(before)
        if after is not None:
            self._watch_after.append(after)

    @property
    def reconnected(self) -> bool:
        """True from the second connection on: in on_connect, whether this is a reconnection."""
        return self._connections > 1

    def every(self, seconds: float) -> Callable[[ConnectHandler], ConnectHandler]:
        """Decorator: call the function (no arguments) every `seconds` while connected to LFS.

        It starts when LFS accepts the connection (at once, if it already has), stops when it ends
        and starts again after a reconnection, so it may always send. The function may be `def` or
        `async def` (awaited before the next call, so calls never overlap). A call that takes too
        long skips the missed ones instead of catching up. An exception in it is logged and the
        next call comes.
        """
        if seconds <= 0:
            raise ValueError(f"every() needs a positive number of seconds, not {seconds}")

        def register(handler: ConnectHandler) -> ConnectHandler:
            accepted = self._writer is not None and self._accepted
            self._ticks.add(seconds, handler, self._still_connected() if accepted else None)
            return handler

        return register

    @property
    def connected(self) -> bool:
        return self._writer is not None

    def _write(self, packets: tuple[InstructionPacket, ...]) -> None:
        if self._writer is None:
            raise ConnectionError("not connected to LFS")
        self._writer.write(b"".join(packet.pack() for packet in packets))
        for packet in packets:
            if isinstance(packet, IS_MSL):
                self._own_lines.wrote(packet.Msg)

    def say(self, text: str, *, to: int | None = None) -> None:
        """Write in the chat, as if typed in LFS: `insim.say("Hello")`. Everyone sees it.

        With `to=UCID` only that connection sees it: `to=0` is this computer (IS_MSL, in single
        player too); another UCID needs the host's own InSim (IS_MTC; 255 = everyone): a server
        started from the game runs on LFS's hosting service, and the game is a guest (LFS 0.8C32).
        The limit counts bytes as LFS stores them: 95 for the chat (63 goes as IS_MST, longer
        as IS_MSX), 127 with `to`; longer text raises PacketError (a ValueError). For commands
        such as /restart, use command().
        """
        self.send(_say.message(text, to))

    def command(self, command: str) -> None:
        """Run an LFS command, as if typed in LFS: `insim.command("/restart")`.

        Up to 63 bytes (IS_MST); longer raises PacketError (a ValueError). LFS answers commands
        sent this way with IS_ACR when it is the host.
        """
        self.send(_say.command(command))

    async def connect(self) -> None:
        """Connect once and send IS_ISI; packets are then dispatched in the background.

        Raises OSError if LFS cannot be reached, and does not reconnect: for that, use
        `async with insim:` or `run()`. The on_connect functions run, and on_disconnect when it
        ends, as with those. RuntimeError if it is already connected, or closing; after close(), it
        opens again.
        """
        await self._open_again()
        await self._connect()

    async def _open_again(self) -> None:
        """Before opening: wait for a closing under way, and forget it and what it ended with."""
        if self._closing is not None and self._is_awaited():
            raise Closing("the InSim is closing: it cannot connect from here")
        await self._wait_closing()
        if self._supervisor is not None or self._writer is not None:
            raise RuntimeError("this InSim is already connected, or trying to: close() it first")
        self._closing = self._failure = self._handlers.error = None

    async def _connect(self) -> None:
        self._isi.pack()  # need() may have changed it: fail before opening anything
        reader, writer = await asyncio.open_connection(self.host, self.port)
        if self._closing is not None:
            writer.close()
            raise Closing("the InSim was closed while connecting")
        self._writer = writer
        self._accepted = False
        self.send(self._isi)
        self._reader_task = asyncio.create_task(self._read(reader))
        log.info("connected to LFS at %s:%d", self.host, self.port)
        self._connections += 1
        self._announced = True
        for handler in list(self._connect_handlers):  # one registered by these runs at once
            self._handlers.call(handler, (), "on_connect")

    async def close(self) -> None:
        """Stop reconnecting, send TINY_CLOSE, close the connection, cancel running handlers.

        It returns when all is done, the on_disconnect and on_close functions too; a second call
        waits for the first. Called from one of those, it returns at once and the closing goes on
        after it. The handler that calls it is not cancelled.
        """
        await super().close()

    async def _close(self, caller: asyncio.Task[Any] | None) -> None:
        await self._ticks.stop(caller)  # first: one of them may be the caller
        supervisor, self._supervisor = self._supervisor, None
        if supervisor is not None and supervisor is not caller:
            supervisor.cancel()
            await asyncio.gather(supervisor, return_exceptions=True)
        if self._writer is not None:
            self.send(IS_TINY(ReqI=0, SubT=TINY.CLOSE))
        task, self._reader_task = self._reader_task, None
        if task is not None:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        await self._disconnect()
        if self._endings:  # LFS had just gone: its on_disconnect functions are still running
            await asyncio.wait(self._endings)
        await self._handlers.cancel(caller)
        with self._awaiting():
            for handler in self._close_handlers:
                await self._handlers.call_and_wait(handler, (), "on_close")

    async def wait_closed(self) -> None:
        """Wait until close() is called (or, after a bare connect(), until the connection ends).

        With errors="raise", it raises the error of the handler that closed it; and always, an
        error that is not LFS being away (a host name that is not valid, say).
        """
        task = self._supervisor or self._reader_task
        if task is not None and not (self._closing is not None and self._is_awaited()):
            await asyncio.wait([task])
        await self._raise_error()

    def run(self) -> None:
        """Connect, reconnecting whenever needed, and dispatch packets until Ctrl+C or close()."""
        with contextlib.suppress(KeyboardInterrupt):
            asyncio.run(self._run())

    async def _run(self) -> None:
        async with self:
            await self.wait_closed()

    async def __aenter__(self) -> Self:
        """Start keeping the connection up in the background; returns without waiting for LFS."""
        await self._open_again()
        self._supervisor = asyncio.create_task(self._supervise())
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        await self._exit(exc)

    async def _supervise(self) -> None:
        """Keep the connection up; an error that trying again will not mend closes the InSim."""
        try:
            await self._keep_connected()
        except Closing:
            pass  # close() came as the connection completed: it is under way, and no failure
        except Exception as error:
            log.error("closing: cannot connect to LFS at %s:%d: %r", self.host, self.port, error)
            self._failure = error
            self._fail(error)

    async def _keep_connected(self) -> None:
        failures = 0  # attempts since LFS last accepted the connection
        while True:
            try:
                await self._connect()
            except OSError as error:
                if failures == 0:
                    log.warning(
                        "LFS is not answering at %s:%d (%s); trying again until it does",
                        self.host,
                        self.port,
                        error,
                    )
            else:
                if self._reader_task is not None:
                    await asyncio.wait([self._reader_task])
                if self._accepted:
                    failures = 0
                else:
                    log.warning(REFUSED)
            delay = self._retry_delays[min(failures, len(self._retry_delays) - 1)]
            failures += 1
            await asyncio.sleep(delay)

    async def _read(self, reader: asyncio.StreamReader) -> None:
        stream = PacketStream()
        try:
            while True:
                async with asyncio.timeout(self._silence_timeout):
                    data = await reader.read(4096)
                if not data:
                    if self._accepted:
                        log.warning("LFS closed the connection")
                    elif self._supervisor is None:  # otherwise _keep_connected says it
                        log.warning(REFUSED)
                    break
                for packet in stream.feed(data):
                    self._dispatch(packet)
                    # Let this packet's async handlers take their first step and its after
                    # watchers run before the next packet read in the same chunk.
                    await asyncio.sleep(0)
        except PacketError as error:
            log.error("closing the connection to LFS: %s", error)
        except TimeoutError:
            log.warning(
                "no data from LFS for %s s: the connection is taken for dead", self._silence_timeout
            )
        except OSError as error:
            log.warning("the connection to LFS was lost: %s", error)
        finally:
            await self._disconnect()

    def _still_connected(self) -> Callable[[], bool]:
        """A function that says whether the connection of now is still the one there is."""
        writer = self._writer
        return lambda: writer is not None and self._writer is writer

    async def _disconnect(self) -> None:
        """End the connection there is, if any, and wait for its end."""
        writer, self._writer = self._writer, None
        if writer is not None:
            ending = asyncio.create_task(self._end(writer))
            self._endings.add(ending)
            ending.add_done_callback(self._endings.discard)
            await asyncio.shield(ending)

    async def _end(self, writer: asyncio.StreamWriter) -> None:
        """What follows a connection. A task of its own, so that a close() that comes meanwhile
        waits for the on_disconnect functions instead of cutting them short."""
        announced, self._announced = self._announced, False
        self._requests.fail(ConnectionError("the connection to LFS was lost"))
        await self._ticks.stop()
        writer.close()
        with contextlib.suppress(OSError):
            await writer.wait_closed()
        if announced:
            with self._awaiting():
                for handler in self._disconnect_handlers:
                    await self._handlers.call_and_wait(handler, (), "on_disconnect")

    def _dispatch(self, packet: InSimPacket) -> None:
        if isinstance(packet, IS_TINY) and packet.SubT == TINY.NONE and packet.ReqI == 0:
            self.send(IS_TINY(ReqI=0, SubT=TINY.NONE))  # keepalive: LFS expects the same back
        elif isinstance(packet, IS_VER) and not self._accepted:
            self._accepted = True
            self._ticks.start(self._still_connected())
        for before in self._watch_before:
            self._handlers.call(before, (packet,), f"{type(packet).__name__} (before handlers)")
        self._requests.deliver(packet)
        self._handlers.dispatch(packet)
        # After the handlers, and after the first step of the async ones: their tasks were
        # scheduled first, so until their first await they still see the state before the packet.
        loop = asyncio.get_running_loop()
        for after in self._watch_after:
            loop.call_soon(self._handlers.call, after, (packet,), type(packet).__name__)
