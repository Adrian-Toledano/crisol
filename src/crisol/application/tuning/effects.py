"""Main and two-factor effects of a two-level design, with alias labels.

An effect is the mean response at a term's +1 level minus the mean at its
-1 level, over the usable corner runs. A term is a factor name or a pair
joined by `*`. In a fraction two terms can have the same column of signs;
the later one is left out and shows up as an alias of the first.

The file is ordered constants, classes, then functions.
"""

from dataclasses import dataclass
from itertools import combinations
from statistics import fmean

from crisol.domain.tuning_runs import (
    DesignPlan,
    RunKind,
    RunRecord,
)

TERM_JOIN = "*"
FIRST_LETTER = ord("A")

type Term = tuple[int, ...]


@dataclass(frozen=True, slots=True)
class Effect:
    """
    The effect of one term on one response.

    :ivar str term: A factor name or an interaction such as `"a*b"`.
    :ivar float effect: Mean at +1 minus mean at -1, in the response's
        units.
    :ivar tuple[str, ...] aliases: Terms this one cannot be told apart
        from in a fraction; empty for a full design.
    """

    term: str
    effect: float
    aliases: tuple[str, ...] = ()


def compute_effects(
    plan: DesignPlan, records: list[RunRecord], response: str
) -> tuple[Effect, ...]:
    """
    Compute the main and two-factor effects of one response.

    Only usable corner runs that measured the response are used. Terms whose
    column repeats an earlier one (a fraction) are left out.

    :param DesignPlan plan: The design, for names and alias groups.
    :param list[RunRecord] records: The measured runs.
    :param str response: The response name.
    :returns: Mains in factor order, then interactions in pair order.
    :rtype: tuple[Effect, ...]
    :raises ValueError: If a term has no run at one of its levels. The
        message names the term.
    """
    rows = corner_rows(records, response)
    names = plan.factor_names
    aliases = alias_map(plan)
    found = []
    for term in distinct_terms(len(names), [coded for coded, _ in rows]):
        name = term_name(names, term)
        value = one_effect(rows, term, name)
        found.append(Effect(name, value, aliases.get(name, ())))
    return tuple(found)


def corner_rows(
    records: list[RunRecord], response: str
) -> list[tuple[tuple[float, ...], float]]:
    """
    Pick the usable corner runs with a value for the response.

    :param list[RunRecord] records: The measured runs.
    :param str response: The response name.
    :returns: (coded point, value) pairs.
    :rtype: list[tuple[tuple[float, ...], float]]
    """
    rows = []
    for record in records:
        value = record.value(response)
        is_corner = record.planned.kind is RunKind.CORNER
        if record.usable and is_corner and value is not None:
            rows.append((record.planned.coded, value))
    return rows


def all_terms(count: int) -> list[Term]:
    """
    List the mains, then every pair, of `count` factors.

    :param int count: The number of factors.
    :returns: Index tuples: `(i,)` for mains, `(i, j)` for pairs.
    :rtype: list[Term]
    """
    mains: list[Term] = [(i,) for i in range(count)]
    pairs: list[Term] = list(combinations(range(count), 2))
    return mains + pairs


def distinct_terms(count: int, points: list[tuple[float, ...]]) -> list[Term]:
    """
    List the terms whose column of signs differs from every earlier one.

    A column equal to another or to its negative cannot be separated from
    it, so only the first is kept.

    :param int count: The number of factors.
    :param list[tuple[float, ...]] points: The coded points.
    :returns: The terms to estimate, in order.
    :rtype: list[Term]
    """
    seen: list[list[float]] = []
    kept: list[Term] = []
    for term in all_terms(count):
        column = [term_value(term, point) for point in points]
        negated = [-v for v in column]
        if column in seen or negated in seen:
            continue
        seen.append(column)
        kept.append(term)
    return kept


def term_value(term: Term, point: tuple[float, ...]) -> float:
    """
    Multiply the coded values a term names.

    :param Term term: Factor indexes.
    :param tuple[float, ...] point: The coded point.
    :returns: The product of the coded values.
    :rtype: float
    """
    value = 1.0
    for index in term:
        value *= point[index]
    return value


def term_name(names: tuple[str, ...], term: Term) -> str:
    """
    Write a term with factor names.

    :param tuple[str, ...] names: The factor names.
    :param Term term: Factor indexes.
    :returns: The name, such as `"a"` or `"a*b"`.
    :rtype: str
    """
    return TERM_JOIN.join(names[index] for index in term)


def one_effect(
    rows: list[tuple[tuple[float, ...], float]], term: Term, name: str
) -> float:
    """
    Take the mean at +1 minus the mean at -1 for one term.

    :param list[tuple[tuple[float, ...], float]] rows: Corner rows.
    :param Term term: The term.
    :param str name: The term name, for the error.
    :returns: The effect.
    :rtype: float
    :raises ValueError: If a level has no run.
    """
    high = [v for coded, v in rows if term_value(term, coded) > 0]
    low = [v for coded, v in rows if term_value(term, coded) < 0]
    if not high or not low:
        raise ValueError(f"term {name} has no run at one of its levels")
    return fmean(high) - fmean(low)


def alias_map(plan: DesignPlan) -> dict[str, tuple[str, ...]]:
    """
    Turn the plan's letter labels into term names.

    :param DesignPlan plan: The design.
    :returns: A mapping from term name to the names it is mixed with.
    :rtype: dict[str, tuple[str, ...]]
    """
    names = plan.factor_names
    mapping = {}
    for group in plan.aliases:
        key = label_name(names, group.effect)
        mapping[key] = tuple(label_name(names, a) for a in group.aliased_with)
    return mapping


def label_name(names: tuple[str, ...], label: str) -> str:
    """
    Turn a label such as `"AB"` into a term name such as `"a*b"`.

    :param tuple[str, ...] names: The factor names; `A` is the first.
    :param str label: The letters of the label.
    :returns: The term name.
    :rtype: str
    """
    return TERM_JOIN.join(names[ord(ch) - FIRST_LETTER] for ch in label)
