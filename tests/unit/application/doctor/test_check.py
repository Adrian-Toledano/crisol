"""Tests for the doctor Check framework (plan section 7).

The file is ordered constants, classes, functions, then tests.
"""

import dataclasses

from crisol.application.doctor.check import (
    Check,
    CheckResult,
    Status,
    exit_code,
    run_checks,
)

PASS_RESULT = CheckResult(Status.PASS, "fine", None)
WARN_RESULT = CheckResult(Status.WARN, "careful", "be careful")
FAIL_RESULT = CheckResult(Status.FAIL, "broken", "fix it")


class StubCheck:
    """
    A check that returns a fixed result.

    :ivar str name: The check name.
    """

    def __init__(self, name: str, result: CheckResult) -> None:
        """
        Build the stub.

        :param str name: The check name.
        :param CheckResult result: What `run()` returns.
        :returns: Nothing.
        :rtype: None
        """
        self.name = name
        self._result = result

    def run(self) -> CheckResult:
        """
        Return the fixed result.

        :returns: The result given at construction.
        :rtype: CheckResult
        """
        return self._result


class RaisingCheck:
    """
    A check that always raises.

    :ivar str name: The check name.
    """

    def __init__(self, name: str) -> None:
        """
        Build the stub.

        :param str name: The check name.
        :returns: Nothing.
        :rtype: None
        """
        self.name = name

    def run(self) -> CheckResult:
        """
        Raise.

        :returns: Never.
        :rtype: CheckResult
        :raises KeyError: Always.
        """
        raise KeyError("secret detail")


def test_run_checks_returns_results_in_check_order() -> None:
    """
    Results come back in the order of the checks.

    :returns: None. A pass means the order is kept.
    :rtype: None
    """
    checks: list[Check] = [
        StubCheck("a", WARN_RESULT),
        StubCheck("b", PASS_RESULT),
        StubCheck("c", FAIL_RESULT),
    ]

    results = run_checks(checks)

    assert results == (WARN_RESULT, PASS_RESULT, FAIL_RESULT)


def test_run_checks_with_no_checks_returns_nothing() -> None:
    """
    An empty sequence gives an empty result.

    :returns: None. A pass means the result is empty.
    :rtype: None
    """
    assert run_checks([]) == ()


def test_raising_check_becomes_fail_naming_check_and_exception() -> None:
    """
    A check that raises is reported as FAIL and does not stop the run.

    :returns: None. A pass means the FAIL names the check and the
        exception type, and the next check still ran.
    :rtype: None
    """
    checks: list[Check] = [
        RaisingCheck("Broken one"),
        StubCheck("ok", PASS_RESULT),
    ]

    results = run_checks(checks)

    assert len(results) == 2
    assert results[0].status is Status.FAIL
    assert "Broken one" in results[0].message
    assert "KeyError" in results[0].message
    assert results[1] == PASS_RESULT


def test_exit_code_is_zero_when_nothing_failed() -> None:
    """
    No results at all is a success.

    :returns: None. A pass means the code is 0.
    :rtype: None
    """
    assert exit_code(()) == 0


def test_exit_code_is_zero_with_only_pass_and_warn() -> None:
    """
    Warnings do not fail the doctor.

    :returns: None. A pass means the code is 0.
    :rtype: None
    """
    assert exit_code((PASS_RESULT, WARN_RESULT)) == 0


def test_exit_code_is_one_when_any_check_failed() -> None:
    """
    One FAIL among other results fails the doctor.

    :returns: None. A pass means the code is 1.
    :rtype: None
    """
    assert exit_code((PASS_RESULT, FAIL_RESULT, WARN_RESULT)) == 1


def test_check_result_is_frozen() -> None:
    """
    A result cannot be changed after creation.

    :returns: None. A pass means assignment raises.
    :rtype: None
    """
    try:
        PASS_RESULT.message = "x"  # type: ignore[misc]
    except dataclasses.FrozenInstanceError:
        return
    raise AssertionError("CheckResult is not frozen")
