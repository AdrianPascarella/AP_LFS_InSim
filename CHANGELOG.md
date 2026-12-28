# Changelog

## 0.9.3 (not published yet)

- Fixed: `Commands` could take its own answers for commands, since 0.9.2 on this computer and
  before it as a guest. LFS gives a program its messages back, so `!quit ?` ran a `quit` without a
  docstring, typing only the name of a group (`!aic`) ran all of its commands over and over, and
  with `guest_commands="everyone"` a stranger refused an admin command got it run as this computer.
  Now an answer that comes back is recognised, and the ones `Commands` writes no longer start with
  a command: "Only admins may use !quit", "Use: !speed <kmh>: ...", "Commands of !aic:".
- Fixed: an answer of `Commands` that did not fit in a message (a long docstring, or a long word
  typed) was lost, and with `errors="raise"` it closed the program. Now it is cut.
- Fixed: as host, `Commands` could run a notice of LFS as a command of this computer if it started
  with one ("!quit connected", for someone called "!quit"), since 0.9.2. System messages are now
  read as commands only when LFS is in no server, neither as host nor as a guest.
- Fixed: the arguments of a chat command were all given as text, unchecked, when one annotation
  could not be read (`Command` imported under `TYPE_CHECKING`, with annotations kept as text), and
  for a `functools.partial`. Now each argument is read on its own; one whose own annotation cannot
  be read is still text, and a warning in the log says so.
- Fixed: when LFS took more than a second to answer after joining a server (loading the track),
  `Roster.guest` went back to false, so the server's host counted as this computer, and `ready()`
  returned with nobody in the roster. Now what LFS said stands, and `ready()` waits until LFS names
  someone; only an LFS that answers from no server may have nobody. In your tests with `FakeLFS`, a
  server (an `IS_ISM` with a name) needs its `IS_NCN` in `replies[TINY.NCN]`.
- Fixed: closing while an `async def` `on_disconnect` was running (LFS had just gone) cut it half
  way and skipped the ones after it, and `close()` and `async with` could return before `on_close`:
  what they were saving was lost. Now closing waits for all of them. `close()` inside `on_close`
  no longer hangs: there, as in `on_disconnect`, it returns at once.
- Fixed: after `close()` and `connect()` again, the next `close()` did nothing and the connection
  stayed open. `connect()` or `async with` on an `InSim` that is already connected, which left the
  first connection open for good, now raises `RuntimeError`.
- Fixed: `run()` and `wait_closed()` returned as if all were well when connecting failed for a
  reason that trying again will not mend (a host name that is not valid). Now it closes and that
  error is raised.
- Fixed: `@insim.every(...)` used while connected did not start until the next connection. Now it
  starts at once, as `on_connect` does.
- Fixed: a `^` before a character of another code page ("^ж") reached LFS as another text.
- Fixed: a plugin whose `__init__` failed counted as in use, so `insim.use()` with other options
  was then an error, and without them gave the half made one. The handlers it had registered stay:
  do what can fail first.
- `FakeLFS(echo=True)` gives a program its messages back, as the real LFS does.
- The log says when LFS closes the connection, and any network error while reading is reported.

## 0.9.2

- Fixed: chat commands typed while watching a replay never ran. There LFS sends what is typed on
  this computer only as a system message (`MSO.SYSTEM`, UCID 0, `TextStart` 0, the bare text);
  now `Commands` runs it as this computer (`command.local`, answered with `IS_MSL`) when it starts
  with one of its commands. If LFS later sends the same line in the usual form, within a minute,
  it is not run again. Other system messages are still never commands, and as a guest none is.
- Fixed: as a guest, `/o !cmd` (`MSO.O`) with UCID 0 was dropped while this computer's
  connection was not known yet. `MSO.O` is only ever this computer's own text, so it is local
  whatever its UCID.
- Known limit: chat recorded in a replay (`MSO.USER` from its own UCID) is never this computer
  nor an admin, but a command in it that anyone may use still runs, as in 0.9.1: LFS does not
  say whether a multiplayer replay is loaded (`ISS_REPLAY` marks single player replays only).

## 0.9.1

- Fixed: an `on_connect` function registered while connected was not called until the next
  connection, so a plugin made late never asked LFS for the state: `insim.use(Roster)` after
  connecting stayed empty and `roster.ready()` waited for good. Now it is called at once for this
  connection (and its `on_disconnect` when it ends).
- Fixed: `Roster.guest` was true in single player. There LFS answers `TINY_ISM` with `Host` 0 and
  no server name (it was thought not to answer), so now a guest is `Host` 0 with a name. `ready()`
  no longer waits a second in single player.
- `FakeLFS` answers `TINY_ISM` as the real LFS does in single player, unless the test puts its own
  answer in `replies`.

## 0.9.0

- Chat command arguments of your own type: `kmh: Annotated[float, Arg(parse_kmh, "a number or
  max")]` reads the word with `parse_kmh` (which raises `ValueError` when it does not fit) and,
  when it does not, answers "kmh must be a number or max, not 'fast'" with the usage. `Arg` is
  exported from `lfs_insim`; `Annotated[int, ...]` without an `Arg` is still an `int`. See
  [Chat commands](docs/insim.md#chat-commands).
- Fixed: a `float` argument took `nan`, `inf` and `1e999` (which `float()` reads); now they are
  answered with the usage, like any word that is not a number.

## 0.8.1

- Names for the values of `IS_AIC` inputs, read from the comments of InSim.txt:
  `AIInputVal(Input=CS.INDICATORS, Value=INDICATORS.LEFT)`. `STEER` (`HARD_LEFT`, `CENTRE`,
  `HARD_RIGHT`), `TOGGLE` (`TOGGLE`, `OFF`, `ON`, for every input marked 'toggle'), `HEADLIGHTS`,
  `SIREN`, `INDICATORS`, `LOOK` and `GEAR` (`REVERSE`, `NEUTRAL`, `FIRST`... numbered as
  `IS_AII.Gear`, and `SEQUENTIAL` = 255). The docstring of each `CS` input names its class. Seen in LFS 0.8C32 on an AI car: the
  gears, the indicators, `HEADLIGHTS.HIGH` and `TOGGLE` on `CS.IGNITION`.
- Docs: how to reach the host's own InSim when the server was started from the game (it runs on
  LFS's hosting service): its IP, InSim port and access list on lfs.net. See
  [Chat commands](docs/insim.md#chat-commands).

## 0.8.0

- `InSim(udp_port=30001)`: the UDP port where LFS sends OutSim and OutGauge started with
  `SMALL_SSP` / `SMALL_SSG`, with no `cfg.txt` lines. LFS also sends IS_MCI and IS_NLP there, which
  InSim does not read, so `ISF.MCI` and `ISF.NLP` raise `ValueError` with it. See
  [Without cfg.txt](docs/outsim-outgauge.md#without-cfgtxt-started-by-insim).
- Docstrings say what LFS does and InSim.txt does not, as seen in LFS 0.8C32: `UVal` of
  `SMALL.SSP` / `SMALL.SSG` is in hundredths of a second; any `IS_AIC` disables the AI driver
  completely, as Scawen says (it stops driving, and `CS.STOP_CONTROL` does not give it back), while
  `SMALL.AII` only reads it. Also: every `IS_TTC`, and `IS_AXM` with `PMO.GET_Z`, needs a non-zero
  `ReqI`, or LFS ignores it.
- Docs: with LFS 0.8C32, a server started from the game (*Create new host*) makes the game an
  admin guest, so its InSim cannot do what only a host may (`IS_MTC`, `IS_PLC`...). See
  [Chat commands](docs/insim.md#chat-commands).

## 0.7.0

- `await insim.request.IS_STA()`, `await insim.request_all.IS_NPL()`: the editor lists what LFS
  sends on request, and what it sends in several packets, with what each returns.
  `insim.request(IS_STA)` and `insim.request_all(IS_NPL)` still work.
- `await insim.instruct.IS_RIP(RName="race", timeout=30)` and `insim.instruct.IS_SSH(Name=...)`:
  send an instruction that LFS answers when it is done (load or move through a replay, save a
  screenshot) and wait for the reply. `insim.instruct(packet)` for one already built. See
  [Asking LFS](docs/insim.md#asking-lfs).
- `lfs_insim.packets.unpack_insim(data)`: read one InSim packet from its bytes, whatever its type.
  It refuses bytes left over after the packet. See
  [Packets from their bytes](docs/testing.md#packets-from-their-bytes).
- `PTYPE` (`FEMALE`, `AI`, `REMOTE`): the bits of `IS_NPL.PType`, e.g.
  `packet.PType & PTYPE.AI`. Also `NCNF` (`IS_NCN.Flags`: `REMOTE`), `SCHF` (`IS_SCH.Flags`:
  `SHIFT`, `CTRL`) and `PLHF` (`PlayerHCap.Flags` in `IS_PLH`: `SET_MASS`, `SET_TRES`, `SILENT`).
  InSim.txt gives these bits only in a comment, so there were no enums.
- Enums for values that InSim.txt lists only in a comment: `RACING` (`IS_STA.RaceInProg`), `WIND`
  (`IS_STA.Wind`, `IS_RST.Wind`), `OFFON` (`IS_SFP.OffOn`, `IS_FLG.OffOn`), `ACR` (`IS_ACR.Result`),
  `ISM` (`IS_ISM.Host`), `FLG` (`IS_FLG.Flag`: `BLUE`, `YELLOW`), `HLVC` (`IS_HLV.HLVC`) and
  `REPLAY` (`IS_RIP.MPR`). E.g. `if packet.Result == ACR.REJECTED: ...`.
- Fixed: `await insim.connect()` did not run the `on_connect` functions (nor `on_disconnect`
  when it ended), so a plugin that asks LFS on connecting, like `Roster`, never got its answers:
  `await roster.ready()` waited forever. Only `async with insim:` and `run()` ran them.

## 0.6.0

- **Breaking:** chat commands are a plugin. `commands = insim.use(Commands)`, then
  `@commands.on_command(...)` and `commands.command_group(...)`; `InSim` no longer has
  `on_command` or `command_group`. `guest_commands=` moves from `InSim` to
  `insim.use(Commands, guest_commands=...)`. Their prefix is the `InSim`'s by default, or
  `insim.use(Commands, prefix="!")`.
- Plugins: `insim.use(Type, **options)` gives the one instance of a plugin for that connection,
  made the first time. A plugin is a function or a class that takes the InSim; `lfs_insim.Plugin`
  is the base class for the second kind, and making a second one of the same type directly raises
  `ValueError`.
- The same `request()` or `request_all()` made while one waits is sent once, and both get the
  answer, unless something has arrived from LFS in between (it may have changed the answer).
- `insim.need(flags=..., interval_ms=...)`: what a plugin needs in `IS_ISI`, added to the rest
  (flags added up, the shortest interval kept). Asked for while connected, from the next connection.
- `insim.reserve_click_ids(count)`: a range of button ClickIDs that no other plugin gets.
- `@insim.on_close`: once, when the InSim is closed (also on Ctrl+C), for a plugin to save what it
  keeps.
- When LFS closes the connection before answering `IS_ISI`, the warning also names the other cause
  seen: 8 InSim programs already connected (LFS's limit).
- `lfs_insim.testing.FakeLFS`: a fake LFS to test a program or a plugin without the game. See
  [Testing without LFS](docs/testing.md).
- New guide pages: [Plugins](docs/plugins.md) and [Testing without LFS](docs/testing.md). The
  examples are plugins (functions), and `examples/together.py` runs three of them in one program.
- `await roster.ready()` waits until the roster has the whole picture of the connection.
- `Roster` is a plugin: `roster = insim.use(Roster)` (`Roster(insim)` still works, once). The chat
  commands now share it instead of making a second roster that asked LFS for everyone again.

## 0.5.0

- Chat commands as a guest in someone else's server: only this computer may use them unless
  `InSim(guest_commands="everyone")`; `admin=True` means this computer; `command.reply()` answers
  you with `IS_MSL` (LFS refuses `IS_MTC` from a guest) and anyone else in the public chat;
  `/o !command` keeps a command to yourself. `Command.local` says whether this computer typed it.
  See [As a guest](docs/insim.md#chat-commands).
- `on_command(..., prefix=".")` and `command_group(..., prefix=".")`: a prefix of their own
  instead of the `InSim`'s, so `!who` and `.who` can be different commands. See
  [Chat commands](docs/insim.md#chat-commands).
- `roster.guest` and `roster.local` (this computer's connection). Programs with chat commands now
  always have a roster of their own.
- `Roster` no longer logs an error when the connection closes while it asks LFS for everyone.

## 0.4.0

- Chat commands take their arguments from the function: `def speed(command, kmh: int, who: str =
  "all")` for `!speed 80`. Words that do not fit are answered with the usage, and `!speed ?` with
  the usage and the docstring's first line. A function of only the `Command` works as before.
- `on_command(..., admin=True)` (LFS admins and the host) and `allow=` (your own rule).
- `insim.command_group("aic")`: `!aic start`, `!aic stop`; `!aic` alone lists them.
- Units: `car.speed_kmh`, `car.x_m`, `car.heading_deg`... on `CompCar`, `Vec`, the contacts of
  `IS_CON` / `IS_OBH` / `IS_HLV` and `OutGaugePack`, and `lfs_insim.units` with the conversions
  both ways (`Vec.from_metres()` to send a position). See [Units](docs/units.md).
- `insim.watch(before=..., after=...)`: see every packet before and after the handlers, to keep
  state of your own the way `Roster` does (it now uses only this). `InSimPacket`, the base of
  every packet, is in `lfs_insim.packets` to annotate them. See
  [Your own state](docs/roster-and-text.md#your-own-state).
- `IS_REO(NumP=3, PLID=[5, 2, 9])` and `IS_HCP(Info=[...])` with fewer items than the packet holds:
  the rest is filled with zeros (no player, no handicap) when sent. Other fixed lists, like
  `Tyres`, must still be complete.
- Packets that arrive together are handled one after the other: a packet's `async def` handlers
  take their first step, and `Roster` and `watch(after=)` see it, before the next packet. Before,
  a connection that left and a new one with the same UCID, read at once, could vanish from
  `Roster`.

## 0.3.0

- `@insim.on_disconnect`: called when a connection ends (LFS closed, lost, or you closed), once
  for each `on_connect`. `insim.reconnected` says, in `on_connect`, whether it is a reconnection.
- `InSim(errors="raise")` (and `OutSim`, `OutGauge`): the first error in a handler closes and is
  raised by `run()`, `wait_closed()` and `async with`, instead of only being logged. For
  development; the default stays `"log"`.
- `lfs_insim.text.Colour` and `coloured()`: colours to send (`f"{Colour.RED}Stop"`).
- `close()` closes once: a second call (from a handler and from `async with`, say) waits for the
  first instead of cancelling it half way, and `wait_closed()` returns when the closing is done.
- `@insim.on.IS_TINY(TINY.MPE)` and `@insim.on.IS_SMALL(SMALL.VTA, SMALL.RTP)`: the function is
  called only for those subtypes. `@insim.on.IS_TINY` alone still gets all of them.
  `insim.on(IS_TINY, TINY.MPE)` is the same. Only the subtypes that LFS sends are accepted, as
  InSim.txt marks them (`TINY.NCN` is a request: an error). Checked by the type checker and when
  run; the list is in [Packets by direction](docs/packets.md#subtypes).

## 0.2.0

- `@insim.on.IS_NPL` and `insim.send.IS_MST(Msg=...)`: the editor lists only the packets LFS sends
  under `insim.on.` and only the packets a program sends under `insim.send.`, and `send.IS_XXX`
  shows the fields of the packet. Same for `@outsim.on.OutSimPack2` and `@gauge.on.OutGaugePack`.
  `insim.on(IS_NPL)` and `insim.send(IS_MST(...))` still work and do the same.
- `lfs_insim.received` and `lfs_insim.sent`: the same packet classes, listed by direction
  (`packet: received.IS_NPL`).
- Every packet knows its direction (`info`, `instruction` or `both ways`, as InSim.txt marks it).
  `on()` of a packet LFS never sends, or `send()` of one only LFS sends, is an error in mypy and a
  `TypeError` when run.
- New page [Packets by direction](docs/packets.md); guide and examples use the new forms.

## 0.1.0

First release (alpha). The API may still change before 1.0.

- InSim over TCP: every packet of the protocol, generated from the specification published at
  lfs.net; handlers with `@insim.on`, chat commands, `say()`/`command()`, `request()`/
  `request_all()`, `every()`, and automatic reconnection.
- OutSim (`OutSimPack` and `OutSimPack2`) and OutGauge over UDP, alone or together with InSim
  through `run()`.
- `lfs_insim.state.Roster` (connections and players) and `lfs_insim.text` (`plain`,
  `strip_colours`).
- Checked against a real LFS 0.8C, and by the tests against a fake LFS.
