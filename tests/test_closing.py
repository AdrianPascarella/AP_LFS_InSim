"""Closing and opening again: nothing half done, nothing left open, no failure kept quiet
(P-0118, P-0119, P-0120, P-0003)."""

import asyncio
import logging
from collections.abc import Awaitable, Callable

import pytest

from lfs_insim import InSim
from lfs_insim.testing import FakeLFS


def run(test: Callable[[FakeLFS, InSim], Awaitable[None]]) -> None:
    async def main() -> None:
        async with asyncio.timeout(5), FakeLFS() as lfs:
            await test(lfs, InSim(port=lfs.port))

    asyncio.run(main())


async def _until(condition: Callable[[], object], timeout: float = 2.0) -> None:
    async with asyncio.timeout(timeout):
        while not condition():
            await asyncio.sleep(0.01)


# Closing while on_disconnect or on_close run (P-0118)


def test_closing_while_an_on_disconnect_runs_lets_it_finish() -> None:
    async def test(lfs: FakeLFS, insim: InSim) -> None:
        events: list[str] = []

        @insim.on_disconnect
        async def save() -> None:
            events.append("saving")
            await asyncio.sleep(0.1)
            events.append("saved")

        insim.on_disconnect(lambda: events.append("second"))
        insim.on_close(lambda: events.append("close"))
        async with insim:
            await lfs.wait_connected()
            await _until(lambda: insim.connected)
            await lfs.drop()
            await _until(lambda: events)
        assert events == ["saving", "saved", "second", "close"]

    run(test)


def test_a_bare_connection_closed_while_an_on_disconnect_runs_lets_it_finish() -> None:
    async def test(lfs: FakeLFS, insim: InSim) -> None:
        events: list[str] = []

        @insim.on_disconnect
        async def save() -> None:
            events.append("saving")
            await asyncio.sleep(0.1)
            events.append("saved")

        await insim.connect()
        await lfs.wait_connected()
        await lfs.drop()
        await _until(lambda: events)
        await insim.close()
        assert events == ["saving", "saved"]

    run(test)


def test_leaving_by_an_exception_waits_for_on_close() -> None:
    async def test(lfs: FakeLFS, insim: InSim) -> None:
        events: list[str] = []

        @insim.on_disconnect
        async def gone() -> None:
            events.append("disconnect")
            await asyncio.sleep(0.1)

        @insim.on_close
        async def save() -> None:
            await asyncio.sleep(0.1)
            events.append("saved")

        with pytest.raises(RuntimeError, match="the program failed"):
            async with insim:
                await lfs.wait_connected()
                await _until(lambda: insim.connected)
                await lfs.drop()
                await _until(lambda: events)
                raise RuntimeError("the program failed")
        assert events == ["disconnect", "saved"]

    run(test)


def test_closing_from_on_close_does_not_hang() -> None:
    async def test(lfs: FakeLFS, insim: InSim) -> None:
        events: list[str] = []

        @insim.on_close
        async def again() -> None:
            await insim.close()
            events.append("close")

        @insim.on_close
        async def wait() -> None:
            await insim.wait_closed()
            events.append("wait_closed")

        async with asyncio.timeout(2), insim:
            await lfs.wait_connected()
        assert events == ["close", "wait_closed"]

    run(test)


def test_a_task_started_by_on_disconnect_may_close_too() -> None:
    async def test(lfs: FakeLFS, insim: InSim) -> None:
        events: list[str] = []

        @insim.on_disconnect
        async def gone() -> None:
            async with asyncio.timeout(1):
                await asyncio.create_task(insim.close())
            events.append("closed")

        async with insim:
            await lfs.wait_connected()
            await _until(lambda: insim.connected)
            await lfs.drop()
            await insim.wait_closed()
        assert events == ["closed"]

    run(test)


# connect() again (P-0119)


def test_a_connection_opened_again_is_closed_again() -> None:
    async def test(lfs: FakeLFS, insim: InSim) -> None:
        closed: list[int] = []
        insim.on_close(lambda: closed.append(1))
        for times in (1, 2):
            await insim.connect()
            await lfs.wait_connected(connections=times)
            await insim.close()
            assert not insim.connected
            await lfs.wait_disconnected()
            assert len(closed) == times

    run(test)


def test_connecting_while_connected_is_an_error() -> None:
    async def test(lfs: FakeLFS, insim: InSim) -> None:
        await insim.connect()
        with pytest.raises(RuntimeError, match="already"):
            await insim.connect()
        with pytest.raises(RuntimeError, match="already"):
            async with insim:
                pass
        assert insim.connected  # the first one goes on
        await insim.close()
        async with insim:
            with pytest.raises(RuntimeError, match="already"):
                await insim.connect()
            with pytest.raises(RuntimeError, match="already"):
                async with insim:
                    pass

    run(test)


def test_an_on_disconnect_may_connect_again() -> None:
    # With connect() alone nothing reconnects: a program may do it there.
    async def test(lfs: FakeLFS, insim: InSim) -> None:
        events: list[str] = []

        @insim.on_disconnect
        async def again() -> None:
            events.append("disconnect")
            if len(events) == 1:
                await insim.connect()
                await asyncio.sleep(0.05)
                events.append("connected again")

        await insim.connect()
        await lfs.wait_connected()
        await lfs.drop()
        await lfs.wait_connected(connections=2)
        await _until(lambda: insim.connected)
        await insim.close()
        await lfs.wait_disconnected()
        assert sorted(events) == ["connected again", "disconnect", "disconnect"]

    run(test)


def test_connecting_waits_for_a_closing_under_way() -> None:
    async def test(lfs: FakeLFS, insim: InSim) -> None:
        @insim.on_close
        async def slow() -> None:
            await asyncio.sleep(0.1)

        await insim.connect()
        await lfs.wait_connected()
        closing = asyncio.create_task(insim.close())
        await asyncio.sleep(0.05)
        await insim.connect()
        assert closing.done()
        assert insim.connected
        await insim.close()
        assert not insim.connected

    run(test)


# Failures that are not LFS being away (P-0120)

BAD_HOST = "a" * 70 + ".example"  # a label that is too long: it cannot even be looked up


def test_run_raises_when_it_can_never_connect() -> None:
    closed: list[int] = []
    insim = InSim(host=BAD_HOST)
    insim.on_close(lambda: closed.append(1))
    with pytest.raises(UnicodeError):
        insim.run()
    assert closed == [1]


def test_wait_closed_and_leaving_raise_what_ended_the_connection() -> None:
    async def test(lfs: FakeLFS, insim: InSim) -> None:
        insim.host = BAD_HOST
        with pytest.raises(UnicodeError):
            async with insim:
                async with asyncio.timeout(2):
                    await insim.wait_closed()
        with pytest.raises(UnicodeError):
            async with insim:
                await asyncio.sleep(0.3)
        insim.host = "127.0.0.1"  # put right, it works
        async with insim:
            await lfs.wait_connected()

    run(test)


# every() while connected (P-0003)


def test_every_registered_while_connected_starts_at_once_and_once() -> None:
    async def test(lfs: FakeLFS, insim: InSim) -> None:
        insim._retry_delays = (0.05,)
        calls: list[int] = []
        async with insim:
            await lfs.wait_connected()
            await _until(lambda: insim._accepted)
            insim.every(0.05)(lambda: calls.append(1))
            await _until(lambda: len(calls) >= 2)
            await lfs.drop()
            await lfs.wait_connected(connections=2)
            await _until(lambda: insim._accepted and insim.connected)
            calls.clear()
            await asyncio.sleep(0.28)
            assert 2 <= len(calls) <= 6  # one loop, not two
        after = len(calls)
        await asyncio.sleep(0.12)
        assert len(calls) == after

    run(test)


# The log


def test_lfs_closing_the_connection_is_logged(caplog: pytest.LogCaptureFixture) -> None:
    async def test(lfs: FakeLFS, insim: InSim) -> None:
        await insim.connect()
        await _until(lambda: insim._accepted)
        await lfs.drop()
        await _until(lambda: not insim.connected)
        await insim.close()

    with caplog.at_level(logging.WARNING, logger="lfs_insim"):
        run(test)
    assert "LFS closed the connection" in caplog.text


def test_closing_it_yourself_is_not_a_warning(caplog: pytest.LogCaptureFixture) -> None:
    async def test(lfs: FakeLFS, insim: InSim) -> None:
        async with insim:
            await lfs.wait_connected()
            await _until(lambda: insim._accepted)

    with caplog.at_level(logging.WARNING, logger="lfs_insim"):
        run(test)
    assert not caplog.records
