"""`crisol ui start|stop|open`: manage Open WebUI through Docker Compose.

Without a subcommand, `crisol ui` runs `start` and then `open`.

The Compose file is `deploy/runtime/compose.yaml`, relative to the current
directory, like every other command in the docs: run these from the root of
the checkout. Compose reads `deploy/runtime/.env` because it sits next to
the file.

The file is ordered constants, then functions.
"""

from collections.abc import Callable
from pathlib import Path

import typer

from crisol.application.ui import (
    READY_TIMEOUT_SECONDS,
    UI_URL,
    UiController,
    UiError,
)
from crisol.bootstrap import build_ui_controller, build_ui_readiness
from crisol.entrypoints.cli.common import exit_with_error

UI_HELP = (
    "Start, stop and open Open WebUI (on llama-swap). Without a command, "
    "it starts Open WebUI (if it is not running) and then opens it in the "
    "browser."
)
COMPOSE_FILE = Path("deploy/runtime/compose.yaml")

ALREADY_RUNNING = (
    "Open WebUI is already running; making sure llama-swap and Open WebUI "
    "match the Compose file."
)

WAITING = (
    f"Waiting for Open WebUI to start (up to {READY_TIMEOUT_SECONDS} s)..."
)
NOT_ANSWERING = "Open WebUI is not answering yet; opening anyway"

ui_app = typer.Typer(help=UI_HELP)


@ui_app.callback(invoke_without_command=True)
def ui_callback(ctx: typer.Context) -> None:
    """
    Run `start` then `open` when no subcommand was given.

    :param typer.Context ctx: The Typer context; a subcommand makes this
        do nothing.
    :returns: Nothing. If the start fails its error is shown and the
        browser is not opened.
    :rtype: None
    :raises typer.Exit: With code 1 when the start fails.
    """
    if ctx.invoked_subcommand is not None:
        return
    if run_start():
        open_command()


@ui_app.command(name="start")
def start_command() -> None:
    """
    Start llama-swap and Open WebUI (`docker compose up -d`).

    :returns: Nothing. Waits until Open WebUI answers, then prints the
        URL; after the timeout says it is still starting (exit code 0).
        On a problem writes a message to standard error and exits with
        code 1.
    :rtype: None
    :raises typer.Exit: With code 1 on a `UiError`.
    """
    run_start()


@ui_app.command(name="stop")
def stop_command() -> None:
    """
    Stop and remove the Open WebUI container only.

    llama-swap and the chat data volume are kept.

    :returns: Nothing. On a problem writes a message to standard error and
        exits with code 1.
    :rtype: None
    :raises typer.Exit: With code 1 on a `UiError`.
    """
    guarded(lambda controller: controller.down())
    typer.echo("Open WebUI stopped. llama-swap and your chats are kept.")


@ui_app.command(name="open")
def open_command() -> None:
    """
    Open Open WebUI in the browser and print its URL.

    It does not wait: if Open WebUI does not answer it says so and opens
    anyway.

    :returns: Nothing. Writes the URL to standard output.
    :rtype: None
    """
    if not build_ui_readiness().answering():
        typer.echo(NOT_ANSWERING)
    url = build_ui_controller(COMPOSE_FILE).open()
    typer.echo(url)


def run_start() -> bool:
    """
    Start the stack, then wait for Open WebUI and say how it went.

    :returns: True when Open WebUI answers.
    :rtype: bool
    :raises typer.Exit: With code 1 on a `UiError`.
    """
    guarded(announce_start)
    if build_ui_readiness().wait(lambda: typer.echo(WAITING)):
        typer.echo(f"Open WebUI is ready at {UI_URL}")
        return True
    typer.echo(still_starting_message())
    return False


def still_starting_message() -> str:
    """
    Say Open WebUI has not answered yet and how to check again.

    :returns: The message.
    :rtype: str
    """
    return (
        "Open WebUI is still starting. Check again with 'crisol ui open' "
        "in a minute, or 'docker compose -f "
        f"{COMPOSE_FILE} logs open-webui'"
    )


def announce_start(controller: UiController) -> None:
    """
    Run the start and say when Crisol's own Open WebUI was already
    running.

    :param UiController controller: The controller to use.
    :returns: Nothing.
    :rtype: None
    :raises UiError: As `UiController.up` does.
    """
    if controller.up():
        typer.echo(ALREADY_RUNNING)


def guarded(action: Callable[[UiController], None]) -> None:
    """
    Run an action on the controller, turning a `UiError` into an exit.

    :param Callable[[UiController], None] action: What to run.
    :returns: Nothing.
    :rtype: None
    :raises typer.Exit: With code 1 on a `UiError`.
    """
    try:
        action(build_ui_controller(COMPOSE_FILE))
    except UiError as error:
        exit_with_error(str(error))
