"""The text and the split of `crisol model route`, the router dry run
(Phase 12, ADR-0038).

Nothing here calls a model or a runtime: each item is routed by its own
prompt and its tools, with the same loaded model every time.

The file is ordered constants, classes, then functions.
"""

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass

from crisol.application.model_router import choose_model
from crisol.domain.chat import Message, Role
from crisol.domain.evals import EvalItem
from crisol.domain.routing import RouteDecision, RoutePolicy

TOTAL = "total"


@dataclass(frozen=True, slots=True)
class Routed:
    """
    An eval item and the model the rules chose for it.

    :ivar EvalItem item: The question.
    :ivar RouteDecision decision: The choice.
    """

    item: EvalItem
    decision: RouteDecision


def render_decision(decision: RouteDecision) -> str:
    """
    Print one decision on two lines.

    :param RouteDecision decision: The decision.
    :returns: The `model:` and `reason:` lines.
    :rtype: str
    """
    return f"model: {decision.model}\nreason: {decision.reason}"


def route_items(
    policy: RoutePolicy,
    items: Sequence[EvalItem],
    loaded: str | None,
) -> tuple[Routed, ...]:
    """
    Route every item as if it were the only request.

    :param RoutePolicy policy: The routing policy.
    :param Sequence[EvalItem] items: The questions, in order.
    :param str | None loaded: The loaded model assumed for every item.
    :returns: One entry per item, in the same order.
    :rtype: tuple[Routed, ...]
    """
    return tuple(
        Routed(
            item,
            choose_model(
                policy,
                (Message(Role.USER, item.prompt),),
                loaded,
                has_tools=bool(item.tools),
            ),
        )
        for item in items
    )


def render_split(
    policy: RoutePolicy, routed: Sequence[Routed], show: bool
) -> str:
    """
    Print how many items go to each model, per suite and in total.

    :param RoutePolicy policy: Gives the models, in the order they print.
    :param Sequence[Routed] routed: The routed items.
    :param bool show: Whether to list each item and its model first.
    :returns: The text.
    :rtype: str
    """
    models = model_order(policy)
    lines = [item_line(entry) for entry in routed] if show else []
    for suite in suite_order(routed):
        lines.extend(count_lines(suite, models, suite_entries(routed, suite)))
    lines.extend(count_lines(TOTAL, models, routed))
    return "\n".join(lines)


def item_line(entry: Routed) -> str:
    """
    Print one item and its model.

    :param Routed entry: The routed item.
    :returns: `suite/id  model`.
    :rtype: str
    """
    return f"{entry.item.suite}/{entry.item.item_id}  {entry.decision.model}"


def model_order(policy: RoutePolicy) -> tuple[str, ...]:
    """
    List the models a policy can pick, the default first, once each.

    :param RoutePolicy policy: The routing policy.
    :returns: The aliases.
    :rtype: tuple[str, ...]
    """
    aliases = (policy.default, *(rule.use for rule in policy.rules))
    return tuple(dict.fromkeys(aliases))


def suite_order(routed: Sequence[Routed]) -> tuple[str, ...]:
    """
    List the suites in the order they first appear.

    :param Sequence[Routed] routed: The routed items.
    :returns: The suite names, once each.
    :rtype: tuple[str, ...]
    """
    return tuple(dict.fromkeys(entry.item.suite for entry in routed))


def suite_entries(routed: Sequence[Routed], suite: str) -> list[Routed]:
    """
    Keep the entries of one suite.

    :param Sequence[Routed] routed: The routed items.
    :param str suite: The suite name.
    :returns: The entries of that suite.
    :rtype: list[Routed]
    """
    return [entry for entry in routed if entry.item.suite == suite]


def count_lines(
    title: str, models: Sequence[str], routed: Sequence[Routed]
) -> list[str]:
    """
    Print a heading and one count line per model.

    :param str title: The suite name or `total`.
    :param Sequence[str] models: The models, in print order.
    :param Sequence[Routed] routed: The entries to count.
    :returns: The heading, then a line per model, zeros included.
    :rtype: list[str]
    """
    counts = Counter(entry.decision.model for entry in routed)
    lines = [f"{title} ({len(routed)})"]
    lines.extend(f"  {model}  {counts[model]}" for model in models)
    return lines
