"""Pieces the CLI commands share: the provider override and errors.

The file is ordered classes, then functions.
"""

from enum import StrEnum
from typing import NoReturn

import typer

from crisol.config.settings import Settings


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
