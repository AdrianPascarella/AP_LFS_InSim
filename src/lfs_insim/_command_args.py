"""The words after a chat command, as the arguments of its function (for lfs_insim._commands)."""

from __future__ import annotations

import functools
import inspect
import logging
import math
import sys
import typing
from collections.abc import Callable
from dataclasses import dataclass
from typing import Annotated, Any, get_args

log = logging.getLogger("lfs_insim")


@dataclass(frozen=True)
class Arg:
    """How a command argument of your own type is read from its word.

    Put it in the annotation, after the type the function gets, so type checkers still see that
    type: a speed that is a number or "max" (infinity) is

        Kmh = Annotated[float, Arg(parse_kmh, "a number or max")]

        @commands.on_command("speed")
        def speed(command: Command, kmh: Kmh) -> None: ...

    "!speed fast" is answered "kmh must be a number or max, not 'fast'" with the usage.
    """

    parse: Callable[[str], Any]
    """Turns the word into the value; raises ValueError if it does not fit."""
    expected: str
    """What the word should be, for the reply: "a number or max"."""


def _number(word: str) -> float:
    """float() also reads "nan", "inf" and "1e999", which no word means as a number."""
    value = float(word)
    if not math.isfinite(value):
        raise ValueError(word)
    return value


_BUILTIN: dict[Any, Arg] = {
    str: Arg(str, "text"),
    int: Arg(int, "a whole number"),
    float: Arg(_number, "a number"),
}


def _arg_of(kind: Any) -> Arg | None:
    """The Arg for an annotation: its own in Annotated[T, Arg(...)], else T's; None if none."""
    if typing.get_origin(kind) is Annotated:
        kind, *extras = get_args(kind)
        for extra in extras:
            if isinstance(extra, Arg):
                return extra
    return _BUILTIN.get(kind)


class Misuse(Exception):
    """Words that do not fit the function; the message says why, for the reply."""


@dataclass(frozen=True)
class Param:
    name: str
    arg: Arg
    optional: bool
    rest: bool

    def usage(self) -> str:
        if self.rest:
            return f"[{self.name}...]"
        return f"[{self.name}]" if self.optional else f"<{self.name}>"

    def convert(self, word: str) -> Any:
        try:
            return self.arg.parse(word)
        except ValueError:
            shown = word if len(word) <= 24 else word[:21] + "..."  # leaves room for the usage
            raise Misuse(f"{self.name} must be {self.arg.expected}, not {shown!r}") from None


def _signature(handler: Callable[..., Any]) -> inspect.Signature:
    if sys.version_info >= (3, 14):  # annotations are read now: one that cannot be must not raise
        import annotationlib

        return inspect.signature(handler, annotation_format=annotationlib.Format.FORWARDREF)
    return inspect.signature(handler)


def _names_of(handler: Any) -> dict[str, Any]:
    """The module's names where the function was written, to read annotations kept as text."""
    while True:
        if isinstance(handler, functools.partial):
            handler = handler.func
        elif inspect.ismethod(handler):
            handler = handler.__func__
        elif hasattr(handler, "__wrapped__"):
            handler = handler.__wrapped__
        elif hasattr(handler, "__globals__"):
            return dict(handler.__globals__)
        elif inspect.isfunction(type(handler).__call__):
            handler = type(handler).__call__  # an object that can be called
        else:
            return dict(vars(sys.modules.get(getattr(handler, "__module__", ""), object)))


def _resolved(name: str, param: inspect.Parameter, names: dict[str, Any]) -> Any:
    """The type of an argument, read on its own: another annotation that cannot be read (Command
    imported under TYPE_CHECKING) does not matter. Its own is then text, with a warning."""
    if param.annotation is param.empty:
        return str

    def holder() -> None: ...

    holder.__annotations__ = {param.name: param.annotation}
    try:
        return typing.get_type_hints(holder, names, include_extras=True)[param.name]
    except Exception as error:
        log.warning(
            "command %s: the annotation of %s cannot be read (%s), so its words are given as they"
            " are, unchecked; import its type outside TYPE_CHECKING, at the top of the module",
            name,
            param.name,
            error,
        )
        return str


def read_params(name: str, handler: Callable[..., Any]) -> list[Param] | None:
    """The arguments of a command function; None if it takes only the Command (any words)."""
    try:
        signature = _signature(handler)
    except (TypeError, ValueError):
        return None  # a builtin without a signature
    params = list(signature.parameters.values())
    if not params or params[0].kind in (params[0].KEYWORD_ONLY, params[0].VAR_KEYWORD):
        raise TypeError(f"{name}: the function needs a first parameter for the Command")
    if params[0].kind is params[0].VAR_POSITIONAL:
        return None  # like print(*args): it takes the Command and nothing is checked
    names = _names_of(handler)
    result: list[Param] = []
    for param in params[1:]:
        if param.kind is param.VAR_KEYWORD:
            continue
        if param.kind is param.KEYWORD_ONLY:
            if param.default is param.empty:
                raise TypeError(f"{name}: {param.name} must have a default (it is not a word)")
            continue
        kind = _resolved(name, param, names)
        arg = _arg_of(kind)
        if arg is None:
            if typing.get_origin(kind) is Annotated:
                kind = get_args(kind)[0]
            shown = getattr(kind, "__name__", repr(kind))
            raise TypeError(
                f"{name}: {param.name} is a {shown}; command arguments are str, int or float,"
                " or your own type as Annotated[T, Arg(...)]"
            )
        optional = param.default is not param.empty
        result.append(Param(param.name, arg, optional, param.kind is param.VAR_POSITIONAL))
    return result or None
