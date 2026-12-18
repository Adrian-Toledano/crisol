"""Unit tests for the `docker exec` config validator and the safe write.

A fake command runner stands in for docker. The file is ordered constants,
classes, functions, then tests.
"""

import subprocess
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from crisol.infrastructure.exec_result import ExecResult
from crisol.infrastructure.llamaswap.validate import (
    ConfigInvalid,
    ContainerTarget,
    Validation,
    compose_target,
    validate_candidate,
    write_validated,
)

OLD = "old: 1\n"
NEW = "new: 2\n"
TARGET = ContainerTarget(
    probe=("probe", "box"),
    exec_prefix=("exec", "box"),
)
RUNNING = ExecResult(0, "abc123\n")
STOPPED = ExecResult(0, "")
OK = ExecResult(0, "configuration is valid\n")
BAD = ExecResult(1, "unknown macro '${NOPE}' found in x.cmd\n")


@dataclass(slots=True)
class FakeRunner:
    """
    A command runner that records calls and answers from a script.

    :ivar ExecResult probe_result: The answer to the probe argv.
    :ivar ExecResult exec_result: The answer to the validate argv.
    :ivar bool missing: Raise `FileNotFoundError` on every call.
    :ivar str | None timeout_on: Raise `TimeoutExpired` for the probe
        (`"probe"`) or the validate command (`"exec"`).
    :ivar list calls: The (argv, stdin) pairs seen.
    """

    probe_result: ExecResult = RUNNING
    exec_result: ExecResult = OK
    missing: bool = False
    timeout_on: str | None = None
    calls: list[tuple[tuple[str, ...], str]] = field(default_factory=list)

    def __call__(self, argv: Sequence[str], stdin: str) -> ExecResult:
        """
        Record the call and answer it.

        :param Sequence[str] argv: The command.
        :param str stdin: The text sent on standard input.
        :returns: The scripted result.
        :rtype: ExecResult
        :raises FileNotFoundError: When `missing` is set.
        :raises subprocess.TimeoutExpired: When `timeout_on` matches.
        """
        self.calls.append((tuple(argv), stdin))
        if self.missing:
            raise FileNotFoundError("docker")
        is_probe = tuple(argv) == TARGET.probe
        if self.timeout_on == ("probe" if is_probe else "exec"):
            raise subprocess.TimeoutExpired(tuple(argv), 60)
        if is_probe:
            return self.probe_result
        return self.exec_result


def leftovers(folder: Path) -> list[str]:
    """
    List the files in a folder.

    :param Path folder: The folder.
    :returns: The sorted names.
    :rtype: list[str]
    """
    return sorted(path.name for path in folder.iterdir())


def test_compose_target_names_the_service() -> None:
    """
    The compose target probes and execs by file and service name.

    :returns: None; a pass means both argv name the file and the service.
    :rtype: None
    """
    target = compose_target(Path("c.yaml"), "svc")
    assert target.probe == (
        "docker",
        "compose",
        "-f",
        "c.yaml",
        "ps",
        "--status",
        "running",
        "-q",
        "svc",
    )
    assert target.exec_prefix[-1] == "svc"
    assert "-T" in target.exec_prefix


def test_validate_feeds_the_candidate_on_stdin() -> None:
    """
    A running container gets the text on stdin and the real binary flags.

    :returns: None; a pass means VALID and stdin held the text.
    :rtype: None
    """
    runner = FakeRunner()
    assert validate_candidate(NEW, TARGET, runner) is Validation.VALID
    argv, stdin = runner.calls[-1]
    assert argv == (
        *TARGET.exec_prefix,
        "llama-swap",
        "-config",
        "/dev/stdin",
        "-validate",
    )
    assert stdin == NEW


def test_validate_raises_with_the_message_when_invalid() -> None:
    """
    A non-zero exit raises `ConfigInvalid` carrying llama-swap's output.

    :returns: None; a pass means the message is in the error.
    :rtype: None
    """
    runner = FakeRunner(exec_result=BAD)
    with pytest.raises(ConfigInvalid, match="unknown macro"):
        validate_candidate(NEW, TARGET, runner)


def test_validate_is_not_validated_without_docker() -> None:
    """
    A missing docker program gives NOT_VALIDATED, not an error.

    :returns: None; a pass means NOT_VALIDATED.
    :rtype: None
    """
    runner = FakeRunner(missing=True)
    result = validate_candidate(NEW, TARGET, runner)
    assert result is Validation.NOT_VALIDATED


@pytest.mark.parametrize(
    "probe", [STOPPED, ExecResult(1, "daemon down")], ids=["empty", "failed"]
)
def test_validate_is_not_validated_without_a_running_container(
    probe: ExecResult,
) -> None:
    """
    An empty or failed probe skips validation and never execs.

    :param ExecResult probe: The probe answer.
    :returns: None; a pass means NOT_VALIDATED and one call only.
    :rtype: None
    """
    runner = FakeRunner(probe_result=probe)
    assert validate_candidate(NEW, TARGET, runner) is (
        Validation.NOT_VALIDATED
    )
    assert len(runner.calls) == 1


def test_stderr_noise_without_stdout_is_not_a_running_container() -> None:
    """
    Compose warnings on stderr do not make a stopped container look up.

    :returns: None; a pass means NOT_VALIDATED and the exec never ran.
    :rtype: None
    """
    noisy = ExecResult(0, "", "warning: the variable X is not set\n")
    runner = FakeRunner(probe_result=noisy)
    assert validate_candidate(NEW, TARGET, runner) is (
        Validation.NOT_VALIDATED
    )
    assert [argv for argv, _ in runner.calls] == [TARGET.probe]


def test_probe_timeout_is_not_validated() -> None:
    """
    A probe that times out gives NOT_VALIDATED, not a raw timeout.

    :returns: None; a pass means NOT_VALIDATED and one call only.
    :rtype: None
    """
    runner = FakeRunner(timeout_on="probe")
    assert validate_candidate(NEW, TARGET, runner) is (
        Validation.NOT_VALIDATED
    )
    assert len(runner.calls) == 1


def test_exec_timeout_is_rejected_with_a_clear_message() -> None:
    """
    A validate command that hangs is not trusted: it raises ConfigInvalid.

    :returns: None; a pass means ConfigInvalid naming the timeout.
    :rtype: None
    """
    runner = FakeRunner(timeout_on="exec")
    with pytest.raises(ConfigInvalid, match="timed out"):
        validate_candidate(NEW, TARGET, runner)


def test_write_validated_replaces_a_valid_candidate(tmp_path: Path) -> None:
    """
    A valid candidate replaces the file and leaves no temp.

    :param Path tmp_path: Temporary directory.
    :returns: None; a pass means written, VALID, new text, no temp.
    :rtype: None
    """
    live = tmp_path / "llama-swap.yaml"
    live.write_text(OLD)
    outcome = write_validated(live, NEW, TARGET, FakeRunner())
    assert (outcome.written, outcome.validation) == (True, Validation.VALID)
    assert live.read_text() == NEW
    assert leftovers(tmp_path) == ["llama-swap.yaml"]


def test_write_validated_skips_everything_when_unchanged(
    tmp_path: Path,
) -> None:
    """
    Identical text runs no command and does not write.

    :param Path tmp_path: Temporary directory.
    :returns: None; a pass means not written, no validation, no calls.
    :rtype: None
    """
    live = tmp_path / "llama-swap.yaml"
    live.write_text(OLD)
    runner = FakeRunner()
    outcome = write_validated(live, OLD, TARGET, runner)
    assert (outcome.written, outcome.validation) == (False, None)
    assert runner.calls == []


def test_write_validated_keeps_the_live_file_when_invalid(
    tmp_path: Path,
) -> None:
    """
    An invalid candidate raises, keeps the live file and leaves no temp.

    :param Path tmp_path: Temporary directory.
    :returns: None; a pass means the old text and only one file remain.
    :rtype: None
    """
    live = tmp_path / "llama-swap.yaml"
    live.write_text(OLD)
    with pytest.raises(ConfigInvalid):
        write_validated(live, NEW, TARGET, FakeRunner(exec_result=BAD))
    assert live.read_text() == OLD
    assert leftovers(tmp_path) == ["llama-swap.yaml"]


def test_write_validated_writes_unvalidated_when_allowed(
    tmp_path: Path,
) -> None:
    """
    With no container the write proceeds and says NOT_VALIDATED.

    :param Path tmp_path: Temporary directory.
    :returns: None; a pass means written with NOT_VALIDATED.
    :rtype: None
    """
    live = tmp_path / "llama-swap.yaml"
    outcome = write_validated(live, NEW, TARGET, FakeRunner(missing=True))
    assert (outcome.written, outcome.validation) == (
        True,
        Validation.NOT_VALIDATED,
    )
    assert live.read_text() == NEW


def test_write_validated_refuses_unvalidated_when_forbidden(
    tmp_path: Path,
) -> None:
    """
    With `allow_unvalidated=False` and no container nothing is written.

    :param Path tmp_path: Temporary directory.
    :returns: None; a pass means `ConfigInvalid`, old file, no temp.
    :rtype: None
    """
    live = tmp_path / "llama-swap.yaml"
    live.write_text(OLD)
    with pytest.raises(ConfigInvalid, match="not validated"):
        write_validated(
            live,
            NEW,
            TARGET,
            FakeRunner(missing=True),
            allow_unvalidated=False,
        )
    assert live.read_text() == OLD
    assert leftovers(tmp_path) == ["llama-swap.yaml"]


def test_a_negative_exit_code_is_a_rejection() -> None:
    """
    A command killed by a signal (-9) did not accept the config.

    :returns: None; a pass means ConfigInvalid is raised.
    :rtype: None
    """
    runner = FakeRunner(exec_result=ExecResult(-9, "", ""))
    with pytest.raises(ConfigInvalid):
        validate_candidate(NEW, TARGET, runner)


def test_the_message_may_come_from_stderr_alone() -> None:
    """
    When llama-swap writes only to stderr, that text is in the error.

    :returns: None; a pass means the stderr text is in the message.
    :rtype: None
    """
    runner = FakeRunner(exec_result=ExecResult(1, "", "bad macro on stderr\n"))
    with pytest.raises(ConfigInvalid, match="bad macro on stderr"):
        validate_candidate(NEW, TARGET, runner)


def test_a_blank_probe_answer_is_not_a_running_container() -> None:
    """
    Whitespace on stdout is not a container id.

    :returns: None; a pass means NOT_VALIDATED and no validate command.
    :rtype: None
    """
    runner = FakeRunner(probe_result=ExecResult(0, "  \n\t\n"))
    assert validate_candidate(NEW, TARGET, runner) is Validation.NOT_VALIDATED
    assert len(runner.calls) == 1


def test_an_unexpected_error_in_the_runner_leaves_no_temp_file(
    tmp_path: Path,
) -> None:
    """
    Any exception, not only the ones the validator knows, cleans up.

    :param Path tmp_path: Temporary directory.
    :returns: None; a pass means RuntimeError propagates, the live file
        is unchanged and no temp file remains.
    :rtype: None
    """
    live = tmp_path / "llama-swap.yaml"
    live.write_text(OLD)

    def broken(_argv: Sequence[str], _stdin: str) -> ExecResult:
        raise RuntimeError("runner bug")

    with pytest.raises(RuntimeError, match="runner bug"):
        write_validated(live, NEW, TARGET, broken)
    assert live.read_text() == OLD
    assert leftovers(tmp_path) == ["llama-swap.yaml"]


def test_a_failing_cleanup_does_not_hide_the_rejection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    If the temp file cannot be removed, ConfigInvalid is still raised.

    :param Path tmp_path: Temporary directory.
    :param pytest.MonkeyPatch monkeypatch: Makes `Path.unlink` fail.
    :returns: None; a pass means ConfigInvalid, not OSError, comes out.
    :rtype: None
    """
    live = tmp_path / "llama-swap.yaml"
    live.write_text(OLD)

    def stuck(*_args: object, **_kwargs: object) -> None:
        raise OSError("cannot unlink")

    monkeypatch.setattr(Path, "unlink", stuck)
    with pytest.raises(ConfigInvalid):
        write_validated(live, NEW, TARGET, FakeRunner(exec_result=BAD))
