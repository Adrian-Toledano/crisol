"""Tests for the timer (scripted clock, no real time).

The file is ordered constants, classes, functions, then tests.
"""

import pytest

from crisol.application.perf.timer import time_runs


class ScriptedClock:
    """
    A clock that returns the given readings in order.

    :ivar list[float] readings: What the next calls return.
    :ivar int calls: How many times the clock was read.
    """

    def __init__(self, readings: list[float]) -> None:
        """
        Store the readings.

        :param list[float] readings: Values returned in order.
        :returns: Nothing.
        :rtype: None
        """
        self.readings = readings
        self.calls = 0

    def __call__(self) -> float:
        """
        Return the next reading.

        :returns: The next scripted time.
        :rtype: float
        """
        value = self.readings[self.calls]
        self.calls += 1
        return value


class Counter:
    """
    An action that counts how many times it ran.

    :ivar int runs: Calls so far.
    """

    def __init__(self) -> None:
        """
        Start at zero.

        :returns: Nothing.
        :rtype: None
        """
        self.runs = 0

    def __call__(self) -> None:
        """
        Count one run.

        :returns: Nothing.
        :rtype: None
        """
        self.runs += 1


def test_each_run_is_the_difference_of_two_readings() -> None:
    """
    Check one sample per run, from a start and a stop reading.

    :returns: None. A pass means 0.5 and 2.0 seconds come back.
    :rtype: None
    """
    clock = ScriptedClock([10.0, 10.5, 20.0, 22.0])
    samples = time_runs(Counter(), clock, runs=2, warmup=0)
    assert [s.seconds for s in samples] == [0.5, 2.0]


def test_warmup_runs_the_action_but_is_not_returned_or_timed() -> None:
    """
    Check the warmup runs are executed, discarded and never read the clock.

    :returns: None. A pass means 3 actions ran, 1 sample came back and the
        clock was read twice.
    :rtype: None
    """
    clock = ScriptedClock([1.0, 4.0])
    action = Counter()
    samples = time_runs(action, clock, runs=1, warmup=2)
    assert (action.runs, len(samples), clock.calls) == (3, 1, 2)
    assert samples[0].seconds == 3.0


def test_samples_carry_no_memory_figures() -> None:
    """
    Check a timed sample leaves memory unmeasured.

    :returns: None. A pass means rss and vram are None.
    :rtype: None
    """
    clock = ScriptedClock([0.0, 1.0])
    sample = time_runs(Counter(), clock, runs=1, warmup=0)[0]
    assert (sample.rss_peak_mb, sample.vram_mb) == (None, None)


def test_a_clock_that_goes_back_is_refused() -> None:
    """
    Check a stop reading before the start reading raises.

    :returns: None. A pass means ValueError naming the clock.
    :rtype: None
    """
    clock = ScriptedClock([5.0, 4.0])
    with pytest.raises(ValueError, match=r"^clock went back during a run$"):
        time_runs(Counter(), clock, runs=1, warmup=0)


def test_runs_below_one_and_negative_warmup_are_refused() -> None:
    """
    Check the counts are validated before anything runs.

    :returns: None. A pass means ValueError for each bad count and no run.
    :rtype: None
    """
    action = Counter()
    clock = ScriptedClock([])
    with pytest.raises(ValueError, match=r"^runs must be at least 1$"):
        time_runs(action, clock, runs=0, warmup=0)
    with pytest.raises(ValueError, match=r"^warmup must be zero or greater$"):
        time_runs(action, clock, runs=1, warmup=-1)
    assert action.runs == 0
