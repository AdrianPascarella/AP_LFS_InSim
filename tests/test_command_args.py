"""Command arguments of your own type (`Annotated[T, Arg(...)]`), and numbers that are numbers.

Asked from lfs-ai-control (its W5.1): "!ai follow me max 10", where a speed is a number or "max".
And a float argument took "nan", "inf" and "1e999", which float() reads but no word means.
"""

import asyncio
import math
import sys
import textwrap
from collections.abc import Awaitable, Callable
from typing import Annotated, Any

import pytest

from lfs_insim import Arg, Command, Commands, InSim
from lfs_insim.packets import IS_MSO, IS_MTC, MSO
from lfs_insim.testing import FakeLFS


def typed(text: str, *, ucid: int = 3) -> IS_MSO:
    name = "^1Bob : "
    return IS_MSO(UCID=ucid, UserType=MSO.PREFIX, TextStart=len(name), Msg=name + text)


def run(test: Callable[[FakeLFS], Awaitable[None]], insim: InSim) -> None:
    async def main() -> None:
        async with FakeLFS() as fake:
            insim.port = fake.port
            async with insim:
                await fake.wait_connected()
                await _until(lambda: insim.connected)
                await test(fake)

    asyncio.run(main())


async def _until(condition: Callable[[], object], timeout: float = 2.0) -> None:
    async with asyncio.timeout(timeout):
        while not condition():
            await asyncio.sleep(0.01)


async def replies(lfs: FakeLFS, count: int) -> list[str]:
    """The next `count` IS_MTC texts that the program sends."""
    return [(await lfs.wait_for(IS_MTC)).Text for _ in range(count)]


def _kmh(word: str) -> float:
    """A speed in km/h, or "max"."""
    if word.lower() == "max":
        return math.inf
    value = float(word)
    if not math.isfinite(value):
        raise ValueError(word)
    return value


Kmh = Annotated[float, Arg(_kmh, "a number or max")]


def test_an_argument_of_your_own_type_is_read_by_its_arg() -> None:
    insim = InSim(prefix="!")
    commands = insim.use(Commands)
    got: list[tuple[object, ...]] = []

    @commands.on_command("follow")
    def follow(command: Command, who: str, kmh: Kmh = 80.0, gap: float = 10.0) -> None:
        """Follow a car."""
        got.append((who, kmh, gap))

    async def test(lfs: FakeLFS) -> None:
        await lfs.send(typed("!follow me max 10"), typed("!follow Bob 50"), typed("!follow Ann"))
        await _until(lambda: len(got) == 3)
        assert got == [("me", math.inf, 10.0), ("Bob", 50.0, 10.0), ("Ann", 80.0, 10.0)]
        await lfs.send(typed("!follow me fast"), typed("!follow ?"))
        assert await replies(lfs, 2) == [
            "!follow: kmh must be a number or max, not 'fast'. Use: !follow <who> [kmh] [gap]",
            "Use: !follow <who> [kmh] [gap]: Follow a car.",
        ]

    run(test, insim)


def test_a_rest_parameter_may_have_an_arg_too() -> None:
    insim = InSim(prefix="!")
    commands = insim.use(Commands)
    got: list[tuple[float, ...]] = []

    @commands.on_command("speeds")
    def speeds(command: Command, *kmh: Kmh) -> None:
        got.append(kmh)

    async def test(lfs: FakeLFS) -> None:
        await lfs.send(typed("!speeds 30 MAX 60"))
        await _until(lambda: len(got) == 1)
        assert got == [(30.0, math.inf, 60.0)]

    run(test, insim)


@pytest.mark.parametrize("word", ["nan", "inf", "-inf", "infinity", "1e999"])
def test_a_float_argument_is_never_infinite_or_nan(word: str) -> None:
    insim = InSim(prefix="!")
    commands = insim.use(Commands)
    called: list[float] = []

    @commands.on_command("ratio")
    def ratio(command: Command, value: float) -> None:
        called.append(value)

    async def test(lfs: FakeLFS) -> None:
        await lfs.send(typed(f"!ratio {word}"), typed("!ratio -2.5e3"))
        assert await replies(lfs, 1) == [
            f"!ratio: value must be a number, not '{word}'. Use: !ratio <value>"
        ]
        await _until(lambda: len(called) == 1)
        assert called == [-2500.0]

    run(test, insim)


def test_annotated_without_an_arg_is_its_type() -> None:
    insim = InSim(prefix="!")
    commands = insim.use(Commands)
    got: list[int] = []

    @commands.on_command("laps")
    def laps(command: Command, count: Annotated[int, "how many"]) -> None:
        got.append(count)

    async def test(lfs: FakeLFS) -> None:
        await lfs.send(typed("!laps x"), typed("!laps 3"))
        assert await replies(lfs, 1) == [
            "!laps: count must be a whole number, not 'x'. Use: !laps <count>"
        ]
        await _until(lambda: got == [3])

    run(test, insim)


def test_other_types_still_fail_when_registered() -> None:
    insim = InSim(prefix="!")
    commands = insim.use(Commands)
    with pytest.raises(TypeError, match=r"go: at is a complex; .*Annotated\[T, Arg\(\.\.\.\)\]"):

        @commands.on_command("go")
        def go(command: Command, at: complex) -> None: ...

    with pytest.raises(TypeError, match="go: at is a complex"):

        @commands.on_command("go")
        def go2(command: Command, at: Annotated[complex, "no Arg"]) -> None: ...


# Annotations that cannot be read when registered (P-0115)


def _module(source: str) -> dict[str, Any]:
    """The names of a module with this source: annotations are resolved among a module's names."""
    names: dict[str, Any] = {"__name__": "a_program"}
    exec(textwrap.dedent(source), names)
    return names


def _typed_with(handler: Callable[..., None], *lines: str) -> list[str]:
    """What is answered to these lines when "!speed" is this function."""
    insim = InSim(prefix="!")
    insim.use(Commands).on_command("speed")(handler)
    answers: list[str] = []

    async def test(lfs: FakeLFS) -> None:
        await lfs.send(*(typed(line) for line in lines))
        answers.extend(await replies(lfs, len(lines)))

    run(test, insim)
    return answers


def test_arguments_are_converted_when_the_annotation_of_command_cannot_be_read(
    caplog: pytest.LogCaptureFixture,
) -> None:
    names = _module(
        """
        from __future__ import annotations
        from typing import TYPE_CHECKING
        if TYPE_CHECKING:
            from lfs_insim import Command

        def speed(command: Command, kmh: int) -> None:
            command.reply(repr(kmh))
        """
    )
    assert _typed_with(names["speed"], "!speed 80", "!speed abc") == [
        "80",
        "!speed: kmh must be a whole number, not 'abc'. Use: !speed <kmh>",
    ]
    assert not caplog.records


@pytest.mark.skipif(sys.version_info < (3, 14), reason="annotations are read at once")
def test_the_same_without_the_future_import() -> None:
    names = _module(
        """
        def speed(command: Command, kmh: int) -> None:
            command.reply(repr(kmh))
        """
    )
    assert _typed_with(names["speed"], "!speed 80") == ["80"]


def test_arguments_of_a_partial_and_of_a_method_are_converted() -> None:
    names = _module(
        """
        from __future__ import annotations
        import functools

        class Car:
            def speed(self, command: object, kmh: int) -> None:
                command.reply(repr(kmh))

            def __call__(self, command: object, kmh: int) -> None:
                command.reply(repr(kmh))

        def speed(unit: str, command: object, kmh: int) -> None:
            command.reply(repr(kmh) + unit)

        partial = functools.partial(speed, " km/h")
        """
    )
    assert _typed_with(names["partial"], "!speed 80") == ["80 km/h"]
    assert _typed_with(names["Car"]().speed, "!speed 80") == ["80"]
    assert _typed_with(names["Car"](), "!speed 80") == ["80"]


def test_an_argument_whose_annotation_cannot_be_read_is_text_and_says_so(
    caplog: pytest.LogCaptureFixture,
) -> None:
    names = _module(
        """
        from __future__ import annotations

        def speed(command: object, kmh: Missing, laps: int) -> None:
            command.reply(repr((kmh, laps)))
        """
    )
    assert _typed_with(names["speed"], "!speed 80 3") == ["('80', 3)"]
    assert "speed: the annotation of kmh cannot be read" in caplog.text
    assert "Missing" in caplog.text
