"""Apply `models.yaml` to llama-swap (`crisol model apply`).

`add`, `set` and `remove` only edit `models.yaml`, because any write to the
llama-swap config makes llama-swap reload and unload the running model
(ADR-0024, update 2026-12-18). `run_apply` is the one place that writes the
config: it generates the text from `models.yaml`, and only when that
differs from the file on disk does it ask, if a model is running, before it
validates and writes. The file work is injected as plain functions in
`ApplyTools` and the question as a callable, so this module never touches
the disk, the network or the terminal.

The file is ordered classes, then functions.
"""

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from crisol.application.model_edit import (
    ConfigWrite,
    EditTools,
    ModelEditError,
    config_line,
    generate_checked,
    recreate_hint,
)
from crisol.domain.errors import ProviderError


@dataclass(frozen=True, slots=True)
class ApplyTools:
    """
    The work `run_apply` needs, as plain functions.

    :ivar EditTools edit: Reads and parses `models.yaml`, and validates and
        writes the generated config.
    :ivar Callable[[], str | None] read_config: The llama-swap config text
        on disk, or None when the file is missing.
    :ivar Callable[[], list[str]] running_ids: The ids loaded in the
        runtime. It raises `ProviderError` when the runtime cannot be
        asked.
    """

    edit: EditTools
    read_config: Callable[[], str | None]
    running_ids: Callable[[], list[str]]


@dataclass(frozen=True, slots=True)
class ApplyReport:
    """
    The outcome of an apply.

    :ivar ConfigWrite config: What happened to the llama-swap config.
    """

    config: ConfigWrite


def run_apply(
    tools: ApplyTools,
    confirm: Callable[[str], bool],
    assume_yes: bool,
) -> ApplyReport:
    """
    Generate the config from `models.yaml` and write it if it changed.

    :param ApplyTools tools: The work.
    :param Callable[[str], bool] confirm: Asks the user a yes/no question.
    :param bool assume_yes: True for `--yes`: never ask, and do not call
        the runtime.
    :returns: What was done.
    :rtype: ApplyReport
    :raises ModelEditError: If the config cannot be generated, the user
        declines, or llama-swap rejects the config.
    :raises ConfigError: If `models.yaml` is invalid.
    :raises OSError: If a file cannot be read or written.
    """
    specs, shared = tools.edit.parse(tools.edit.read_text())
    config = generate_checked(specs, shared)
    if tools.read_config() == config:
        return ApplyReport(ConfigWrite(False, False))
    if not assume_yes:
        agree_to_unload(tools, confirm)
    return ApplyReport(tools.edit.write_config(config))


def agree_to_unload(tools: ApplyTools, confirm: Callable[[str], bool]) -> None:
    """
    Ask before a write that would unload a running model.

    :param ApplyTools tools: Supplies `running_ids`.
    :param Callable[[str], bool] confirm: Asks the user a question.
    :returns: Nothing. It returns at once when no model is running.
    :rtype: None
    :raises ModelEditError: If the user declines.
    """
    question = unload_question(tools.running_ids)
    if question is not None and not confirm(question):
        raise ModelEditError("cancelled: nothing was written")


def unload_question(running_ids: Callable[[], list[str]]) -> str | None:
    """
    Word the question, or None when nothing is running.

    :param Callable[[], list[str]] running_ids: The loaded ids.
    :returns: The question without its `[y/N]` hint; a different one when
        the runtime cannot be asked; None when no model is loaded.
    :rtype: str | None
    """
    try:
        loaded = running_ids()
    except ProviderError as error:
        return (
            f"could not check which model is loaded ({error}); writing "
            "the config may unload it; continue?"
        )
    if not loaded:
        return None
    return f"this unloads {', '.join(loaded)}; continue?"


def render_apply_report(report: ApplyReport, config_file: Path) -> str:
    """
    Describe the outcome for the terminal.

    :param ApplyReport report: The outcome.
    :param Path config_file: The llama-swap config file.
    :returns: The text, without a trailing newline. The recreate hint is
        there only when the config was written; it goes away when the
        Compose file mounts the config directory (plan commit 71).
    :rtype: str
    """
    lines = [config_line(report.config, config_file)]
    if report.config.written:
        lines.append(recreate_hint(config_file))
    return "\n".join(lines)
