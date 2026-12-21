"""Tests for the helpers shared by the bench and eval runners.

The file is ordered functions, then tests.
"""

from datetime import timedelta

import pytest

from crisol.application.runner_support import release_after, utc_now
from crisol.domain.models import RunningModel
from crisol.infrastructure.fakes import FakeRuntime


def test_the_clock_reads_in_utc() -> None:
    """
    Read the clock.

    :returns: None; a pass means the time carries a zero UTC offset.
    :rtype: None
    """
    assert utc_now().utcoffset() == timedelta(0)


def test_a_good_release_unloads_and_adds_no_note() -> None:
    """
    Release while an error propagates and the runtime works.

    :returns: None; a pass means the model is unloaded and the error has
        no notes.
    :rtype: None
    """
    runtime = FakeRuntime(["m"], [RunningModel("m", "ready", None)])
    error = RuntimeError("run failed")
    release_after(runtime, error)
    assert runtime.running() == []
    assert not getattr(error, "__notes__", [])


def test_a_failed_release_is_added_as_a_note_not_raised() -> None:
    """
    Release while an error propagates and the runtime is down.

    :returns: None; a pass means no new error comes out and the original
        one gets one note that names the release failure.
    :rtype: None
    """
    runtime = FakeRuntime(["m"], reachable=False)
    error = RuntimeError("run failed")
    release_after(runtime, error)
    notes = getattr(error, "__notes__", [])
    assert len(notes) == 1
    assert notes[0].startswith("unload_all also failed: ")
    with pytest.raises(RuntimeError):
        raise error
