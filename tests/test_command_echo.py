"""What Commands answers is never taken for a command (P-0112, P-0113).

The real LFS gives a program's own messages back to it as IS_MSO: an IS_MSL as MSO.SYSTEM from
UCID 0 with TextStart 0 (the form of a line typed during a replay), and the chat as typed by this
computer. It removes the colours unless ISF.MSO_COLS is asked for.
"""

import asyncio

from lfs_insim import Command, Commands, InSim
from lfs_insim.packets import IS_ISM, IS_MSL, IS_MSO, IS_MST, IS_MSX, IS_NCN, MSO, TINY
from lfs_insim.packets._structure import InSimPacket
from lfs_insim.state import Roster
from lfs_insim.testing import FakeLFS
from lfs_insim.text import strip_colours

REMOTE = 4  # IS_NCN.Flags bit 2


class EchoLFS(FakeLFS):
    """A fake LFS that gives the messages back, as the real one does."""

    def __init__(self, *, guest: bool = False) -> None:
        super().__init__()
        self.me = 1 if guest else 0
        self.replies[TINY.NCN] = [IS_NCN(UCID=0, PName="Me", Total=1)]
        if guest:
            self.replies[TINY.ISM] = [IS_ISM(Host=0, HName="testing")]
            self.replies[TINY.NCN] = [
                IS_NCN(UCID=0, PName="host", Admin=1, Total=3, Flags=REMOTE),
                IS_NCN(UCID=1, PName="Me", Total=3),
                IS_NCN(UCID=3, PName="Bob", Total=3, Flags=REMOTE),
            ]

    async def _answer(self, packet: InSimPacket) -> bool:
        goes_on = await super()._answer(packet)
        if isinstance(packet, IS_MSL):
            await self.send(IS_MSO(UserType=MSO.SYSTEM, Msg=strip_colours(packet.Msg)))
        elif isinstance(packet, IS_MST | IS_MSX):
            await self.send(typed(strip_colours(packet.Msg), ucid=self.me, user_type=MSO.USER))
        return goes_on


def typed(text: str, *, ucid: int = 0, user_type: int = MSO.PREFIX) -> IS_MSO:
    return IS_MSO(UCID=ucid, UserType=user_type, TextStart=5, Msg=f"Me : {text}")


def chat(
    *lines: IS_MSO, guest: bool = False, says: str = "^1!quit ^8now"
) -> tuple[list[str], list[str]]:
    """What runs, and what is answered, when these lines are typed one after another."""
    ran: list[str] = []
    said: list[str] = []

    async def main() -> None:
        async with EchoLFS(guest=guest) as lfs:
            insim = InSim(port=lfs.port, prefix="!")
            commands = insim.use(Commands, guest_commands="everyone")
            aic = commands.command_group("aic")

            def note(command: Command) -> None:
                ran.append(f"{command.name} {' '.join(command.args)}".strip())

            def long(command: Command, number: int = 0) -> None:
                note(command)

            long.__doc__ = "A first line" + " that is long" * 10

            def repeat(command: Command) -> None:
                note(command)
                command.reply(says)

            commands.on_command("quit", admin=True)(note)
            commands.on_command("repeat")(repeat)
            commands.on_command("long")(long)
            aic.on_command("start")(note)
            aic.on_command("stop")(note)
            async with insim:
                await lfs.wait_connected()
                await insim.use(Roster).ready()
                for line in lines:
                    await lfs.send(line)
                    await asyncio.sleep(0.2)
            for packet in lfs.received:
                if isinstance(packet, IS_MSL | IS_MST | IS_MSX):
                    said.append(packet.Msg)

    asyncio.run(main())
    return ran, said


def test_the_help_of_a_command_does_not_run_it() -> None:
    ran, said = chat(typed("!quit ?"))
    assert ran == []
    assert len(said) == 1 and "!quit" in said[0]


def test_listing_a_group_does_not_run_its_commands_nor_list_it_again() -> None:
    ran, said = chat(typed("!aic"), typed("!aic jump"))
    assert ran == []
    assert len(said) == 6  # twice: a heading and the two commands


def test_a_function_may_answer_with_the_text_of_a_command() -> None:
    ran, _ = chat(typed("!repeat"))
    assert ran == ["repeat"]


def test_a_line_typed_during_a_replay_still_runs_after_an_answer() -> None:
    ran, _ = chat(typed("!quit ?"), IS_MSO(UserType=MSO.SYSTEM, Msg="!quit"))
    assert ran == ["quit"]


def test_as_guest_refusing_someone_does_not_run_the_command_as_this_computer() -> None:
    ran, said = chat(typed("!quit", ucid=3, user_type=MSO.USER), guest=True)
    assert ran == []
    assert said == ["Only admins may use !quit"]


def test_as_guest_an_answer_in_public_with_the_text_of_a_command_does_not_run_it() -> None:
    ran, _ = chat(typed("!repeat", ucid=3, user_type=MSO.USER), guest=True)
    assert ran == ["repeat"]


def test_an_answer_that_came_back_does_not_hide_the_same_line_typed_later() -> None:
    ran, _ = chat(
        typed("!repeat", ucid=1, user_type=MSO.USER),
        typed("!quit now", ucid=1, user_type=MSO.USER),
        guest=True,
    )
    assert ran == ["repeat", "quit now"]


def test_an_answer_with_characters_that_lfs_lacks_is_recognised() -> None:
    assert chat(typed("!repeat"), says="!quit \N{GRINNING FACE}")[0] == ["repeat"]
    assert chat(typed("!repeat"), says="!quit\0now")[0] == ["repeat"]


def test_a_public_answer_is_recognised_before_this_computer_is_known() -> None:
    async def main() -> list[str]:
        ran: list[str] = []
        async with EchoLFS(guest=True) as lfs:
            del lfs.replies[TINY.NCN][1]  # this computer's IS_NCN has not come
            insim = InSim(port=lfs.port, prefix="!")
            commands = insim.use(Commands, guest_commands="everyone")

            @commands.on_command("repeat")
            def repeat(command: Command) -> None:
                ran.append(command.name)
                command.reply("!repeat")

            async with insim:
                await lfs.wait_connected()
                await insim.use(Roster).ready()
                await lfs.send(typed("!repeat", ucid=3, user_type=MSO.USER))
                await asyncio.sleep(0.2)
        return ran

    assert asyncio.run(main()) == ["repeat"]


def test_an_answer_that_does_not_fit_is_cut_not_lost() -> None:
    for guest, limit in ((False, 127), (True, 95)):
        lines = [typed("!long ?"), typed("!long " + "x" * 100)]
        if guest:
            lines = [typed(line.text, ucid=3, user_type=MSO.USER) for line in lines]
        _, said = chat(*lines, guest=guest)
        assert len(said) == 2
        assert said[0].startswith("Use: !long [number]: A first line")
        assert said[0].endswith("...") and len(said[0]) <= limit
        assert "xxx..." in said[1] and said[1].startswith("!long: number must be a whole number")
