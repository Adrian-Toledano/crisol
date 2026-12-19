"""Check a candidate llama-swap config with the real binary before use.

llama-swap only logs a warning for an invalid new file and keeps the old
one (ADR-0024), so Crisol runs `llama-swap -config /dev/stdin -validate`
inside the running container first. The candidate goes on stdin because the
container mounts the single file `llama-swap.yaml`, so a temp file beside
it is not visible there. `-validate` ignores unknown YAML keys; that check
is separate.

The file is ordered constants, classes, then functions.
"""

import contextlib
import subprocess
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from crisol.infrastructure.exec_result import ExecResult
from crisol.infrastructure.files.atomic_write import (
    has_content,
    replace_with,
    write_temp,
)

VALIDATE_ARGS = ("llama-swap", "-config", "/dev/stdin", "-validate")


class Validation(StrEnum):
    """
    What the validator could say about a candidate.

    :cvar VALID: llama-swap accepted it.
    :cvar NOT_VALIDATED: No running container, so nothing was checked.
    """

    VALID = "valid"
    NOT_VALIDATED = "not validated"


class ConfigInvalid(Exception):
    """
    The candidate was rejected, or an unchecked write was not allowed.
    """


@dataclass(frozen=True, slots=True)
class ContainerTarget:
    """
    How to find and enter the llama-swap container.

    :ivar tuple[str, ...] probe: A command that prints an id on stdout
        only while the container runs.
    :ivar tuple[str, ...] exec_prefix: The command that runs a program
        inside it with stdin attached.
    """

    probe: tuple[str, ...]
    exec_prefix: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class WriteOutcome:
    """
    What `write_validated` did.

    :ivar bool written: True when the live file was replaced.
    :ivar Validation | None validation: The check result, or None when
        the content was unchanged and nothing ran.
    """

    written: bool
    validation: Validation | None


ExecRunner = Callable[[Sequence[str], str], ExecResult]


def compose_target(compose_file: Path, service: str) -> ContainerTarget:
    """
    Address the container through Docker Compose.

    Compose derives the container name from its project and service, so no
    name is written here.

    :param Path compose_file: The Compose file.
    :param str service: The llama-swap service name.
    :returns: The probe and exec commands.
    :rtype: ContainerTarget
    """
    base = ("docker", "compose", "-f", str(compose_file))
    return ContainerTarget(
        probe=(*base, "ps", "--status", "running", "-q", service),
        exec_prefix=(*base, "exec", "-T", service),
    )


def write_validated(
    live: Path,
    text: str,
    target: ContainerTarget,
    run: ExecRunner,
    allow_unvalidated: bool = True,
) -> WriteOutcome:
    """
    Replace `live` with `text` only if unchanged-check and validation pass.

    :param Path live: The config file in use.
    :param str text: The candidate content.
    :param ContainerTarget target: The container to validate in.
    :param ExecRunner run: Runs a command with stdin.
    :param bool allow_unvalidated: Write even when no container could
        check it (the outcome then says NOT_VALIDATED).
    :returns: Whether it wrote, and the validation result.
    :rtype: WriteOutcome
    :raises ConfigInvalid: When llama-swap rejects the candidate, or it
        could not be checked and `allow_unvalidated` is False. The live
        file is untouched and no temp file remains.
    :raises OSError: When the temp write or the replace fails.
    """
    data = text.encode("utf-8")
    if has_content(live, data):
        return WriteOutcome(False, None)
    temp = write_temp(live, data)
    try:
        validation = validate_candidate(text, target, run)
        if validation is Validation.NOT_VALIDATED and not allow_unvalidated:
            raise ConfigInvalid("config not validated: no running container")
    except BaseException:
        with contextlib.suppress(OSError):
            temp.unlink(missing_ok=True)
        raise
    replace_with(temp, live)
    return WriteOutcome(True, validation)


def validate_candidate(
    text: str, target: ContainerTarget, run: ExecRunner
) -> Validation:
    """
    Run `llama-swap -validate` on the text inside the running container.

    :param str text: The candidate YAML.
    :param ContainerTarget target: The container to validate in.
    :param ExecRunner run: Runs a command with stdin.
    :returns: VALID, or NOT_VALIDATED when docker is missing, the probe
        times out or no container runs.
    :rtype: Validation
    :raises ConfigInvalid: With llama-swap's message when it rejects text,
        or when the validate command itself times out (a hung check is
        not trusted as a pass).
    """
    try:
        if not container_running(target, run):
            return Validation.NOT_VALIDATED
        result = run_validate(text, target, run)
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return Validation.NOT_VALIDATED
    if result.returncode != 0:
        raise ConfigInvalid(result.output.strip())
    return Validation.VALID


def run_validate(
    text: str, target: ContainerTarget, run: ExecRunner
) -> ExecResult:
    """
    Run the validate command in the container.

    :param str text: The candidate YAML, sent on stdin.
    :param ContainerTarget target: The container to validate in.
    :param ExecRunner run: Runs a command with stdin.
    :returns: The command result.
    :rtype: ExecResult
    :raises ConfigInvalid: When the command times out.
    :raises FileNotFoundError: If docker is not installed.
    """
    try:
        return run((*target.exec_prefix, *VALIDATE_ARGS), text)
    except subprocess.TimeoutExpired as error:
        raise ConfigInvalid("llama-swap -validate timed out") from error


def container_running(target: ContainerTarget, run: ExecRunner) -> bool:
    """
    Tell whether the probe found a running container.

    :param ContainerTarget target: The container to look for.
    :param ExecRunner run: Runs a command with stdin.
    :returns: True when the probe succeeded and printed an id on stdout
        (stderr is ignored: compose prints warnings there).
    :rtype: bool
    :raises FileNotFoundError: If docker is not installed.
    :raises subprocess.TimeoutExpired: If the probe hangs.
    """
    result = run(target.probe, "")
    return result.returncode == 0 and bool(result.stdout.strip())
