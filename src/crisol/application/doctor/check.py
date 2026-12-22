"""The doctor's Check framework (plan section 7).

A check inspects one thing and returns a `CheckResult`. `run_checks` runs
many and never lets one broken check stop the others.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol


class Status(StrEnum):
    """
    How a check turned out.

    :ivar PASS: Nothing to do.
    :ivar WARN: Works, but worth fixing.
    :ivar FAIL: Broken. The doctor exits non-zero.
    """

    PASS = "pass"
    WARN = "warn"
    FAIL = "fail"


@dataclass(frozen=True, slots=True)
class CheckResult:
    """
    The outcome of one check.

    :ivar Status status: How it turned out.
    :ivar str message: What was found, in one line.
    :ivar str | None fix_hint: What to do about it, or None when there is
        nothing to do.
    """

    status: Status
    message: str
    fix_hint: str | None


# What a check reports when the container wires no real adapter for it.
FAKE_SKIPPED = CheckResult(Status.WARN, "skipped: fake runtime", None)
# What a check reports when it needs the server and the server is down.
SERVER_SKIPPED = CheckResult(
    Status.WARN, "skipped: server not reachable", None
)
# The command that starts the runtime, shown as a fix hint.
COMPOSE_UP_HINT = "docker compose -f deploy/runtime/compose.yaml up -d"


class Check(Protocol):
    """
    One doctor check. Since: 0.2.

    Invariants:

    - `name` is a short, stable label shown to the user.
    - `run()` is read-only and does not change the machine or the engine,
      except the deep probes of `doctor --deep`: they load models, and the
      preset probe can swap the resident model.
    - `run()` should return a FAIL result for expected failures. If it
      raises anyway, `run_checks` turns the error into a FAIL.
    - A check receives only the ports it needs, never the container.

    :ivar str name: The label of the check.
    """

    name: str

    def run(self) -> CheckResult:
        """
        Inspect one thing.

        :returns: What was found.
        :rtype: CheckResult
        """
        ...


def run_checks(checks: Sequence[Check]) -> tuple[CheckResult, ...]:
    """
    Run every check, in order.

    :param Sequence[Check] checks: The checks to run.
    :returns: One result per check, in the same order.
    :rtype: tuple[CheckResult, ...]
    """
    return tuple(_run_safely(check) for check in checks)


def _run_safely(check: Check) -> CheckResult:
    """
    Run one check, turning an exception into a FAIL result.

    :param Check check: The check to run.
    :returns: Its result, or a FAIL naming the check and the exception type.
    :rtype: CheckResult
    """
    try:
        return check.run()
    except Exception as error:
        message = f"{check.name} crashed: {type(error).__name__}"
        return CheckResult(Status.FAIL, message, None)


def exit_code(results: Sequence[CheckResult]) -> int:
    """
    Compute the doctor's exit code.

    :param Sequence[CheckResult] results: The results of a run.
    :returns: 0 when no result is a FAIL, 1 otherwise.
    :rtype: int
    """
    failed = any(result.status is Status.FAIL for result in results)
    return 1 if failed else 0
