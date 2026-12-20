"""Decode coded design values into server settings (Phase 7).

A coded value is -1 (low), 0 (center) or +1 (high). Decoding gives the
`RunSetting` that a scratch preset carries: raw flag lines and the context
length.
"""

import math

from crisol.domain.tuning import (
    CONTEXT_KEY,
    Experiment,
    Factor,
    FactorKind,
    Level,
    RunSetting,
    Scale,
)


def decode_run(experiment: Experiment, coded: tuple[float, ...]) -> RunSetting:
    """
    Turn one coded run into server settings.

    :param Experiment experiment: The experiment.
    :param tuple[float, ...] coded: One value per factor in file order.
    :returns: The flags (in factor order) and the context length.
    :rtype: RunSetting
    :raises ValueError: If there is not one value per factor.
    """
    if len(coded) != len(experiment.factors):
        raise ValueError("coded needs one value per factor")
    flags: list[str] = []
    context: int | None = None
    for factor, value in zip(experiment.factors, coded, strict=True):
        if factor.key == CONTEXT_KEY:
            context = int(factor_value(factor, value))
        else:
            flags += factor_flags(factor, value)
    return RunSetting(flags=tuple(flags), context_length=context)


def factor_flags(factor: Factor, coded: float) -> list[str]:
    """
    Give the flag lines of one factor at a coded value.

    :param Factor factor: The factor, not on the context key.
    :param float coded: The coded value.
    :returns: One line for a numeric factor, the level's lines for a
        categorical one.
    :rtype: list[str]
    """
    if factor.kind is FactorKind.CATEGORICAL:
        return list(level_of(factor, coded).flags)
    return [f"{factor.flag} {format_number(factor_value(factor, coded))}"]


def level_of(factor: Factor, coded: float) -> Level:
    """
    Pick the level of a categorical factor.

    :param Factor factor: The factor.
    :param float coded: Below zero is the first level, else the second.
    :returns: The level.
    :rtype: Level
    """
    return factor.levels[0] if coded < 0 else factor.levels[1]


def factor_value(factor: Factor, coded: float) -> float:
    """
    Decode a numeric factor.

    :param Factor factor: A numeric factor.
    :param float coded: The coded value; -1 and +1 give the exact ends.
    :returns: The value, rounded to an integer when the factor says so.
    :rtype: float
    """
    low = float(factor.low or 0.0)
    high = float(factor.high or 0.0)
    if factor.scale is Scale.LOG:
        span = math.log(high) - math.log(low)
        raw = math.exp(math.log(low) + (coded + 1) / 2 * span)
    else:
        raw = low + (coded + 1) / 2 * (high - low)
    ends = {-1.0: low, 1.0: high}
    value = ends.get(float(coded), raw)
    return float(round(value)) if factor.integer else value


def format_number(value: float) -> str:
    """
    Write a number for a flag line.

    :param float value: The value.
    :returns: An integer without a point, else a short decimal.
    :rtype: str
    """
    if value == int(value):
        return str(int(value))
    return f"{value:g}"
