"""Tests for the helpers the tune tools share.

The file is ordered functions, then tests.
"""

from pathlib import Path

import pytest

from crisol.application.model_edit import ModelEditError
from crisol.application.tuning import tune_parts
from crisol.application.tuning.tune_parts import remove_scratch
from crisol.config.settings import ConfigError
from tests.unit.application.tuning.runner_support import make_rig


def test_remove_scratch_asks_for_the_model_of_the_experiment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    Clean the scratch preset of the experiment's model with its tools.

    :param Path tmp_path: The results folder.
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None. A pass means one call with the edit tools and the model.
    :rtype: None
    """
    rig = make_rig(tmp_path)
    calls: list[tuple[object, str]] = []

    def record(tools: object, model: str) -> bool:
        calls.append((tools, model))
        return True

    monkeypatch.setattr(tune_parts, "clean_scratch", record)
    remove_scratch(rig.deps)
    assert calls == [(rig.deps.edit, rig.deps.experiment.model)]


@pytest.mark.parametrize(
    "error",
    [ModelEditError("busy"), ConfigError("bad"), OSError("disk")],
)
def test_remove_scratch_never_raises(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, error: Exception
) -> None:
    """
    Leave a preset that cannot be removed and return quietly.

    :param Path tmp_path: The results folder.
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Exception error: What the removal raises.
    :returns: None. A pass means the call returns without raising.
    :rtype: None
    """
    rig = make_rig(tmp_path)

    def fail(tools: object, model: str) -> bool:
        del tools, model
        raise error

    monkeypatch.setattr(tune_parts, "clean_scratch", fail)
    remove_scratch(rig.deps)
