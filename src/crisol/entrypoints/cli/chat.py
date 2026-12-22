"""`crisol chat`: talk to a model from the terminal.

With a prompt argument it answers once. Without one it reads lines from the
user until end of input or an exit word, keeping the conversation.

The file is ordered constants, classes, then functions.
"""

from dataclasses import dataclass
from typing import Annotated, NoReturn

import typer
from rich.console import Console

from crisol.application.chat_auto import ChatAutoRouter
from crisol.application.chat_session import ChatSession
from crisol.bootstrap.container import build_container
from crisol.bootstrap.models import build_route_policy
from crisol.config.settings import load_settings
from crisol.domain.chat import ChatChunk, GenerationOptions, Timings, Usage
from crisol.domain.errors import (
    ConfigError,
    NoModelForRole,
    ProviderError,
    ProviderUnavailable,
)
from crisol.domain.routing import AUTO
from crisol.entrypoints.cli.common import (
    ProviderChoice,
    apply_provider,
    exit_with_error,
    think_option,
)
from crisol.entrypoints.cli.completion import complete_model

THOUGHT_STYLE = "dim italic"


@dataclass(slots=True)
class ReplyWriter:
    """
    Prints the chunks of one reply: thinking dimmed, then the reply.

    :ivar Console console: Where output goes.
    :ivar bool thought: True once some thinking has been printed.
    :ivar str held: Newlines that ended the thinking so far. They are printed
        only if more thinking follows, so they never pile up before the
        reply.
    :ivar bool replied: True once some reply text has been printed.
    """

    console: Console
    thought: bool = False
    held: str = ""
    replied: bool = False

    def write(self, chunk: ChatChunk) -> None:
        """
        Print what the chunk carries.

        :param ChatChunk chunk: The next chunk of the reply.
        :returns: Nothing.
        :rtype: None
        """
        if chunk.reasoning:
            self._write_thought(chunk.reasoning)
        if chunk.delta:
            self._write_reply(chunk.delta)

    def finish(self) -> None:
        """
        End the last line.

        :returns: Nothing.
        :rtype: None
        """
        self.console.print()

    def _write_thought(self, text: str) -> None:
        """
        Print thinking text dim and italic, holding back its end newlines.

        :param str text: The new thinking text.
        :returns: Nothing.
        :rtype: None
        """
        body = text.rstrip("\n")
        start = len(body)
        ending = text[start:]
        self.thought = True
        if not body:
            self.held += ending
            return
        self._print_thought(self.held + body)
        self.held = ending

    def _print_thought(self, text: str) -> None:
        """
        Print text dim and italic, exactly as given.

        :param str text: The text to print.
        :returns: Nothing.
        :rtype: None
        """
        self.console.print(
            text, end="", style=THOUGHT_STYLE, markup=False, highlight=False
        )

    def _write_reply(self, text: str) -> None:
        """
        Print reply text, after a blank line if the model thought first.

        The newlines a reply starts with are dropped right after thinking, so
        they do not add to that blank line.

        :param str text: The new reply text.
        :returns: Nothing.
        :rtype: None
        """
        if self.thought and not self.replied:
            text = text.lstrip("\n")
            if not text:
                return
            self._end_thought()
        self.console.print(text, end="", markup=False, highlight=False)
        self.replied = True

    def _end_thought(self) -> None:
        """
        End the line of the thinking and leave one blank line.

        :returns: Nothing.
        :rtype: None
        """
        # `print` adds its own newline: one ends the thinking line and the
        # other is the blank line.
        blank_line = "\n"
        self.console.print(blank_line)


def chat_command(
    prompt: Annotated[
        str | None,
        typer.Argument(help="Ask once and exit. Omit to converse."),
    ] = None,
    model: Annotated[
        str | None,
        typer.Option(
            "--model",
            "-m",
            help=(
                "Model alias or id, or <id>:<preset>. `auto` picks one "
                "per turn from the `routing:` block of the models file."
            ),
            autocompletion=complete_model,
        ),
    ] = None,
    provider: Annotated[
        ProviderChoice | None,
        typer.Option(help="Provider for this run, instead of the settings."),
    ] = None,
    think: Annotated[
        bool | None,
        typer.Option(
            "--think/--no-think",
            help=(
                "--no-think turns thinking off. --think sends nothing: it "
                "cancels `think: false` from the settings."
            ),
        ),
    ] = None,
) -> None:
    """
    Run the chat command, turning domain errors into a short message.

    :param str | None prompt: One-shot prompt, or None for a conversation.
    :param str | None model: Model alias, or None for the chat default.
    :param ProviderChoice | None provider: Provider override, or None.
    :param bool | None think: True or False to override the `think` setting
        for this run, or None to keep it.
    :returns: Nothing. Writes the reply to standard output; on a domain error
        writes a message to standard error and exits with code 1.
    :rtype: None
    :raises typer.Exit: With code 1 when a domain error happens.
    """
    try:
        session = open_session(provider, think, model == AUTO)
        converse(session, Console(), prompt, model)
    except (ProviderError, NoModelForRole, ConfigError) as error:
        fail(error)


def open_session(
    provider: ProviderChoice | None, think: bool | None, auto: bool = False
) -> ChatSession:
    """
    Load the settings, apply the overrides and build the session.

    :param ProviderChoice | None provider: Provider override, or None.
    :param bool | None think: Thinking override, or None for the setting.
    :param bool auto: Whether the session routes each turn (`--model auto`).
    :returns: An empty session over the wired provider and registry.
    :rtype: ChatSession
    :raises ConfigError: If the settings are invalid, or `auto` is asked
        and the models file has no `routing:` block.
    """
    settings = apply_provider(load_settings(), provider)
    container = build_container(settings)
    chosen = settings.think if think is None else think
    options = GenerationOptions(think=think_option(chosen))
    router = None
    if auto:
        policy = build_route_policy(settings)
        if policy is None:
            raise ConfigError(
                f"--model auto needs a routing: block in "
                f"{settings.models_file}"
            )
        router = ChatAutoRouter(policy, container.runtime, container.registry)
    return ChatSession(
        container.provider, container.registry, options=options, router=router
    )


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
    prompt_mark = "> "
    exit_words = frozenset({"exit", "quit", ":q"})
    while True:
        try:
            line = input(prompt_mark).strip()
        except EOFError:
            return None
        if line.lower() in exit_words:
            return None
        if line:
            return line


def show_reply(
    session: ChatSession, console: Console, text: str, alias: str | None
) -> None:
    """
    Stream one reply to the console, then its footer.

    Thinking, if any, is printed dimmed before the reply.

    :param ChatSession session: The conversation.
    :param Console console: Where output goes.
    :param str text: What the user said.
    :param str | None alias: Model alias, or None for the default.
    :returns: Nothing.
    :rtype: None
    :raises ProviderError: If the provider fails.
    :raises NoModelForRole: If there is no default chat model.
    """
    if alias == AUTO:
        alias = show_route(session, console, text)
    writer = ReplyWriter(console)
    final: ChatChunk | None = None
    for chunk in session.stream(text, alias):
        writer.write(chunk)
        final = chunk
    writer.finish()
    if final is not None:
        show_footer(console, final)


def show_route(session: ChatSession, console: Console, text: str) -> str:
    """
    Choose the model for this turn and print the `route:` line.

    :param ChatSession session: The conversation, built with a router.
    :param Console console: Where output goes.
    :param str text: What the user said.
    :returns: The alias to send the turn to.
    :rtype: str
    """
    decision = session.route(text)
    line = f"route: {decision.model} ({decision.reason})"
    console.print(line, style="dim", markup=False, highlight=False)
    return decision.model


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
        0.25 s prompt eval", or None when nothing is known.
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

    `Timings.ttft` is llama-server's prompt processing time, not the wait
    for the first token, so it is labelled "prompt eval".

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
        parts.append(f"{seconds:.2f} s prompt eval")
    return parts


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
