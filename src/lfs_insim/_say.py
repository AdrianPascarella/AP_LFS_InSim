"""Which packet carries a text to the chat: insim.say() and insim.command() (internal)."""

from __future__ import annotations

from lfs_insim.packets import IS_MSL, IS_MST, IS_MSX, IS_MTC, PacketError


def message(text: str, to: int | None) -> IS_MSL | IS_MST | IS_MSX | IS_MTC:
    """The packet for a text to everyone (None) or to one connection. PacketError if too long."""
    packet: IS_MSL | IS_MST | IS_MSX | IS_MTC
    if to == 0:
        packet = IS_MSL(Msg=text)  # LFS refuses IS_MTC in single player ("only for hosts")
    elif to is not None:
        packet = IS_MTC(UCID=to, Text=text)
    elif text.startswith("/"):
        raise ValueError(f"{text!r} is a command: use insim.command() to send it")
    else:
        packet = IS_MST(Msg=text)
        try:
            packet.pack()
        except PacketError:
            packet = IS_MSX(Msg=text)
    packet.pack()  # too long: fail here, even without a connection
    return packet


def command(text: str) -> IS_MST:
    """The packet for an LFS command ("/restart")."""
    if not text.startswith("/"):
        raise ValueError(f"{text!r} is not a command (they start with /): use insim.say()")
    packet = IS_MST(Msg=text)
    packet.pack()
    return packet
