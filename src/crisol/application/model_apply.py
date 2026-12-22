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
from enum import Enum
from pathlib import Path

from crisol.application.model_edit import (
    ConfigWrite,
    EditTools,
    ModelEditError,
    config_line,
    generate_checked,
    migration_note,
    reload_hint,
)
from crisol.domain.errors import ProviderError


class ConfigState(Enum):
    """
    How the llama-swap config on disk compares with `models.yaml`.

    :cvar UP_TO_DATE: The text the generator writes now equals the file.
    :cvar OUT_OF_DATE: The file differs from it.
    :cvar MISSING: There is no file.
    """

    UP_TO_DATE = "up to date"
    OUT_OF_DATE = "out of date"
    MISSING = "missing"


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
    :ivar tuple[str, ...] | None loaded: The ids found loaded before the
        write, or None when the runtime was not asked or could not be.
    """

    config: ConfigWrite
    loaded: tuple[str, ...] | None = None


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
    config = generate_current(tools)
    if tools.read_config() == config:
        return ApplyReport(ConfigWrite(False, False))
    loaded = None if assume_yes else agree_to_unload(tools, confirm)
    return ApplyReport(tools.edit.write_config(config), loaded)


def generate_current(tools: ApplyTools) -> str:
    """
    Generate the config text that `models.yaml` leads to now.

    :param ApplyTools tools: Supplies the edit tools.
    :returns: The config text.
    :rtype: str
    :raises ModelEditError: If the config cannot be generated.
    :raises ConfigError: If `models.yaml` is invalid.
    :raises OSError: If `models.yaml` cannot be read.
    """
    specs, shared = tools.edit.parse(tools.edit.read_text())
    return generate_checked(specs, shared, tools.edit.backend)


def agree_to_unload(
    tools: ApplyTools, confirm: Callable[[str], bool]
) -> tuple[str, ...] | None:
    """
    Ask before a write that would unload a running model.

    :param ApplyTools tools: Supplies `running_ids`.
    :param Callable[[str], bool] confirm: Asks the user a question.
    :returns: The ids found loaded (empty when none), or None when the
        runtime could not be asked. It asks nobody when none is loaded.
    :rtype: tuple[str, ...] | None
    :raises ModelEditError: If the user declines.
    """
    seen: list[str] = []
    asked = False

    def ask_runtime() -> list[str]:
        nonlocal asked
        seen.extend(tools.running_ids())
        asked = True
        return seen

    question = unload_question(ask_runtime)
    if question is not None and not confirm(question):
        raise ModelEditError("cancelled: nothing was written")
    return tuple(seen) if asked else None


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
    :returns: The text, without a trailing newline. After a write it says
        the config reloads by itself; the one-time migration note is
        always there.
    :rtype: str
    """
    lines = [config_line(report.config, config_file)]
    if report.config.written:
        lines.append(reload_hint(report.loaded != ()))
    lines.append(migration_note())
    return "\n".join(lines)


def config_state(tools: ApplyTools) -> ConfigState:
    """
    Compare the config the generator would write with the file on disk.

    It only reads: it never calls the runtime and never writes.

    :param ApplyTools tools: The work.
    :returns: The state of the file.
    :rtype: ConfigState
    :raises ModelEditError: If the config cannot be generated.
    :raises ConfigError: If `models.yaml` is invalid.
    :raises OSError: If a file cannot be read.
    """
    current = tools.read_config()
    if current is None:
        return ConfigState.MISSING
    if current == generate_current(tools):
        return ConfigState.UP_TO_DATE
    return ConfigState.OUT_OF_DATE


def render_config_state(state: ConfigState, config_file: Path) -> str | None:
    """
    Word the state for `model list`.

    :param ConfigState state: The state.
    :param Path config_file: The llama-swap config file.
    :returns: A line telling what to run, or None when it is up to date.
    :rtype: str | None
    """
    if state is ConfigState.OUT_OF_DATE:
        return "llama-swap config is out of date: run 'crisol model apply'"
    if state is ConfigState.MISSING:
        return (
            f"llama-swap config {config_file} is missing: run 'crisol "
            "model apply'"
        )
    return None
