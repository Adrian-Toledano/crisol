"""Tests for the text of the `crisol model route` dry run.

The file is ordered constants, functions, then tests.
"""

from crisol.application.model_route import (
    Routed,
    render_decision,
    render_split,
    route_items,
)
from crisol.domain.evals import (
    EvalItem,
    EvalSuite,
    ExpectedCall,
    ExpectedInstruction,
)
from crisol.domain.routing import RouteDecision, RoutePolicy, RouteRule

SMALL = "small"
BIG = "big"
POLICY = RoutePolicy(
    default=SMALL,
    sticky=True,
    rules=(
        RouteRule(None, None, True, BIG),
        RouteRule(2000, None, None, BIG, hard=True),
    ),
)
FENCE = "`" * 3


def make_item(item_id: str, suite: EvalSuite, prompt: str) -> EvalItem:
    """
    Build an item of a suite, with the one answer field it needs.

    :param str item_id: The id.
    :param EvalSuite suite: The suite named on the item.
    :param str prompt: The question text.
    :returns: The item.
    :rtype: EvalItem
    """
    if suite is EvalSuite.IFEVAL:
        rule = ExpectedInstruction("change_case:english_lowercase")
        return EvalItem(item_id, suite.value, prompt, instructions=(rule,))
    return EvalItem(item_id, suite.value, prompt, final_number=1)


def make_items() -> tuple[EvalItem, ...]:
    """
    Build three items: two short ones and one with a code fence.

    :returns: The items.
    :rtype: tuple[EvalItem, ...]
    """
    return (
        make_item("a", EvalSuite.GSM8K, "short"),
        make_item("b", EvalSuite.GSM8K, f"{FENCE}x{FENCE}"),
        make_item("c", EvalSuite.IFEVAL, "short"),
    )


def test_render_decision_prints_the_model_and_the_reason() -> None:
    """
    Print the model and the reason on two lines.

    :returns: Nothing. A pass means both lines are present, in order.
    :rtype: None
    """
    text = render_decision(RouteDecision(BIG, "rule 1: code fence"))
    assert text == "model: big\nreason: rule 1: code fence"


def test_route_items_picks_a_model_per_item_in_order() -> None:
    """
    Route each item by its own prompt.

    :returns: Nothing. A pass means the models follow the rules.
    :rtype: None
    """
    routed = route_items(POLICY, make_items(), None)
    assert [entry.decision.model for entry in routed] == [SMALL, BIG, SMALL]
    assert [entry.item.item_id for entry in routed] == ["a", "b", "c"]


def test_route_items_keeps_the_loaded_model_when_sticky() -> None:
    """
    Treat every item as arriving while `loaded` is the loaded model.

    :returns: Nothing. A pass means the soft fence rule keeps the loaded
        small model, and the loaded model is not carried between items.
    :rtype: None
    """
    routed = route_items(POLICY, make_items(), SMALL)
    assert [entry.decision.model for entry in routed] == [SMALL, SMALL, SMALL]


def test_split_counts_each_suite_and_the_total() -> None:
    """
    Count the items per model for each suite, then in total.

    :returns: Nothing. A pass means the exact count lines are printed,
        zeros included, models in policy order.
    :rtype: None
    """
    routed = route_items(POLICY, make_items(), None)
    lines = render_split(POLICY, routed, show=False).splitlines()
    assert lines == [
        "gsm8k (2)",
        "  small  1",
        "  big  1",
        "ifeval (1)",
        "  small  1",
        "  big  0",
        "total (3)",
        "  small  2",
        "  big  1",
    ]


def test_split_with_show_lists_every_item_before_the_counts() -> None:
    """
    List `suite/id model` for each item when `show` is on.

    :returns: Nothing. A pass means the item lines come first and the
        counts follow.
    :rtype: None
    """
    routed = route_items(POLICY, make_items(), None)
    lines = render_split(POLICY, routed, show=True).splitlines()
    assert lines[:3] == ["gsm8k/a  small", "gsm8k/b  big", "ifeval/c  small"]
    assert lines[3] == "gsm8k (2)"


def test_routed_pairs_an_item_with_its_decision() -> None:
    """
    Hold both values.

    :returns: Nothing. A pass means the fields are kept.
    :rtype: None
    """
    item = make_item("a", EvalSuite.GSM8K, "q")
    decision = RouteDecision(SMALL, "default")
    entry = Routed(item, decision)
    assert (entry.item, entry.decision) == (item, decision)


def test_route_items_tells_the_router_which_items_have_tools() -> None:
    """
    An item with tool schemas is routed as a request with tools.

    :returns: ``None``; a pass means only the item with tools matches a
        ``has_tools`` rule.
    :rtype: None
    """
    policy = RoutePolicy(
        SMALL, False, (RouteRule(None, None, None, BIG, has_tools=True),)
    )
    plain = make_item("a", EvalSuite.GSM8K, "short")
    with_tools = EvalItem(
        "b", "bfcl", "call it", tools=("{}",), calls=(ExpectedCall("f", ()),)
    )
    routed = route_items(policy, (plain, with_tools), None)
    assert [entry.decision.model for entry in routed] == [SMALL, BIG]
