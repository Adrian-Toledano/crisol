"""Pure helpers for the llama-server launch command of a model.

Shared by the llama-swap config generator and the editor entries, so both
read the same command. No I/O.

The file is ordered constants, classes, then functions.
"""

from crisol.domain.models import ModelSpec, SharedSettings

BASE_MACRO = "${base}"


def expand(base: ModelSpec) -> tuple[ModelSpec, ...]:
    """
    List a base spec followed by the merged spec of each preset.

    :param ModelSpec base: A base spec.
    :returns: The base, then one effective spec per preset, in order.
    :rtype: tuple[ModelSpec, ...]
    """
    presets = tuple(base.with_preset(p.name) for p in base.presets)
    return (base, *presets)


def build_cmd(spec: ModelSpec) -> str:
    """
    Build the launch command, one argument group per line, no comments.

    :param ModelSpec spec: An effective spec.
    :returns: The macro, `--model` when a file is set, `--ctx-size`, then
        the flags, each line ending in a newline.
    :rtype: str
    :raises ValueError: If the spec has no context length.
    """
    if spec.context_length is None:
        raise ValueError(f"{spec.runtime_id}: context_length is required")
    lines = [BASE_MACRO]
    if spec.file is not None:
        lines.append(f"--model /models/{spec.file}")
    lines.append(f"--ctx-size {spec.context_length}")
    lines.extend(spec.flags)
    return "\n".join(lines) + "\n"


def effective_command(spec: ModelSpec, shared: SharedSettings) -> str:
    """
    Build the command with the shared base macro expanded.

    :param ModelSpec spec: An effective spec.
    :param SharedSettings shared: The shared settings.
    :returns: The command text; empty base when `shared.base` is None.
    :rtype: str
    :raises ValueError: If the spec has no context length.
    """
    base = shared.base or ""
    return build_cmd(spec).replace(BASE_MACRO, base)


def has_flag(command: str, flag: str) -> bool:
    """
    Tell whether a flag appears in a command as a whole word.

    :param str command: The command text.
    :param str flag: The flag, for example `--jinja`.
    :returns: True when some whitespace-separated word equals the flag.
    :rtype: bool
    """
    return flag in command.split()
