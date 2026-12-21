"""Terms of a two-level design: names, columns and alias labels.

A term is a factor name or a pair joined by `*`. In a fraction two terms
can have the same column of signs; the later one is left out and shows up
as an alias of the first.

The file is ordered constants, classes, then functions.
"""

from itertools import combinations

from crisol.domain.tuning_runs import DesignPlan

TERM_JOIN = "*"
FIRST_LETTER = ord("A")

type Term = tuple[int, ...]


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
