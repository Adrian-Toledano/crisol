"""Pieces `bench` and `bench eval` share: model names and run notices.

Names are resolved to llama-swap ids (with `--presets` expansion and the
`model:preset` check), a real provider over a fake runtime is warned about,
and a domain error becomes one short line on standard error.

The file is ordered functions only.
"""

from collections.abc import Sequence
from typing import NoReturn

import typer
from rich.console import Console

from crisol.application.model_names import resolve_runtime_id
from crisol.config.settings import Settings
from crisol.domain.errors import ModelNotFound, ProviderUnavailable
from crisol.domain.models import PRESET_SEPARATOR
from crisol.domain.ports import ModelRegistry
from crisol.entrypoints.cli.common import exit_with_error


def resolve_model_ids(
    registry: ModelRegistry, names: Sequence[str], presets: bool
) -> tuple[str, ...]:
    """
    Turn the names into the runtime ids to bench, checking all of them.

    :param ModelRegistry registry: The model catalog.
    :param Sequence[str] names: Aliases or ids, in the order given.
    :param bool presets: Whether to add each base's presets after it.
        A name that already has a preset is not expanded.
    :returns: The ids without repeats, in first-seen order.
    :rtype: tuple[str, ...]
    :raises ModelNotFound: If a name with a preset is unknown.
    """
    ids: list[str] = []
    for name in names:
        model_id = resolve_model_id(registry, name)
        ids.append(model_id)
        if presets and PRESET_SEPARATOR not in name:
            ids.extend(expand_presets(registry, model_id))
    return tuple(dict.fromkeys(ids))


def expand_presets(registry: ModelRegistry, model_id: str) -> list[str]:
    """
    List the preset ids of a base model, warning when there are none.

    :param ModelRegistry registry: The model catalog.
    :param str model_id: The runtime id of the base model.
    :returns: The preset ids, possibly empty.
    :rtype: list[str]
    """
    found = preset_ids(registry, model_id)
    if not found:
        typer.echo(f"warning: no presets found for {model_id}", err=True)
    return found


def preset_ids(registry: ModelRegistry, model_id: str) -> list[str]:
    """
    List the `<base>:<preset>` ids of a base model.

    :param ModelRegistry registry: The model catalog.
    :param str model_id: The runtime id of the base model.
    :returns: The preset ids, empty when the registry does not know the
        model (a plain llama-swap id) or it has no presets.
    :rtype: list[str]
    """
    return [
        f"{spec.runtime_id}{PRESET_SEPARATOR}{preset.name}"
        for spec in registry.list()
        if spec.runtime_id == model_id
        for preset in spec.presets
    ]


def announce(
    console: Console, model_id: str, position: int, total: int
) -> None:
    """
    Print which model starts, when there is more than one.

    :param Console console: Where output goes.
    :param str model_id: The runtime id about to run.
    :param int position: Its place, starting at 1.
    :param int total: How many models will run.
    :returns: Nothing.
    :rtype: None
    """
    if total > 1:
        line = f"{model_id} ({position} of {total})"
        console.print(line, markup=False, highlight=False)


def warn_if_runtime_is_fake(settings: Settings) -> None:
    """
    Warn when a real server is measured through the fake runtime.

    The fake runtime has no launch command, gives a made-up GPU reading
    through the fake hardware and unloads nothing, so the run would look
    real and not be.

    :param Settings settings: Supplies `provider` and `runtime`.
    :returns: Nothing. Writes a line to standard error when the provider
        is real and the runtime is the fake one.
    :rtype: None
    """
    if settings.provider == "openai_compat" and settings.runtime == "fake":
        warning = (
            "warning: the provider is real but the runtime is fake, so the "
            "fingerprint is 'unknown', VRAM is not measured and models are "
            "not unloaded. Set `runtime: llamaswap` and `hardware: "
            "nvidia-smi` for a real run."
        )
        typer.echo(warning, err=True)


def resolve_model_id(registry: ModelRegistry, name: str) -> str:
    """
    Turn an alias into its runtime id, or take the name as the id.

    llama-swap ids are the keys of its file, such as `code-moe`, and the
    registry does not list them all, so an unknown plain name is used as
    given, with a warning on standard error so a typo is not silent. A
    name with a preset (`<base>:<preset>`) is checked: the base and the
    preset must exist, so a typo fails before any request. A llama-swap
    id that contains ":" is treated as a preset id too.

    :param ModelRegistry registry: The model catalog.
    :param str name: An alias or a runtime model id.
    :returns: The runtime model id.
    :rtype: str
    :raises ModelNotFound: If a name with a preset names an unknown base
        or preset; the message lists the known presets.
    """
    try:
        return resolve_runtime_id(registry, name)
    except ModelNotFound:
        if PRESET_SEPARATOR in name:
            raise
        warning = (
            f"warning: {name} is not in the registry; using it as a "
            "llama-swap model id"
        )
        typer.echo(warning, err=True)
        return name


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
