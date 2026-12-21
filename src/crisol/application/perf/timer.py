"""Time repeated runs of an action with an injected clock.

The clock is a plain callable returning seconds, so a test scripts it and
never waits.
"""

from collections.abc import Callable

from crisol.domain.perf import PerfSample


def time_runs(
    action: Callable[[], object],
    clock: Callable[[], float],
    runs: int,
    warmup: int,
) -> tuple[PerfSample, ...]:
    """
    Run the action `warmup` times unmeasured, then time `runs` runs.

    :param Callable[[], object] action: The work to time.
    :param Callable[[], float] clock: Returns the current time in seconds,
        never going back.
    :param int runs: How many measured runs, 1 or greater.
    :param int warmup: How many runs to discard first, zero or greater.
    :returns: One sample per measured run, in order.
    :rtype: tuple[PerfSample, ...]
    :raises ValueError: If a count is invalid or the clock goes back.
    """
    if runs < 1:
        raise ValueError("runs must be at least 1")
    if warmup < 0:
        raise ValueError("warmup must be zero or greater")
    for _ in range(warmup):
        action()
    return tuple(time_once(action, clock) for _ in range(runs))


def time_once(
    action: Callable[[], object], clock: Callable[[], float]
) -> PerfSample:
    """
    Time one run of the action.

    :param Callable[[], object] action: The work to time.
    :param Callable[[], float] clock: Returns the current time in seconds.
    :returns: A sample with the elapsed seconds.
    :rtype: PerfSample
    :raises ValueError: If the clock went back during the run.
    """
    start = clock()
    action()
    elapsed = clock() - start
    if elapsed < 0:
        raise ValueError("clock went back during a run")
    return PerfSample(seconds=elapsed)
