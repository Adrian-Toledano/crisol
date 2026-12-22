"""`crisol tune apply`: write the preset a passing confirmation backs.

The command is a plain function over a `TuneTools` bundle; the tune group
(integration) registers it. It shows the preset and its evidence, asks,
and refuses without a passing confirmation (the preview tool raises). It
never overwrites an existing preset (the apply tool refuses).

The file is ordered constants, then functions.
"""

from pathlib import Path

import typer

from crisol.application.tuning.tools import ApplyPreview, TuneError, TuneTools
from crisol.entrypoints.cli.common import (
    ask_user,
    exit_with_error,
    stdin_is_tty,
)
from crisol.entrypoints.cli.tune_confirm import (
    AskFn,
    TerminalFn,
)


def apply_command(
    tools: TuneTools,
    file: Path,
    name: str,
    yes: bool,
    ask: AskFn | None = None,
    is_terminal: TerminalFn | None = None,
) -> None:
    """
    Show the preset and its evidence, ask, then write it.

    :param TuneTools tools: The tune tools.
    :param Path file: The experiment file.
    :param str name: The new preset name.
    :param bool yes: Skip the question.
    :param AskFn | None ask: Asks a yes/no question; None asks on the
        terminal.
    :param TerminalFn | None is_terminal: Tells whether somebody can
        answer; None looks at standard input.
    :returns: Nothing. Prints the preview and the result. A refused
        preview (no passing confirmation), an existing preset, a missing
        terminal without `--yes` or any tool problem writes a message and
        exits with code 1; declining writes nothing.
    :rtype: None
    :raises typer.Exit: With code 1 on those problems.
    """
    try:
        preview = tools.apply_preview(file, name)
        print_preview(preview)
        if not agreed(yes, ask or ask_user, is_terminal):
            return
        result = tools.apply(file, name)
    except TuneError as error:
        exit_with_error(str(error))
    typer.echo(f"wrote the preset {result.preset_id}")
    typer.echo(f"evidence recorded in {result.applied_csv}")
    typer.echo("run `crisol model apply` to make it available")


def print_preview(preview: ApplyPreview) -> None:
    """
    Print the preset, its settings and the evidence behind it.

    :param ApplyPreview preview: What would be written.
    :returns: Nothing. Prints the lines.
    :rtype: None
    """
    setting = preview.setting
    typer.echo(f"preset {preview.preset_id} would carry:")
    for flag in setting.flags:
        typer.echo(f"  flag: {flag}")
    if setting.context_length is not None:
        typer.echo(f"  context length: {setting.context_length}")
    typer.echo("evidence:")
    for line in preview.evidence:
        typer.echo(f"  {line}")


def agreed(yes: bool, ask: AskFn, is_terminal: TerminalFn | None) -> bool:
    """
    Ask before writing, unless `--yes` was given.

    :param bool yes: Skip the question.
    :param AskFn ask: Asks a yes/no question.
    :param TerminalFn | None is_terminal: Tells whether somebody can
        answer; None looks at standard input.
    :returns: True to go on; False when the user declined, after saying
        nothing was written.
    :rtype: bool
    :raises typer.Exit: With code 1 when a question is needed but there is
        no terminal.
    """
    if yes:
        return True
    check = is_terminal or stdin_is_tty
    if not check():
        exit_with_error(
            "this would ask before writing the preset, but there is no "
            "terminal; add --yes to write it anyway."
        )
    if ask("Write this preset?"):
        return True
    typer.echo("nothing was written")
    return False
