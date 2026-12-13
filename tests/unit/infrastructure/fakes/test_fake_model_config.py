"""Tests for FakeModelConfigSource, the in-memory config stand-in.

The contract suite (tests/contracts) checks that it obeys the
ModelConfigSource port. These tests cover what is specific to the fake.

The file is ordered tests only.
"""

import pytest

import crisol.infrastructure.fakes
from crisol.domain.errors import ModelConfigError
from crisol.domain.models import ConfiguredModel
from crisol.infrastructure.fakes.model_config import FakeModelConfigSource


def test_fake_rejects_duplicate_ids() -> None:
    """
    The constructor enforces "ids are unique".

    :returns: Nothing. Passes when ValueError is raised.
    :rtype: None
    """
    twice = (ConfiguredModel("a", None), ConfiguredModel("a", None))
    with pytest.raises(ValueError, match="unique"):
        FakeModelConfigSource(twice)


def test_fake_returns_a_copy_of_its_models() -> None:
    """
    Changing the returned list does not change the fake.

    :returns: Nothing. Passes when a second call still has the model.
    :rtype: None
    """
    source = FakeModelConfigSource([ConfiguredModel("a", None)])
    source.models().clear()
    assert [model.id for model in source.models()] == ["a"]


def test_fake_keeps_the_cmd_of_each_model() -> None:
    """
    A model's launch command goes through the fake unchanged.

    :returns: Nothing. Passes when models() returns the same cmd.
    :rtype: None
    """
    model = ConfiguredModel("a", None, "llama-server --ctx-size 8")
    assert FakeModelConfigSource([model]).models()[0].cmd == model.cmd


def test_unreadable_fake_raises_a_config_error() -> None:
    """
    A fake playing a missing source fails like a real one.

    :returns: Nothing. Passes when models() raises ModelConfigError.
    :rtype: None
    """
    with pytest.raises(ModelConfigError):
        FakeModelConfigSource(readable=False).models()


def test_fakes_package_exports_the_fake() -> None:
    """
    The fakes package re-exports the config fake.

    :returns: Nothing. Passes when the name is in `__all__` and importable.
    :rtype: None
    """
    name = "FakeModelConfigSource"
    assert name in crisol.infrastructure.fakes.__all__
    assert hasattr(crisol.infrastructure.fakes, name)
