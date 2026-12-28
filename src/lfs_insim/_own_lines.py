"""The lines this program wrote in LFS, told apart when LFS gives them back (internal).

LFS sends a program its own messages: an IS_MSL comes as IS_MSO with MSO.SYSTEM, UCID 0 and
TextStart 0, the very form of a line typed during a replay (_typed_here), and what it writes in the
chat comes as typed by this computer. Without this, an answer such as "!who" would run !who.
"""

from __future__ import annotations

import time
from collections.abc import Callable

from lfs_insim.text import plain

ECHO_WINDOW = 5.0
"""Seconds during which a line that comes from LFS may be one that was written."""


class OwnLines:
    """The lines written lately; each comes back once at most."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self.clock = clock
        self._lines: list[tuple[float, str]] = []  # when, the line as compared

    def wrote(self, text: str) -> None:
        self._forget_old()
        self._lines.append((self.clock(), _compared(text)))

    def is_echo(self, text: str) -> bool:
        """Whether this text from LFS is a line written lately (forgotten when found)."""
        self._forget_old()
        for each in self._lines:
            if each[1] == _compared(text):
                self._lines.remove(each)
                return True
        return False

    def _forget_old(self) -> None:
        now = self.clock()
        self._lines = [(at, line) for at, line in self._lines if now - at <= ECHO_WINDOW]


def _compared(text: str) -> str:
    """LFS removes the colours (unless ISF.MSO_COLS) and may escape characters: compare without."""
    return " ".join(plain(text).split())
