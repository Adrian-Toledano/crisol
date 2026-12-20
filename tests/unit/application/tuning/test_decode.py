"""Tests for decoding coded runs into flags and context.

The file is ordered constants, helpers, then tests.
"""

import math

import pytest

from crisol.application.tuning.decode import (
    decode_run,
    factor_value,
    format_number,
    level_of,
)
from crisol.domain.tuning import Factor, FactorKind, Scale
from tests.unit.application.tuning.test_design_helpers import (
    BATCH,
    CTX,
    F16,
    KV,
    Q8,
    make_experiment,
    numeric,
)


def test_linear_levels_and_center() -> None:
    """
    A linear factor maps -1, 0, +1 to low, midpoint, high.

    :returns: None; a pass means 10, 20, 30 for a range of 10 to 30.
    :rtype: None
    """
    factor = numeric("a", 10, 30)
    assert [factor_value(factor, c) for c in (-1, 0, 1)] == [10, 20, 30]


def test_log_center_is_the_geometric_midpoint() -> None:
    """
    A log factor centers on the geometric mean of its levels.

    :returns: None; a pass means 2048 to 8192 gives 4096 at 0, and the
        ends are exact.
    :rtype: None
    """
    values = [factor_value(CTX, c) for c in (-1, 0, 1)]
    assert values == [2048, 4096, 8192]


def test_numeric_values_are_rounded_when_integer() -> None:
    """
    An integer factor rounds the decoded value.

    :returns: None; a pass means the log center of 256 to 2048 is the
        integer 724.
    :rtype: None
    """
    assert factor_value(BATCH, 0) == 724


def test_non_integer_factor_keeps_its_fraction() -> None:
    """
    A float factor is not rounded.

    :returns: None; a pass means 0.2 to 0.8 has the center 0.5.
    :rtype: None
    """
    factor = Factor(
        name="p",
        kind=FactorKind.NUMERIC,
        flag="--top-p",
        low=0.2,
        high=0.8,
        scale=Scale.LINEAR,
        integer=False,
    )
    assert factor_value(factor, 0) == pytest.approx(0.5)


def test_flag_factor_writes_flag_and_value() -> None:
    """
    A flag factor becomes one flag line.

    :returns: None; a pass means the batch corner is "--batch-size 256"
        and the context stays unset.
    :rtype: None
    """
    setting = decode_run(make_experiment((BATCH,)), (-1,))
    assert setting.flags == ("--batch-size 256",)
    assert setting.context_length is None


def test_float_flag_value_has_no_trailing_zeros() -> None:
    """
    A float value prints as a short number.

    :returns: None; a pass means 0.8 prints as "--top-p 0.8".
    :rtype: None
    """
    factor = Factor(
        name="p",
        kind=FactorKind.NUMERIC,
        flag="--top-p",
        low=0.2,
        high=0.8,
        integer=False,
    )
    setting = decode_run(make_experiment((factor,)), (1,))
    assert setting.flags == ("--top-p 0.8",)


def test_context_key_sets_the_context_length() -> None:
    """
    A factor on the context key sets the preset's context, not a flag.

    :returns: None; a pass means context 8192 at +1 and no flags.
    :rtype: None
    """
    setting = decode_run(make_experiment((CTX,)), (1,))
    assert setting.context_length == 8192
    assert setting.flags == ()


def test_categorical_level_gives_all_its_linked_flags() -> None:
    """
    A categorical level sets every flag line it holds.

    :returns: None; a pass means -1 gives the f16 lines and +1 the q8_0
        lines, in the level's order.
    :rtype: None
    """
    experiment = make_experiment((KV,))
    assert decode_run(experiment, (-1,)).flags == F16.flags
    assert decode_run(experiment, (1,)).flags == Q8.flags


def test_mixed_factors_keep_file_order() -> None:
    """
    Flags follow the factor order of the file.

    :returns: None; a pass means batch then KV lines, and the context.
    :rtype: None
    """
    setting = decode_run(make_experiment(), (1, -1, 1))
    assert setting.context_length == 8192
    assert setting.flags == ("--batch-size 256", *Q8.flags)


def test_wrong_length_is_refused() -> None:
    """
    The coded tuple must have one value per factor.

    :returns: None; a pass means ValueError for two values on three
        factors.
    :rtype: None
    """
    with pytest.raises(ValueError, match="one value per factor"):
        decode_run(make_experiment(), (0, 0))


def test_a_categorical_factor_switches_at_zero() -> None:
    """
    Below zero is the first level; zero and above is the second.

    :returns: None; a pass means -1 and -0.01 give f16, 0 and 1 give q8.
    :rtype: None
    """
    first = list(KV.levels[0].flags)
    second = list(KV.levels[1].flags)
    assert level_of(KV, -1.0).flags == tuple(first)
    assert level_of(KV, -0.01).flags == tuple(first)
    assert level_of(KV, 0.0).flags == tuple(second)
    assert level_of(KV, 1.0).flags == tuple(second)


def test_log_ends_are_exact_not_rounded_through_logarithms() -> None:
    """
    The ends of a log range come out as written even when exp(log(x))
    is not exactly x.

    :returns: None; a pass means 3.0 and 50.0 at -1 and +1, as integers
        and as floats.
    :rtype: None
    """
    factor = Factor(
        name="x",
        kind=FactorKind.NUMERIC,
        flag="--x",
        low=3.0,
        high=50.0,
        scale=Scale.LOG,
        integer=False,
    )
    assert math.exp(math.log(3.0)) != 3.0
    assert factor_value(factor, -1) == 3.0
    assert factor_value(factor, 1) == 50.0
    assert factor_value(factor, -1.0) == 3.0
    mid = factor_value(factor, 0)
    assert mid == pytest.approx(math.sqrt(3.0 * 50.0))


def test_linear_values_between_the_ends_follow_the_line() -> None:
    """
    A coded 0.5 is three quarters of the way up.

    :returns: None; a pass means 25 for a range of 10 to 30 at +0.5.
    :rtype: None
    """
    assert factor_value(numeric("a", 10, 30), 0.5) == pytest.approx(25.0)
    assert factor_value(numeric("a", 10, 30), -0.5) == pytest.approx(15.0)


@pytest.mark.parametrize(
    ("value", "text"),
    [
        (2.5, "2.5"),
        (4096.0, "4096"),
        (0.75, "0.75"),
        (3.0, "3"),
        (-2.0, "-2"),
        (1e6, "1000000"),
    ],
)
def test_numbers_are_written_short(value: float, text: str) -> None:
    """
    Whole numbers lose their point; others keep their digits.

    :param float value: The value.
    :param str text: The expected text.
    :returns: None; a pass means the text matches.
    :rtype: None
    """
    assert format_number(value) == text


def test_wrong_length_message_reads_in_full() -> None:
    """
    The refusal says what is expected.

    :returns: None; a pass means the whole message.
    :rtype: None
    """
    with pytest.raises(
        ValueError, match=r"^coded needs one value per factor$"
    ):
        decode_run(make_experiment(), (0.0,))
