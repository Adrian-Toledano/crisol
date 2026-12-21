"""A command group that imports a command only when it is used.

Every command module pulls the settings, the container and the adapters
with it, which is most of the start-up time. `--help` and `version` need
only the names and the help texts, so each lazy command is a stub until
it is run. The file is ordered constants, classes, then functions.
"""

import importlib
from collections.abc import Callable
from typing import Any, NamedTuple, cast

import typer
import typer.core
import typer.main

from crisol.entrypoints.cli.common import summarize_help
from crisol.entrypoints.cli.help_texts import (
    BENCH_HELP,
    CHAT_HELP,
    CONNECT_HELP,
    DOCTOR_HELP,
    MODEL_HELP,
    PERF_HELP,
    RUNTIME_HELP,
    TUNE_HELP,
    UI_HELP,
)

PACKAGE = "crisol.entrypoints.cli"


class LazyEntry(NamedTuple):
    """
    Where a command lives and what `--help` says about it.

    :ivar str name: The command name on the command line.
    :ivar str module: The module under the cli package, loaded on use.
    :ivar str attribute: The command function or the sub-app in it.
    :ivar str help: The text shown in the command list.
    :ivar bool is_group: True when the attribute is a `typer.Typer`.
    """

    name: str
    module: str
    attribute: str
    help: str
    is_group: bool


LAZY_ENTRIES = (
    LazyEntry("chat", "chat", "chat_command", CHAT_HELP, False),
    LazyEntry("doctor", "doctor", "doctor_command", DOCTOR_HELP, False),
    LazyEntry("bench", "bench", "bench_app", BENCH_HELP, True),
    LazyEntry("connect", "connect", "connect_app", CONNECT_HELP, True),
    LazyEntry("model", "model", "model_app", MODEL_HELP, True),
    LazyEntry("perf", "perf", "perf_app", PERF_HELP, True),
    LazyEntry("runtime", "runtime", "runtime_app", RUNTIME_HELP, True),
    LazyEntry("tune", "tune", "tune_app", TUNE_HELP, True),
    LazyEntry("ui", "ui", "ui_app", UI_HELP, True),
)
# The order `--help` lists them: the commands, then the groups.
LIST_ORDER = (
    "chat",
    "doctor",
    "version",
    "bench",
    "connect",
    "model",
    "perf",
    "runtime",
    "tune",
    "ui",
)


class LazyGroup(typer.core.TyperGroup):
    """
    The root group: its lazy commands are stubs until one is run.

    Invariants: the command list and its help texts equal those of an
    eager registration; a stub is replaced by the real command before
    the command is resolved.
    """

    def __init__(self, **attrs: Any) -> None:
        """
        Build the group and put a stub for each lazy command.

        :param Any attrs: What `typer.Typer` passes to a group.
        :returns: Nothing.
        :rtype: None
        """
        super().__init__(**attrs)
        known = dict(self.commands)
        for entry in LAZY_ENTRIES:
            known[entry.name] = typer.core.TyperCommand(
                name=entry.name, help=entry.help
            )
        self.commands = {name: known[name] for name in LIST_ORDER}

    def resolve_command(
        self, ctx: Any, args: list[str]
    ) -> tuple[str | None, Any, list[str]]:
        """
        Load the real command named first in the arguments, then resolve.

        :param Any ctx: The click context.
        :param list[str] args: The arguments after this group's options.
        :returns: What the group's own `resolve_command` returns.
        :rtype: tuple[str | None, Any, list[str]]
        """
        entry = find_entry(args[0] if args else "")
        if entry is not None:
            self.commands[entry.name] = load_command(entry)
        return super().resolve_command(ctx, args)


def find_entry(name: str) -> LazyEntry | None:
    """
    Return the lazy entry with this name.

    :param str name: A command name.
    :returns: The entry, or None when the name is not lazy.
    :rtype: LazyEntry | None
    """
    for entry in LAZY_ENTRIES:
        if entry.name == name:
            return entry
    return None


def load_command(entry: LazyEntry) -> Any:
    """
    Import the module of an entry and build its click command.

    :param LazyEntry entry: The command to load.
    :returns: The click command or group, as an eager registration gives.
    :rtype: Any
    """
    module = importlib.import_module(f"{PACKAGE}.{entry.module}")
    target = getattr(module, entry.attribute)
    if entry.is_group:
        summarize_help(target)
        return typer.main.get_group(target)
    single = typer.Typer(add_completion=False)
    single.command(name=entry.name, help=entry.help)(
        cast(Callable[..., object], target)
    )
    return typer.main.get_command(single)
