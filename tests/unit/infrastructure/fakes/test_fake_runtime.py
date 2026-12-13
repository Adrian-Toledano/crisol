"""Tests for FakeRuntime, the in-memory stand-in for a model engine.

The contract suite (tests/contracts) checks that it obeys the ModelRuntime
port. These tests cover what is specific to the fake.

The file is ordered tests only.
"""

import pytest

import crisol.infrastructure.fakes
from crisol.domain.models import RunningModel
from crisol.infrastructure.fakes.runtime import FakeRuntime


def test_fake_rejects_a_running_model_that_is_not_available() -> None:
    """
    The constructor enforces "running is a subset of available".

    :returns: Nothing. Passes when ValueError names the model.
    :rtype: None
    """
    with pytest.raises(ValueError, match="ghost"):
        FakeRuntime(("a",), (RunningModel("ghost", "ready", None),))


def test_fake_unload_removes_only_that_model() -> None:
    """
    Unloading one model leaves the others running.

    :returns: Nothing. Passes when the other model is still running.
    :rtype: None
    """
    running = (
        RunningModel("a", "ready", None),
        RunningModel("b", "ready", None),
    )
    runtime = FakeRuntime(("a", "b"), running)
    runtime.unload("a")
    assert [model.id for model in runtime.running()] == ["b"]


def test_fake_is_exported_from_the_fakes_package() -> None:
    """
    The fakes package re-exports FakeRuntime.

    :returns: Nothing. Passes when the name is in `__all__`.
    :rtype: None
    """
    assert "FakeRuntime" in crisol.infrastructure.fakes.__all__
