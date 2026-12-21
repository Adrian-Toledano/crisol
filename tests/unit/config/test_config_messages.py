"""Tests that pin the words of configuration errors.

The file is ordered constants, helpers, then tests.
"""

from pathlib import Path

import pytest
from pydantic import BaseModel, ValidationError

from crisol.config.experiment_file import Section, load_experiment
from crisol.config.settings import describe_validation_error
from crisol.domain.errors import ConfigError
from tests.unit.config.test_experiment_file import MINIMAL, write


class Inner(BaseModel):
    """
    A nested model for the error text.

    :ivar int count: A whole number.
    """

    count: int


class Outer(BaseModel):
    """
    A model with a nested field and a plain one.

    :ivar Inner inner: The nested model.
    :ivar int plain: A whole number.
    """

    inner: Inner
    plain: int


def test_a_validation_error_names_each_field_path_on_its_own_line() -> None:
    """
    Two problems become two lines, and a nested field is joined by dots.

    :returns: None when the text is exactly the two expected lines.
    :rtype: None
    """
    with pytest.raises(ValidationError) as caught:
        Outer.model_validate({"inner": {"count": "x"}, "plain": "y"})
    lines = describe_validation_error(caught.value).split("\n")
    assert [line.split(":")[0] for line in lines] == [
        "inner.count",
        "plain",
    ]


def test_an_unknown_enum_value_lists_the_allowed_ones(
    tmp_path: Path,
) -> None:
    """
    A bad `type` names its place and every allowed value.

    :param Path tmp_path: A temporary directory.
    :returns: None when the message holds the place and the members.
    :rtype: None
    """
    text = MINIMAL.replace("{type: full}", "{type: bogus}")
    with pytest.raises(ConfigError) as caught:
        load_experiment(write(tmp_path, text))
    assert str(caught.value).endswith(
        "design.type: must be one of ('full', 'fraction')"
    )


def test_an_invalid_yaml_file_names_its_path(tmp_path: Path) -> None:
    """
    The YAML error starts with the path of the file.

    :param Path tmp_path: A temporary directory.
    :returns: None when the message starts with the path.
    :rtype: None
    """
    path = write(tmp_path, "a: [unclosed")
    with pytest.raises(ConfigError) as caught:
        load_experiment(path)
    assert str(caught.value).startswith(f"{path}: invalid YAML")


def test_an_unknown_block_mode_and_guard_test_are_refused(
    tmp_path: Path,
) -> None:
    """
    The `block` and `test` keys are read, so a bad value is not ignored.

    :param Path tmp_path: A temporary directory.
    :returns: None when each bad value is refused naming its key.
    :rtype: None
    """
    block = MINIMAL.replace("{type: full}", "{type: full, block: weekly}")
    test = MINIMAL.replace("{eval: ifeval}", "{eval: ifeval, test: magic}")
    with pytest.raises(ConfigError, match="block must be one of"):
        load_experiment(write(tmp_path, block))
    with pytest.raises(ConfigError, match="test must be one of"):
        load_experiment(write(tmp_path, test))


def test_a_message_that_names_the_place_is_not_prefixed_twice() -> None:
    """
    `Section.build` adds the place only when the message lacks it.

    :returns: None when a prefixed message is kept and a bare one gets
        the place in front.
    :rtype: None
    """
    section = Section("design", {})

    def named() -> None:
        raise ValueError("design.x: bad")

    def bare() -> None:
        raise ValueError("bad")

    with pytest.raises(ValueError, match=r".") as kept:
        section.build(named)
    with pytest.raises(ValueError, match=r".") as added:
        section.build(bare)
    assert str(kept.value) == "design.x: bad"
    assert str(added.value) == "design: bad"
