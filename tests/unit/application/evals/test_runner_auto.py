"""Tests for the eval runner when the model is `auto` (Phase 12).

The router is a fake policy over the fake provider: each item's model is
decided by the prompt length, never by what a model says.

The file is ordered constants, classes, functions, then tests.
"""

from dataclasses import replace
from datetime import UTC, datetime

from crisol.application.evals.auto import Choice, EvalAutoRouter
from crisol.application.evals.runner import (
    TRUNCATED_PREFIX,
    EvalRunner,
    ItemProgress,
)
from crisol.domain.chat import ChatRequest
from crisol.domain.evals import EvalItem
from crisol.domain.models import RunningModel
from crisol.domain.routing import RoutePolicy, RouteRule
from crisol.infrastructure.fakes import FakeLLMProvider, FakeRuntime

NOW = datetime(2026, 12, 21, 9, 0, tzinfo=UTC)
IDS = {"small": "small-id", "big": "big-id"}
SHORT = EvalItem("gs-short", "gsm8k", "How many?", final_number=7)
LONG = EvalItem("gs-long", "gsm8k", "How many? " + "x" * 50, final_number=7)
ITEMS = (SHORT, LONG, replace(SHORT, item_id="gs-short-2"))
OVER = 20


def make_policy(sticky: bool, hard: bool) -> RoutePolicy:
    """
    Build a policy: long prompts go to `big`, the rest to `small`.

    :param bool sticky: The sticky switch.
    :param bool hard: Whether the long-prompt rule is hard.
    :returns: The policy.
    :rtype: RoutePolicy
    """
    rule = RouteRule(OVER, None, None, "big", hard)
    return RoutePolicy("small", sticky, (rule,))


def make_router(sticky: bool = False, hard: bool = False) -> EvalAutoRouter:
    """
    Build a router whose aliases resolve through `IDS`.

    :param bool sticky: The sticky switch.
    :param bool hard: Whether the long-prompt rule is hard.
    :returns: The router.
    :rtype: EvalAutoRouter
    """
    return EvalAutoRouter(make_policy(sticky, hard), IDS.__getitem__)


class Unloads(FakeRuntime):
    """
    A fake runtime that counts `unload_all` calls.

    :ivar int unloads: Calls to `unload_all`.
    """

    def __init__(self) -> None:
        """
        Build it with both ids available.

        :returns: Nothing.
        :rtype: None
        """
        super().__init__(
            list(IDS.values()), [RunningModel("small-id", "ready", None)]
        )
        self.unloads = 0

    def unload_all(self) -> None:
        """
        Count the call, then unload.

        :returns: Nothing.
        :rtype: None
        """
        self.unloads += 1
        super().unload_all()


class Recording(EvalAutoRouter):
    """
    A router that records the loaded model it is given for each item.

    :ivar list[str | None] seen: The `loaded` argument of each call.
    """

    def __init__(self) -> None:
        """
        Build it on the standard policy.

        :returns: Nothing.
        :rtype: None
        """
        super().__init__(make_policy(False, False), IDS.__getitem__)
        self.seen: list[str | None] = []

    def choose(self, item: EvalItem, loaded: str | None) -> Choice:
        """
        Record `loaded`, then choose as usual.

        :param EvalItem item: The item.
        :param str | None loaded: The alias that served the previous item.
        :returns: The choice.
        :rtype: Choice
        """
        self.seen.append(loaded)
        return super().choose(item, loaded)


def make_runner(
    provider: FakeLLMProvider,
    runtime: Unloads | None = None,
    heard: list[ItemProgress] | None = None,
) -> EvalRunner:
    """
    Build a runner on the fakes and a fixed clock.

    :param FakeLLMProvider provider: The provider.
    :param Unloads | None runtime: The runtime, or a new one.
    :param list[ItemProgress] | None heard: Receives each progress report.
    :returns: The runner.
    :rtype: EvalRunner
    """
    return EvalRunner(
        provider,
        runtime or Unloads(),
        clock=lambda: NOW,
        on_item=heard.append if heard is not None else None,
    )


def make_provider() -> FakeLLMProvider:
    """
    Build a provider that knows both ids.

    :returns: The fake.
    :rtype: FakeLLMProvider
    """
    return FakeLLMProvider(known_models=list(IDS.values()))


def item_models(provider: FakeLLMProvider) -> list[str]:
    """
    List the model of each item request, not the build probes.

    :param FakeLLMProvider provider: The provider that received them.
    :returns: The model ids, in order.
    :rtype: list[str]
    """
    requests: list[ChatRequest] = [
        r for r in provider.requests if r.options.max_tokens != 1
    ]
    return [r.model for r in requests]


def test_each_item_goes_to_the_model_the_rules_choose() -> None:
    """
    A long prompt goes to the big model and a short one to the small one.

    :returns: Nothing. Passes when the item requests carry those ids.
    :rtype: None
    """
    provider = make_provider()
    make_runner(provider).run_auto(ITEMS, make_router())
    assert item_models(provider) == ["small-id", "big-id", "small-id"]


def test_rows_are_recorded_under_auto_with_the_answering_model() -> None:
    """
    Every row has model `auto`, no preset, and names the model that
    answered at the start of its detail.

    :returns: Nothing. Passes when model, preset and the detail tag match.
    :rtype: None
    """
    results = make_runner(make_provider()).run_auto(ITEMS, make_router())
    assert {r.model for r in results} == {"auto"}
    assert {r.preset for r in results} == {""}
    tags = [r.detail.split("]")[0] for r in results]
    assert tags == ["[small-id", "[big-id", "[small-id"]
    assert all(len(r.detail) <= 200 for r in results)


def test_sticky_keeps_the_model_that_served_the_previous_item() -> None:
    """
    With a soft rule and sticky mode, the first item decides the model for
    the rest; the first item has no loaded model.

    :returns: Nothing. Passes when every item goes to the first choice.
    :rtype: None
    """
    provider = make_provider()
    make_runner(provider).run_auto(ITEMS, make_router(sticky=True))
    assert item_models(provider) == ["small-id"] * 3


def test_a_hard_rule_overrides_sticky_and_the_next_item_follows() -> None:
    """
    A hard rule moves to the big model although the small one is loaded,
    and the following short item then stays on the big one.

    :returns: Nothing. Passes when the models are small, big, big.
    :rtype: None
    """
    provider = make_provider()
    router = make_router(sticky=True, hard=True)
    make_runner(provider).run_auto(ITEMS, router)
    assert item_models(provider) == ["small-id", "big-id", "big-id"]


def test_progress_names_the_model_that_answered() -> None:
    """
    Each progress report carries the runtime id that served the item,
    and a plain run leaves it empty.

    :returns: Nothing. Passes when the ids match the routing.
    :rtype: None
    """
    heard: list[ItemProgress] = []
    make_runner(make_provider(), heard=heard).run_auto(ITEMS, make_router())
    assert [p.served_by for p in heard] == ["small-id", "big-id", "small-id"]
    plain: list[ItemProgress] = []
    make_runner(make_provider(), heard=plain).run("small-id", (SHORT,))
    assert [p.served_by for p in plain] == [""]


def test_a_truncated_reply_keeps_the_marker_in_front() -> None:
    """
    The truncation prefix stays at the start of the detail, ahead of the
    model tag, so progress lines still show it.

    :returns: Nothing. Passes when the detail starts with the prefix.
    :rtype: None
    """
    provider = FakeLLMProvider(
        known_models=list(IDS.values()), finish_reason="length"
    )
    results = make_runner(provider).run_auto((SHORT,), make_router())
    assert results[0].detail.startswith(TRUNCATED_PREFIX)
    assert "[small-id]" in results[0].detail


def test_the_gpu_is_released_once_at_the_end() -> None:
    """
    Models are swapped by the server; the runner releases the GPU once,
    after the last item.

    :returns: Nothing. Passes when `unload_all` ran one time.
    :rtype: None
    """
    runtime = Unloads()
    make_runner(make_provider(), runtime).run_auto(ITEMS, make_router())
    assert runtime.unloads == 1


def test_the_build_is_read_once_per_model_used() -> None:
    """
    Each distinct model gets one probe request, the first time it is used.

    :returns: Nothing. Passes when there is one probe per model.
    :rtype: None
    """
    provider = make_provider()
    make_runner(provider).run_auto(ITEMS, make_router())
    probes = [r.model for r in provider.requests if r.options.max_tokens == 1]
    assert sorted(probes) == ["big-id", "small-id"]


def test_the_router_gets_no_model_for_the_first_item() -> None:
    """
    The first item has no loaded model; the next ones get the alias that
    served the previous item.

    :returns: Nothing. Passes when the router saw None, then the aliases.
    :rtype: None
    """
    router = Recording()
    make_runner(make_provider()).run_auto(ITEMS, router)
    assert router.seen == [None, "small", "big"]


def test_auto_rows_carry_the_run_id_and_the_server_build() -> None:
    """
    Every row has the start time as run id and the build read for the
    model that answered it.

    :returns: Nothing. Passes when run id and build match.
    :rtype: None
    """
    provider = FakeLLMProvider(
        known_models=list(IDS.values()), fingerprint="b7"
    )
    results = make_runner(provider).run_auto(ITEMS, make_router())
    assert {r.run_id for r in results} == {NOW.isoformat()}
    assert {r.server_build for r in results} == {"b7"}


def test_auto_progress_counts_each_item_in_its_suite() -> None:
    """
    Each report gives the suite, the items done so far in it and its total.

    :returns: Nothing. Passes when the counts run 1, 2, 3 of 3.
    :rtype: None
    """
    heard: list[ItemProgress] = []
    make_runner(make_provider(), heard=heard).run_auto(ITEMS, make_router())
    counts = [(p.suite, p.position, p.total) for p in heard]
    assert counts == [("gsm8k", 1, 3), ("gsm8k", 2, 3), ("gsm8k", 3, 3)]


def test_a_fresh_runner_has_reused_nothing() -> None:
    """
    The reuse count is zero before and after an auto run.

    :returns: Nothing. Passes when the count is 0 both times.
    :rtype: None
    """
    runner = make_runner(make_provider())
    assert runner.reused == 0
    runner.run_auto(ITEMS, make_router())
    assert runner.reused == 0


def test_choose_tells_the_router_when_the_item_has_tools() -> None:
    """
    An item with tool schemas is routed as a request with tools.

    :returns: ``None``; a pass means a ``has_tools`` rule picks `big` for
        the item with tools and `small` for the one without.
    :rtype: None
    """
    rule = RouteRule(None, None, None, "big", has_tools=True)
    router = EvalAutoRouter(
        RoutePolicy("small", False, (rule,)), IDS.__getitem__
    )
    with_tools = replace(SHORT, tools=("{}",))
    assert router.choose(with_tools, None).alias == "big"
    assert router.choose(SHORT, None).alias == "small"
