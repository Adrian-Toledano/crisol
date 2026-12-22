"""Pieces the CLI commands share: the provider override and errors.

The file is ordered constants, classes, then functions.
"""

import inspect
import sys
from collections.abc import Callable
from enum import StrEnum
from typing import TYPE_CHECKING, NoReturn

import typer

from crisol.config.settings import Settings
from crisol.domain.errors import ConfigError, ProviderUnavailable
from crisol.domain.evals import EvalSuite
from crisol.domain.routing import RoutePolicy

if TYPE_CHECKING:
    from rich.console import Console

SuiteChoice = EvalSuite
"""The values `--suite` accepts: the domain `EvalSuite`."""


class ProviderChoice(StrEnum):
    """
    The values `--provider` accepts, as in `Settings.provider`.
    """

    FAKE = "fake"
    OPENAI_COMPAT = "openai_compat"


def apply_provider(
    settings: Settings, provider: ProviderChoice | None
) -> Settings:
    """
    Return the settings with the provider replaced, if one was given.

    :param Settings settings: The loaded settings (frozen).
    :param ProviderChoice | None provider: Provider override, or None.
    :returns: A copy with that provider, or the same settings.
    :rtype: Settings
    """
    if provider is None:
        return settings
    return settings.model_copy(update={"provider": provider.value})


def think_option(think: bool) -> bool | None:
    """
    Turn the `think` setting into the option sent to the provider.

    :param bool think: The setting. True means "as the server does".
    :returns: False when thinking is off, else None (server default).
    :rtype: bool | None
    """
    return None if think else False


def exit_with_error(message: str) -> NoReturn:
    """
    Print a short message on standard error and exit with code 1.

    :param str message: The text to print, without the "error:" prefix.
    :returns: Never.
    :rtype: NoReturn
    :raises typer.Exit: Always, with code 1.
    """
    typer.echo(f"error: {message}", err=True)
    raise typer.Exit(code=1)


def say(console: "Console", text: str) -> None:
    """
    Print one plain line: no markup, no wrapping.

    :param Console console: Where output goes.
    :param str text: The line.
    :returns: Nothing.
    :rtype: None
    """
    console.print(text, markup=False, highlight=False, soft_wrap=True)


def stdin_is_tty() -> bool:
    """
    Tell whether standard input is a terminal.

    :returns: True when somebody can answer a question.
    :rtype: bool
    """
    return sys.stdin.isatty()


def ask_user(question: str) -> bool:
    """
    Ask a yes/no question on the terminal; the default is no.

    :param str question: The question, without the `[y/N]` hint.
    :returns: True when the user answered yes.
    :rtype: bool
    """
    return typer.confirm(question, default=False)


def fail(error: Exception) -> NoReturn:
    """
    Print a short message on standard error and exit with code 1.

    :param Exception error: The domain error to report.
    :returns: Never.
    :rtype: NoReturn
    :raises typer.Exit: Always, with code 1.
    """
    message = str(error)
    if isinstance(error, ProviderUnavailable):
        hint = "Hint: run `crisol doctor` to check the server."
        message = f"{message}\n{hint}"
    exit_with_error(message)


def require_route_policy(
    policy: RoutePolicy | None, settings: Settings, complaint: str
) -> RoutePolicy:
    """
    Return the routing policy, or fail when the models file has none.

    :param RoutePolicy | None policy: What `build_route_policy` returned.
    :param Settings settings: Supplies the models file.
    :param str complaint: The message; `{models_file}` stands for the
        path of the models file.
    :returns: The policy.
    :rtype: RoutePolicy
    :raises ConfigError: With the complaint when there is no policy.
    """
    if policy is None:
        raise ConfigError(complaint.format(models_file=settings.models_file))
    return policy


def summarize_help(app: typer.Typer) -> None:
    """
    Make `--help` show only the summary of each command docstring.

    A command without an explicit `help=` would print its whole reST
    docstring, field lists included. This sets the help to the first
    paragraph, for the app, its commands and its sub-apps.

    :param typer.Typer app: The app to update in place.
    :returns: Nothing.
    :rtype: None
    """
    for command in app.registered_commands:
        if command.help is None and command.callback is not None:
            command.help = docstring_summary(command.callback)
    for group in app.registered_groups:
        if group.typer_instance is not None:
            summarize_help(group.typer_instance)


def docstring_summary(function: Callable[..., object]) -> str | None:
    """
    Return the first paragraph of a function docstring.

    :param Callable[..., object] function: The function to read.
    :returns: The paragraph with its lines joined, or None without one.
    :rtype: str | None
    """
    doc = inspect.getdoc(function)
    if not doc:
        return None
    paragraph = doc.split("\n\n")[0]
    return " ".join(paragraph.split())
