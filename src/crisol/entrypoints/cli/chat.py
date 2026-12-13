"""`crisol chat`: talk to a model from the terminal.

With a prompt argument it answers once. Without one it reads lines from the
user until end of input or an exit word, keeping the conversation.

The file is ordered constants, classes, then functions.
"""

from enum import StrEnum
from typing import Annotated

import typer
from rich.console import Console

from crisol.application.chat_session import ChatSession
from crisol.bootstrap import build_container
from crisol.config.settings import ConfigError, Settings, load_settings
from crisol.domain.chat import ChatChunk, Timings, Usage
from crisol.domain.errors import (
    NoModelForRole,
    ProviderError,
    ProviderUnavailable,
)

EXIT_WORDS = frozenset({"exit", "quit", ":q"})
PROMPT_MARK = "> "
DOCTOR_HINT = "Hint: run `crisol doctor` to check the server."
CHAT_HELP = "Chat with a model. Without a prompt, start a conversation."


class ProviderChoice(StrEnum):
    """
    The values `--provider` accepts, as in `Settings.provider`.
    """

    FAKE = "fake"
    OPENAI_COMPAT = "openai_compat"


def chat_command(
    prompt: Annotated[
        str | None,
        typer.Argument(help="Ask once and exit. Omit to converse."),
    ] = None,
    model: Annotated[
        str | None,
        typer.Option("--model", "-m", help="Registry alias of the model."),
    ] = None,
    provider: Annotated[
        ProviderChoice | None,
        typer.Option(help="Provider for this run, instead of the settings."),
    ] = None,
) -> None:
    """
    Run the chat command, turning domain errors into a short message.

    :param str | None prompt: One-shot prompt, or None for a conversation.
    :param str | None model: Model alias, or None for the chat default.
    :param ProviderChoice | None provider: Provider override, or None.
    :returns: Nothing. Writes the reply to standard output; on a domain error
        writes a message to standard error and exits with code 1.
    :rtype: None
    :raises typer.Exit: With code 1 when a domain error happens.
    """
    try:
        session = open_session(provider)
        converse(session, Console(), prompt, model)
    except (ProviderError, NoModelForRole, ConfigError) as error:
        fail(error)


def open_session(provider: ProviderChoice | None) -> ChatSession:
    """
    Load the settings, apply the override and build the session.

    :param ProviderChoice | None provider: Provider override, or None.
    :returns: An empty session over the wired provider and registry.
    :rtype: ChatSession
    :raises ConfigError: If the settings are invalid.
    """
    settings = apply_provider(load_settings(), provider)
    container = build_container(settings)
    return ChatSession(container.provider, container.registry)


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


def converse(
    session: ChatSession,
    console: Console,
    prompt: str | None,
    alias: str | None,
) -> None:
    """
    Answer one prompt, or loop over the user's lines.

    :param ChatSession session: The conversation.
    :param Console console: Where output goes.
    :param str | None prompt: One-shot prompt, or None to loop.
    :param str | None alias: Model alias, or None for the default.
    :returns: Nothing.
    :rtype: None
    :raises ProviderError: If the provider fails.
    :raises NoModelForRole: If there is no default chat model.
    """
    if prompt is not None:
        show_reply(session, console, prompt, alias)
        return
    while (line := read_line()) is not None:
        show_reply(session, console, line, alias)


def read_line() -> str | None:
    """
    Read the next non-blank line from the user.

    :returns: The line without surrounding spaces, or None at end of input
        or when the user types an exit word.
    :rtype: str | None
    """
    while True:
        try:
            line = input(PROMPT_MARK).strip()
        except EOFError:
            return None
        if line.lower() in EXIT_WORDS:
            return None
        if line:
            return line


def show_reply(
    session: ChatSession, console: Console, text: str, alias: str | None
) -> None:
    """
    Stream one reply to the console, then its footer.

    :param ChatSession session: The conversation.
    :param Console console: Where output goes.
    :param str text: What the user said.
    :param str | None alias: Model alias, or None for the default.
    :returns: Nothing.
    :rtype: None
    :raises ProviderError: If the provider fails.
    :raises NoModelForRole: If there is no default chat model.
    """
    final: ChatChunk | None = None
    for chunk in session.stream(text, alias):
        console.print(chunk.delta, end="", markup=False, highlight=False)
        final = chunk
    console.print()
    if final is not None:
        show_footer(console, final)


def show_footer(console: Console, final: ChatChunk) -> None:
    """
    Print the dim footer of the last chunk, if it has figures.

    :param Console console: Where output goes.
    :param ChatChunk final: The last chunk of the reply.
    :returns: Nothing.
    :rtype: None
    """
    footer = format_footer(final.usage, final.timings)
    if footer is not None:
        console.print(footer, style="dim", markup=False, highlight=False)


def format_footer(usage: Usage | None, timings: Timings | None) -> str | None:
    """
    Describe usage and timings on one line, leaving out missing values.

    :param Usage | None usage: Token counts, if reported.
    :param Timings | None timings: Speeds, if reported.
    :returns: Text such as "7 prompt + 3 completion tokens | 42.5 tok/s |
        0.25 s to first token", or None when nothing is known.
    :rtype: str | None
    """
    parts = [*usage_parts(usage), *timing_parts(timings)]
    return " | ".join(parts) if parts else None


def usage_parts(usage: Usage | None) -> list[str]:
    """
    Describe the token counts.

    :param Usage | None usage: Token counts, if reported.
    :returns: One text, or an empty list.
    :rtype: list[str]
    """
    if usage is None:
        return []
    return [
        f"{usage.prompt_tokens} prompt + "
        f"{usage.completion_tokens} completion tokens"
    ]


def timing_parts(timings: Timings | None) -> list[str]:
    """
    Describe the speeds that are known.

    :param Timings | None timings: Speeds, if reported.
    :returns: A text per known value, possibly none.
    :rtype: list[str]
    """
    if timings is None:
        return []
    parts = []
    if timings.gen_tps is not None:
        parts.append(f"{timings.gen_tps:.1f} tok/s")
    if timings.ttft is not None:
        seconds = timings.ttft.total_seconds()
        parts.append(f"{seconds:.2f} s to first token")
    return parts


def fail(error: Exception) -> None:
    """
    Print a short message on standard error and exit with code 1.

    :param Exception error: The domain error to report.
    :returns: Nothing.
    :rtype: None
    :raises typer.Exit: Always, with code 1.
    """
    message = f"error: {error}"
    if isinstance(error, ProviderUnavailable):
        message = f"{message}\n{DOCTOR_HINT}"
    typer.echo(message, err=True)
    raise typer.Exit(code=1)
