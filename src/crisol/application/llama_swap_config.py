"""Generate the llama-swap config from the model registry (ADR-0024).

A pure function: specs and shared settings in, YAML text out. It writes
nothing and validates nothing; those are later steps. The output has one
entry per base model and per preset (ADR-0027), an explicit `--ctx-size`
in every `cmd`, no comments inside `cmd` and no `groups`.

The file is ordered constants, classes, then functions.
"""

from typing import Any

from crisol.application.launch_command import build_cmd, expand
from crisol.config.yaml_file import dump_block_yaml
from crisol.domain.models import ModelSpec, SharedSettings

HEADER = (
    "# Generated from config/models.yaml by Crisol: do not edit.\n"
    "# Change config/models.yaml; edits here are overwritten.\n"
)


def generate_llama_swap_config(
    specs: tuple[ModelSpec, ...], shared: SharedSettings
) -> str:
    """
    Render the llama-swap config text.

    :param tuple[ModelSpec, ...] specs: The base specs, with their presets.
    :param SharedSettings shared: The shared settings.
    :returns: The YAML text, header comment first. Same input, same text.
    :rtype: str
    :raises ValueError: If `shared.base` is missing or a model has no
        context length.
    """
    if shared.base is None:
        raise ValueError("shared.base is required to generate the config")
    document: dict[str, Any] = {}
    if shared.health_check_timeout is not None:
        document["healthCheckTimeout"] = shared.health_check_timeout
    document["macros"] = {"base": shared.base}
    document["models"] = build_models(specs, shared)
    body = dump_block_yaml(document)
    return HEADER + body


def build_models(
    specs: tuple[ModelSpec, ...], shared: SharedSettings
) -> dict[str, dict[str, Any]]:
    """
    Build the `models` mapping: each base model, then its presets.

    :param tuple[ModelSpec, ...] specs: The base specs.
    :param SharedSettings shared: The shared settings.
    :returns: Runtime id to entry, in registry order.
    :rtype: dict[str, dict[str, Any]]
    """
    models: dict[str, dict[str, Any]] = {}
    for base in specs:
        for spec in expand(base):
            models[spec.runtime_id] = build_entry(spec, shared)
    return models


def build_entry(spec: ModelSpec, shared: SharedSettings) -> dict[str, Any]:
    """
    Build one entry: `cmd`, and `ttl` when one applies.

    :param ModelSpec spec: An effective spec.
    :param SharedSettings shared: The shared settings.
    :returns: The entry mapping.
    :rtype: dict[str, Any]
    :raises ValueError: If the spec has no context length.
    """
    entry: dict[str, Any] = {"cmd": build_cmd(spec)}
    ttl = spec.effective_ttl(shared.ttl)
    if ttl is not None:
        entry["ttl"] = ttl
    return entry
