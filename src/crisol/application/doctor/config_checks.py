"""Doctor check about the generated llama-swap config.

llama-swap passes a `cmd` block to a shell, so a line starting with `#`
inside it can end up in the command. The check reads the config file and
looks at the text values of `models.*.cmd` and `macros.*`.

The file is ordered constants, classes, then functions.
"""

from pathlib import Path
from typing import Any

from crisol.application.doctor.check import CheckResult, Status
from crisol.domain.errors import ConfigError
from crisol.yaml_file import read_yaml_file

COMMENT_HINT = (
    "Remove the `#` line from the cmd or macro in config/models.yaml, then "
    "run `crisol model apply`; llama-swap does not strip comments inside "
    "a cmd block"
)


class CmdCommentCheck:
    """
    Tells whether a `cmd` or macro block holds a line starting with `#`.

    :ivar str name: The label of the check.
    """

    name = "No # in cmd blocks"

    def __init__(self, config_file: Path) -> None:
        """
        Build the check.

        :param Path config_file: The llama-swap config file.
        :returns: Nothing.
        :rtype: None
        """
        self._config_file = config_file

    def run(self) -> CheckResult:
        """
        Scan the config's text values.

        :returns: PASS when no block has a comment line. WARN naming each
            model or macro and its key, or WARN when the file cannot be
            read or parsed.
        :rtype: CheckResult
        """
        try:
            document = read_yaml_file(self._config_file, ConfigError)
        except ConfigError as error:
            return CheckResult(Status.WARN, str(error), None)
        found = find_comment_blocks(document)
        if found:
            message = f"a # line inside: {', '.join(found)}"
            return CheckResult(Status.WARN, message, COMMENT_HINT)
        return CheckResult(Status.PASS, "no # line inside cmd blocks", None)


def find_comment_blocks(document: Any) -> list[str]:
    """
    List the blocks that hold a line starting with `#`.

    :param Any document: The parsed config.
    :returns: Labels such as `models.alpha.cmd` or `macros.base`.
    :rtype: list[str]
    """
    if not isinstance(document, dict):
        return []
    candidates = list(macro_blocks(document)) + list(model_blocks(document))
    return [label for label, text in candidates if has_comment_line(text)]


def macro_blocks(document: dict[str, Any]) -> list[tuple[str, str]]:
    """
    Pick the text macros.

    :param dict[str, Any] document: The parsed config.
    :returns: Label and text pairs.
    :rtype: list[tuple[str, str]]
    """
    macros = document.get("macros")
    if not isinstance(macros, dict):
        return []
    return [
        (f"macros.{name}", value)
        for name, value in macros.items()
        if isinstance(value, str)
    ]


def model_blocks(document: dict[str, Any]) -> list[tuple[str, str]]:
    """
    Pick the `cmd` text of every model.

    :param dict[str, Any] document: The parsed config.
    :returns: Label and text pairs.
    :rtype: list[tuple[str, str]]
    """
    models = document.get("models")
    if not isinstance(models, dict):
        return []
    blocks: list[tuple[str, str]] = []
    for name, entry in models.items():
        cmd = entry.get("cmd") if isinstance(entry, dict) else None
        if isinstance(cmd, str):
            blocks.append((f"models.{name}.cmd", cmd))
    return blocks


def has_comment_line(text: str) -> bool:
    """
    Tell whether any line starts with `#` after its spaces.

    :param str text: A block of text.
    :returns: True when such a line exists.
    :rtype: bool
    """
    return any(line.lstrip().startswith("#") for line in text.splitlines())
