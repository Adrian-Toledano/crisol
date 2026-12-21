"""The steps of `crisol runtime recover`: free a GPU that stays held.

It unloads every model, then recreates the llama-swap container, the same
command the orphaned-GPU hint prints. No port is needed: the tools receive
a plain command runner, as `UiController` does.

The file is ordered constants, classes, then functions.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from crisol.application.runtime_control import (
    RuntimeCommandError,
    unload_all,
)
from crisol.domain.ports import ModelRuntime

RECREATE_ARGS = ("up", "-d", "--force-recreate", "llama-swap")
RECREATED = "recreated the llama-swap container"
DOCKER_MISSING = (
    "docker was not found. Install Docker and the Compose plugin "
    "(see docs/runtime.md)."
)

CommandRunner = Callable[[Sequence[str]], int]
FileCheck = Callable[[Path], bool]


@dataclass(frozen=True, slots=True)
class RecoverTools:
    """
    What `runtime recover` needs.

    :ivar ModelRuntime runtime: The inference engine to unload.
    :ivar CommandRunner run: Runs an argv and returns its exit code; raises
        `FileNotFoundError` when the program is not installed.
    :ivar Path compose_file: The Compose file of the stack.
    :ivar FileCheck file_exists: True when a path is a file.
    """

    runtime: ModelRuntime
    run: CommandRunner
    compose_file: Path
    file_exists: FileCheck


def recover(tools: RecoverTools) -> str:
    """
    Unload every model, then recreate the llama-swap container.

    :param RecoverTools tools: The runtime, the runner and the file.
    :returns: One line per step done.
    :rtype: str
    :raises RuntimeCommandError: If the Compose file or docker is missing,
        or compose fails; nothing is unloaded when the file is missing.
    :raises ProviderError: If the runtime cannot be asked; the container
        is then left alone.
    """
    if not tools.file_exists(tools.compose_file):
        raise RuntimeCommandError(f"{tools.compose_file} not found.")
    unloaded = unload_all(tools.runtime)
    recreate(tools)
    return f"{unloaded}\n{RECREATED}"


def recreate(tools: RecoverTools) -> None:
    """
    Run the recreate command and check the result.

    :param RecoverTools tools: The runner and the file.
    :returns: Nothing.
    :rtype: None
    :raises RuntimeCommandError: If docker is missing or compose fails.
    """
    try:
        code = tools.run(recreate_argv(tools.compose_file))
    except FileNotFoundError as error:
        raise RuntimeCommandError(DOCKER_MISSING) from error
    if code != 0:
        raise RuntimeCommandError(
            f"docker compose failed with exit code {code}."
        )


def recreate_argv(compose_file: Path) -> tuple[str, ...]:
    """
    Give the command that recreates the llama-swap container.

    :param Path compose_file: The Compose file of the stack.
    :returns: `docker compose -f <file> up -d --force-recreate llama-swap`.
    :rtype: tuple[str, ...]
    """
    return ("docker", "compose", "-f", str(compose_file), *RECREATE_ARGS)
