"""Tests for the eval runner, on the fake provider.

The runner never asserts on model quality: replies are scripted, so a pass
or a fail is decided by the scoring rules and the plumbing only.

The file is ordered constants, classes, functions, then tests.
"""

import json
from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, datetime

import pytest

from crisol.application.evals.compare import ReferenceBuildError
from crisol.application.evals.runner import (
    NO_THINK_MAX_TOKENS,
    TEMPERATURE,
    THINK_MAX_TOKENS,
    EvalRunner,
    ItemProgress,
    answer_budget,
    item_hash,
    reuse_index,
)
from crisol.domain.chat import (
    ChatChunk,
    ChatRequest,
    ChatResult,
    Role,
    ToolCall,
)
from crisol.domain.errors import ProviderUnavailable
from crisol.domain.evals import (
    EvalItem,
    EvalResult,
    ExpectedCall,
    ExpectedInstruction,
)
from crisol.domain.models import RunningModel
from crisol.infrastructure.fakes import FakeLLMProvider, FakeRuntime

MODEL = "m1"
NOW = datetime(2026, 12, 19, 9, 0, tzinfo=UTC)
TOOL = {
    "type": "function",
    "function": {
        "name": "get_weather",
        "description": "Weather.",
        "parameters": {
            "type": "object",
            "properties": {"city": {"type": "string"}},
            "required": ["city"],
        },
    },
}
IFEVAL = EvalItem(
    "if-1",
    "ifeval",
    "Write without commas.",
    instructions=(ExpectedInstruction("punctuation:no_comma"),),
)
GSM8K = EvalItem("gs-1", "gsm8k", "How many?", final_number=7)
BFCL = EvalItem(
    "bf-1",
    "bfcl",
    "Weather in Paris?",
    calls=(ExpectedCall("get_weather", (("city", ("Paris",)),)),),
    tools=(json.dumps(TOOL),),
)
ALL_ITEMS = (IFEVAL, GSM8K, BFCL)
RIGHT_CALL = ToolCall("get_weather", '{"city": "Paris"}')


class LoggedRuntime(FakeRuntime):
    """
    A fake runtime that counts how often it was asked to unload all.

    :ivar int unloads: Calls to `unload_all`.
    """

    def __init__(self) -> None:
        """
        Build the runtime with `MODEL` loaded.

        :returns: Nothing.
        :rtype: None
        """
        super().__init__([MODEL], [RunningModel(MODEL, "ready", None)])
        self.unloads = 0

    def unload_all(self) -> None:
        """
        Count the call, then unload.

        :returns: Nothing.
        :rtype: None
        """
        self.unloads += 1
        super().unload_all()


def fixed_clock() -> datetime:
    """
    Return the fixed time.

    :returns: `NOW`.
    :rtype: datetime
    """
    return NOW


def make_runner(
    provider: FakeLLMProvider,
    runtime: LoggedRuntime | None = None,
    think: bool | None = None,
    max_tokens: int | None = None,
) -> EvalRunner:
    """
    Build a runner on the fakes and the fixed clock.

    :param FakeLLMProvider provider: The provider.
    :param LoggedRuntime | None runtime: The runtime, or a new one.
    :param bool | None think: The thinking switch.
    :param int | None max_tokens: The answer budget, or None for the
        default of the thinking switch.
    :returns: The runner.
    :rtype: EvalRunner
    """
    return EvalRunner(
        provider,
        runtime or LoggedRuntime(),
        clock=fixed_clock,
        think=think,
        max_tokens=max_tokens,
    )


def item_requests(provider: FakeLLMProvider) -> list[ChatRequest]:
    """
    Pick the requests that carry an item, not the build probe.

    :param FakeLLMProvider provider: The provider that received them.
    :returns: The item requests, in order.
    :rtype: list[ChatRequest]
    """
    return [r for r in provider.requests if r.options.max_tokens != 1]


def test_a_progress_callback_hears_each_item_counted_in_its_suite() -> None:
    """
    The callback gets one report per finished item, in order, numbered
    inside its suite, with the item's result.

    :returns: Nothing. Passes when the positions and totals count per
        suite and each report holds the matching result.
    :rtype: None
    """
    heard: list[ItemProgress] = []
    second = replace(GSM8K, item_id="gs-2")
    items = (IFEVAL, GSM8K, second, BFCL)
    provider = FakeLLMProvider(known_models=[MODEL])
    runner = EvalRunner(
        provider,
        LoggedRuntime(),
        clock=fixed_clock,
        on_item=heard.append,
    )
    results = runner.run(MODEL, items)
    assert [(p.suite, p.position, p.total) for p in heard] == [
        ("ifeval", 1, 1),
        ("gsm8k", 1, 2),
        ("gsm8k", 2, 2),
        ("bfcl", 1, 1),
    ]
    assert [p.result for p in heard] == results


def test_no_progress_callback_is_needed() -> None:
    """
    A runner built without a callback still scores every item.

    :returns: Nothing. Passes when the run returns one result per item.
    :rtype: None
    """
    provider = FakeLLMProvider(known_models=[MODEL])
    assert len(make_runner(provider).run(MODEL, ALL_ITEMS)) == 3


def test_one_result_per_item_in_order_with_the_run_facts() -> None:
    """
    Each item gives a result carrying its id, suite, model, preset, think
    switch, the clock time, the build and the token count.

    :returns: Nothing. Passes when the facts match the inputs.
    :rtype: None
    """
    provider = FakeLLMProvider(
        known_models=["m1:agent"], fingerprint="b9-abc1234"
    )
    runner = make_runner(provider, think=False)
    results = runner.run("m1:agent", ALL_ITEMS)
    assert [r.item_id for r in results] == ["if-1", "gs-1", "bf-1"]
    assert [r.suite for r in results] == ["ifeval", "gsm8k", "bfcl"]
    for result in results:
        assert result.model == "m1"
        assert result.preset == "agent"
        assert result.think is False
        assert result.at == NOW
        assert result.server_build == "b9-abc1234"
        assert result.completion_tokens is not None
        assert "\n" not in result.detail


def test_every_result_of_one_run_shares_the_start_time_as_run_id() -> None:
    """
    The run id is the clock at the start of the run, the same on every
    result, and a later run gets another one.

    :returns: Nothing. Passes when the ids agree inside a run and differ
        between runs.
    :rtype: None
    """
    ticks = iter(
        datetime(2026, 12, 19, 9, minute, tzinfo=UTC) for minute in range(60)
    )
    provider = FakeLLMProvider(known_models=["m1"])
    runner = EvalRunner(provider, LoggedRuntime(), clock=lambda: next(ticks))
    first = runner.run("m1", ALL_ITEMS)
    second = runner.run("m1", (GSM8K,))
    assert {r.run_id for r in first} == {"2026-12-19T09:00:00+00:00"}
    assert second[0].run_id not in {r.run_id for r in first}
    assert second[0].run_id


def test_an_unknown_build_and_usage_are_left_unknown() -> None:
    """
    Without a fingerprint the build is empty; a base model has no preset.

    :returns: Nothing. Passes when the build is empty and the preset too.
    :rtype: None
    """
    provider = FakeLLMProvider(known_models=["m1"])
    results = make_runner(provider).run("m1", (GSM8K,))
    assert results[0].server_build == ""
    assert results[0].preset == ""
    assert results[0].think is None


def test_requests_are_deterministic_single_user_messages() -> None:
    """
    Every item is one user message at temperature 0 with the item prompt;
    only the tool items offer tools. The prompt cache is off, so a rerun
    does not depend on what an earlier item left in it.

    :returns: Nothing. Passes when the requests have those shapes.
    :rtype: None
    """
    provider = FakeLLMProvider(known_models=["m1"])
    make_runner(provider, think=False).run("m1", ALL_ITEMS)
    sent = item_requests(provider)
    assert len(sent) == len(ALL_ITEMS)
    for request, item in zip(sent, ALL_ITEMS, strict=True):
        assert [m.role for m in request.messages] == [Role.USER]
        assert request.messages[0].content == item.prompt
        assert request.options.temperature == TEMPERATURE == 0.0
        assert request.cache_prompt is False
    assert [r.tools for r in sent] == [(), (), BFCL.tools]


def test_the_answer_budget_grows_when_thinking_is_allowed() -> None:
    """
    With thinking off the budget is `NO_THINK_MAX_TOKENS`; otherwise the
    larger `THINK_MAX_TOKENS`, so thinking does not cut the answer.

    :returns: Nothing. Passes when each switch gets its budget.
    :rtype: None
    """
    assert THINK_MAX_TOKENS > NO_THINK_MAX_TOKENS
    for think, expected in (
        (False, NO_THINK_MAX_TOKENS),
        (None, THINK_MAX_TOKENS),
        (True, THINK_MAX_TOKENS),
    ):
        provider = FakeLLMProvider(known_models=["m1"])
        make_runner(provider, think=think).run("m1", (GSM8K,))
        sent = item_requests(provider)[0]
        assert sent.options.max_tokens == expected
        assert sent.options.think is think


def test_ifeval_is_scored_on_the_reply_text() -> None:
    """
    The same rule passes a reply it should and fails one it should not.

    :returns: Nothing. Passes when the comma-free reply passes and the
        other fails, with a one-line reason.
    :rtype: None
    """
    for reply, expected in (("No commas here.", True), ("a, b", False)):
        provider = FakeLLMProvider(
            known_models=["m1"], replies={IFEVAL.prompt: reply}
        )
        result = make_runner(provider).run("m1", (IFEVAL,))[0]
        assert result.passed is expected
        assert result.detail


def test_a_reply_cut_by_the_token_limit_is_marked_truncated() -> None:
    """
    A reply that ended on the length limit says so in its detail, whether
    or not it passed, so a run limit is not read as a wrong answer.

    :returns: Nothing. Passes when only the cut replies start with
        "truncated".
    :rtype: None
    """
    for finish, marked in (("length", True), ("stop", False)):
        provider = FakeLLMProvider(
            known_models=["m1"],
            replies={GSM8K.prompt: "#### 8"},
            finish_reason=finish,
        )
        result = make_runner(provider).run("m1", (GSM8K,))[0]
        assert result.passed is False
        assert result.detail.startswith("truncated") is marked
        assert "\n" not in result.detail


def test_gsm8k_is_scored_on_the_final_number() -> None:
    """
    The marker number decides, right or wrong.

    :returns: Nothing. Passes when 7 passes and 8 fails.
    :rtype: None
    """
    for reply, expected in (("#### 7", True), ("#### 8", False)):
        provider = FakeLLMProvider(
            known_models=["m1"], replies={GSM8K.prompt: reply}
        )
        result = make_runner(provider).run("m1", (GSM8K,))[0]
        assert result.passed is expected


def test_bfcl_is_scored_on_the_returned_tool_call() -> None:
    """
    The right call passes; a wrong argument, and no call, fail.

    :returns: Nothing. Passes when only the right call passes.
    :rtype: None
    """
    wrong = ToolCall("get_weather", '{"city": "Rome"}')
    for calls, expected in (
        ((RIGHT_CALL,), True),
        ((wrong,), False),
        ((), False),
    ):
        provider = FakeLLMProvider(known_models=["m1"], tool_calls=calls)
        result = make_runner(provider).run("m1", (BFCL,))[0]
        assert result.passed is expected


def test_a_text_reply_to_a_tool_item_hints_at_the_jinja_flag() -> None:
    """
    When the model answers a tool item with plain text and no call, the
    detail suggests the server may not run with `--jinja`. With no text
    either, the plain reason stays.

    :returns: Nothing. Passes when only the text reply gets the hint.
    :rtype: None
    """
    for reply, hinted in (("Sure, it is sunny.", True), ("", False)):
        provider = FakeLLMProvider(
            known_models=["m1"], replies={BFCL.prompt: reply}
        )
        result = make_runner(provider).run("m1", (BFCL,))[0]
        assert result.passed is False
        assert ("--jinja" in result.detail) is hinted


@pytest.mark.parametrize("arguments", ["{not json", "[1, 2]", ""])
def test_unreadable_tool_arguments_fail_the_item_without_crashing(
    arguments: str,
) -> None:
    """
    Arguments that are not a JSON object count as a failed item with a
    one-line reason, and the next item still runs.

    :param str arguments: The raw arguments text the fake returns.
    :returns: Nothing. Passes when the item fails and both results exist.
    :rtype: None
    """
    provider = FakeLLMProvider(
        known_models=["m1"], tool_calls=[ToolCall("get_weather", arguments)]
    )
    results = make_runner(provider).run("m1", (BFCL, GSM8K))
    assert len(results) == 2
    assert results[0].passed is False
    assert results[0].detail
    assert "\n" not in results[0].detail


def test_the_gpu_is_released_after_a_good_run() -> None:
    """
    Models are unloaded when the run ends.

    :returns: Nothing. Passes when unload_all ran once and nothing runs.
    :rtype: None
    """
    runtime = LoggedRuntime()
    provider = FakeLLMProvider(known_models=["m1"])
    make_runner(provider, runtime).run("m1", ALL_ITEMS)
    assert runtime.unloads == 1
    assert runtime.running() == []


def test_a_provider_error_stops_the_run_and_still_releases_the_gpu() -> None:
    """
    A provider failure is raised, and the GPU is released all the same.

    :returns: Nothing. Passes when ProviderUnavailable propagates and
        unload_all ran.
    :rtype: None
    """
    runtime = LoggedRuntime()
    provider = FakeLLMProvider(known_models=["m1"], unavailable=True)
    with pytest.raises(ProviderUnavailable):
        make_runner(provider, runtime).run("m1", ALL_ITEMS)
    assert runtime.unloads == 1


def test_the_build_probe_is_one_greedy_token_with_the_think_switch() -> None:
    """
    The first request of a run asks for one token of a short user message
    at temperature 0 and carries the think switch.

    :returns: Nothing. Passes when the probe has those fields.
    :rtype: None
    """
    provider = FakeLLMProvider(known_models=["m1"])
    make_runner(provider, think=True).run("m1", (GSM8K,))
    probe = provider.requests[0]
    assert [m.role for m in probe.messages] == [Role.USER]
    assert probe.messages[0].content == "Hi."
    assert probe.options.max_tokens == 1
    assert probe.options.temperature == 0.0
    assert probe.options.think is True
    assert probe.model == "m1"


class NoUsageProvider(FakeLLMProvider):
    """
    A fake whose whole replies carry no usage.
    """

    def chat(self, request: ChatRequest) -> ChatResult:
        """
        Answer as the fake does, without usage.

        :param ChatRequest request: The request.
        :returns: The reply, with `usage` None.
        :rtype: ChatResult
        """
        return replace(super().chat(request), usage=None)


def test_a_reply_without_usage_leaves_the_token_count_unknown() -> None:
    """
    No usage from the server is an unknown count, not an error.

    :returns: Nothing. Passes when `completion_tokens` is None.
    :rtype: None
    """
    provider = NoUsageProvider(known_models=["m1"])
    result = make_runner(provider).run("m1", (GSM8K,))[0]
    assert result.completion_tokens is None


def test_a_rule_that_cannot_be_applied_fails_the_item_with_a_reason() -> None:
    """
    An unknown relation in an item is a failed item, never a stop.

    :returns: Nothing. Passes when the item fails and says why.
    :rtype: None
    """
    item = EvalItem(
        "if-2",
        "ifeval",
        "Write.",
        instructions=(
            ExpectedInstruction(
                "length_constraints:number_words",
                (("num_words", 3), ("relation", "exactly")),
            ),
        ),
    )
    provider = FakeLLMProvider(known_models=["m1"])
    result = make_runner(provider).run("m1", (item,))[0]
    assert result.passed is False
    assert result.detail.startswith("could not score the answer: relation")


@pytest.mark.parametrize(
    ("arguments", "start"),
    [
        ("{not json", "unreadable tool call: arguments are not JSON ("),
        ("[1, 2]", "unreadable tool call: arguments are not a JSON object"),
    ],
)
def test_unreadable_arguments_give_their_reason(
    arguments: str, start: str
) -> None:
    """
    The detail says whether the arguments were not JSON or not an object.

    :param str arguments: The raw arguments.
    :param str start: How the detail starts.
    :returns: Nothing. Passes when the detail is as expected.
    :rtype: None
    """
    provider = FakeLLMProvider(
        known_models=["m1"], tool_calls=[ToolCall("get_weather", arguments)]
    )
    result = make_runner(provider).run("m1", (BFCL,))[0]
    assert result.detail.startswith(start)
    assert result.detail.endswith(")") is start.endswith("(")


class BrokenUnload(LoggedRuntime):
    """
    A runtime whose release always fails.
    """

    def unload_all(self) -> None:
        """
        Fail as an engine that went away.

        :returns: Nothing.
        :rtype: None
        :raises ProviderUnavailable: Always.
        """
        raise ProviderUnavailable("gone")


def test_a_failed_release_is_added_as_a_note_to_the_run_error() -> None:
    """
    When the run fails and the release fails too, the first error is the
    one raised and it carries the second as a note.

    :returns: Nothing. Passes when the note names the release failure.
    :rtype: None
    """
    provider = FakeLLMProvider(known_models=["m1"], unavailable=True)
    runner = make_runner(provider, BrokenUnload())
    with pytest.raises(ProviderUnavailable) as error:
        runner.run("m1", (GSM8K,))
    assert str(error.value) == "the fake provider is unavailable"
    assert error.value.__notes__ == ["unload_all also failed: gone"]


class MiddleFingerprintProvider(FakeLLMProvider):
    """
    A fake whose stream carries the build in an earlier final chunk only.
    """

    def stream_chat(self, request: ChatRequest) -> Iterator[ChatChunk]:
        """
        Stream a final chunk with a build, then another with none.

        :param ChatRequest request: The request.
        :returns: The chunks.
        :rtype: Iterator[ChatChunk]
        """
        super().stream_chat(request)
        return iter(
            (
                ChatChunk(delta="", done=True, server_fingerprint="b1-mid"),
                ChatChunk(delta="", done=True, server_fingerprint=""),
            )
        )


def test_a_build_seen_in_a_middle_chunk_survives_an_empty_last_one() -> None:
    """
    The last chunk without a fingerprint does not erase the one seen
    before it.

    :returns: Nothing. Passes when the build is the middle chunk's.
    :rtype: None
    """
    provider = MiddleFingerprintProvider(known_models=["m1"])
    result = make_runner(provider).run("m1", (GSM8K,))[0]
    assert result.server_build == "b1-mid"


def test_a_think_off_request_asks_for_exactly_1024_tokens() -> None:
    """
    The no-think budget is the documented 1024, not only whatever the
    constant holds.

    :returns: Nothing. Passes when the sent budget is 1024.
    :rtype: None
    """
    provider = FakeLLMProvider(known_models=["m1"])
    make_runner(provider, think=False).run("m1", (GSM8K,))
    assert item_requests(provider)[0].options.max_tokens == 1024


def test_a_max_tokens_option_replaces_the_answer_budget() -> None:
    """
    A budget given to the runner is sent on every item, with thinking
    off or on, and the build probe stays at one token.

    :returns: Nothing. Passes when each item request asks for 512 and the
        probe for 1.
    :rtype: None
    """
    for think in (False, True, None):
        provider = FakeLLMProvider(known_models=["m1"])
        make_runner(provider, think=think, max_tokens=512).run("m1", (GSM8K,))
        sent = item_requests(provider)
        assert [r.options.max_tokens for r in sent] == [512]
        assert provider.requests[0].options.max_tokens == 1


def test_a_zero_max_tokens_is_a_budget_not_a_missing_one() -> None:
    """
    A budget of 0 is given, so it is used; only None falls back to the
    default of the thinking switch.

    :returns: None when 0 stays 0 and None gives the default.
    :rtype: None
    """
    assert answer_budget(False, 0) == 0
    assert answer_budget(False, None) == NO_THINK_MAX_TOKENS


def test_a_suite_stops_when_its_verdict_against_the_reference_is_set() -> None:
    """
    With a reference of 3 over 3 items, the first failure (the fake
    answer is wrong) decides it: one request, one result, the decision on
    that progress report, and a suite without a reference is run whole.

    :returns: Nothing. Passes when the skipped items are never requested.
    :rtype: None
    """
    heard: list[ItemProgress] = []
    items = tuple(replace(GSM8K, item_id=f"gs-{n}") for n in range(3))
    provider = FakeLLMProvider(known_models=[MODEL], fingerprint="b1")
    runner = EvalRunner(
        provider,
        LoggedRuntime(),
        clock=fixed_clock,
        on_item=heard.append,
        against={"gsm8k": 3},
        against_builds=frozenset({"b1"}),
    )
    results = runner.run(MODEL, (*items, IFEVAL))
    assert [r.item_id for r in results] == ["gs-0", "if-1"]
    assert len(item_requests(provider)) == 2
    assert heard[0].decision.startswith("worse than the reference")
    assert heard[1].decision == ""


def test_a_reference_of_another_build_stops_the_run_before_any_item() -> None:
    """
    With a reference build that differs from the one the server reports,
    only the build probe is sent and the error is raised; the runtime is
    still released.

    :returns: Nothing. Passes when one request was sent and the error
        names both builds.
    :rtype: None
    """
    provider = FakeLLMProvider(known_models=[MODEL], fingerprint="b2")
    runtime = LoggedRuntime()
    runner = EvalRunner(
        provider,
        runtime,
        against={"gsm8k": 1},
        against_builds=frozenset({"b1"}),
    )
    with pytest.raises(ReferenceBuildError, match=r"b1.*b2"):
        runner.run(MODEL, (GSM8K,))
    assert len(provider.requests) == 1
    assert runtime.unloads == 1


def test_results_carry_the_item_hash_and_the_mode() -> None:
    """
    Every result has the hash of its item and budget and the run mode,
    `full` unless the runner was given another.

    :returns: Nothing. Passes when the fields match `item_hash` and the
        mode of the runner.
    :rtype: None
    """
    provider = FakeLLMProvider(known_models=[MODEL])
    plain = make_runner(provider, think=False).run(MODEL, ALL_ITEMS)
    quick = EvalRunner(
        provider, LoggedRuntime(), think=False, mode="quick"
    ).run(MODEL, (GSM8K,))
    assert {r.mode for r in plain} == {"full"}
    assert quick[0].mode == "quick"
    for result, item in zip(plain, ALL_ITEMS, strict=True):
        assert result.item_hash == item_hash(item, NO_THINK_MAX_TOKENS)


def test_the_item_hash_follows_the_prompt_the_tools_and_the_budget() -> None:
    """
    The same item and budget hash alike; a change of prompt, tools or
    budget changes the hash.

    :returns: Nothing. Passes when only equal inputs give equal hashes.
    :rtype: None
    """
    base = item_hash(BFCL, 512)
    assert item_hash(replace(BFCL), 512) == base
    assert item_hash(replace(BFCL, prompt="Other?"), 512) != base
    assert item_hash(replace(BFCL, tools=("{}",)), 512) != base
    assert item_hash(BFCL, 1024) != base
    assert item_hash(replace(BFCL, item_id="bf-2"), 512) == base


def test_the_item_hash_follows_the_scoring_inputs() -> None:
    """
    Correcting what scores an item (its instructions, expected answer or
    expected calls) changes the hash.

    :returns: Nothing. Passes when each scoring input changes the hash.
    :rtype: None
    """
    other_call = (ExpectedCall("get_weather", (("city", ("Rome",)),)),)
    other_rule = (ExpectedInstruction("punctuation:no_comma", (("n", 1),)),)
    assert item_hash(replace(GSM8K, final_number=8), 512) != item_hash(
        GSM8K, 512
    )
    assert item_hash(replace(BFCL, calls=other_call), 512) != item_hash(
        BFCL, 512
    )
    assert item_hash(
        replace(IFEVAL, instructions=other_rule), 512
    ) != item_hash(IFEVAL, 512)


def test_the_hash_uses_the_budget_the_request_was_sent_with() -> None:
    """
    A quick runner (512 tokens) and a think runner (4096) record
    different hashes for the same item.

    :returns: Nothing. Passes when the hashes follow the sent budgets.
    :rtype: None
    """
    provider = FakeLLMProvider(known_models=[MODEL])
    quick = make_runner(provider, think=False, max_tokens=512)
    thinking = make_runner(provider, think=True)
    assert quick.run(MODEL, (GSM8K,))[0].item_hash == item_hash(GSM8K, 512)
    hashed = thinking.run(MODEL, (GSM8K,))[0].item_hash
    assert hashed == item_hash(GSM8K, THINK_MAX_TOKENS)


def reuse_runner(
    provider: FakeLLMProvider,
    stored: list[EvalResult],
    think: bool | None = False,
) -> EvalRunner:
    """
    Build a runner that may reuse the stored results.

    :param FakeLLMProvider provider: The provider.
    :param list[EvalResult] stored: Results of an earlier run.
    :param bool | None think: The thinking switch.
    :returns: The runner.
    :rtype: EvalRunner
    """
    return EvalRunner(
        provider,
        LoggedRuntime(),
        clock=fixed_clock,
        think=think,
        reuse=reuse_index(stored),
    )


def test_an_unchanged_item_is_copied_not_requested() -> None:
    """
    A second run on the same model, preset, think, build and item copies
    the stored result under its own run id and sends no item request.

    :returns: Nothing. Passes when only the probe is sent, the results
        equal the first ones but for the run id and mode, and the count
        of reused items is the number of items.
    :rtype: None
    """
    first_provider = FakeLLMProvider(known_models=[MODEL], fingerprint="b1")
    first = make_runner(first_provider, think=False).run(MODEL, ALL_ITEMS)
    provider = FakeLLMProvider(known_models=[MODEL], fingerprint="b1")
    runner = EvalRunner(
        provider,
        LoggedRuntime(),
        clock=lambda: datetime(2026, 12, 23, tzinfo=UTC),
        think=False,
        mode="quick",
        reuse=reuse_index(first),
    )
    again = runner.run(MODEL, ALL_ITEMS)
    assert item_requests(provider) == []
    assert runner.reused == len(ALL_ITEMS)
    for old, new in zip(first, again, strict=True):
        assert new == replace(old, at=new.at, run_id=new.run_id, mode="quick")
        assert new.run_id != old.run_id


def test_a_change_of_build_think_or_item_asks_again() -> None:
    """
    Another server build, another thinking switch or a changed prompt is
    not the same request, so the item is sent.

    :returns: Nothing. Passes when each change sends the item.
    :rtype: None
    """
    stored = make_runner(
        FakeLLMProvider(known_models=[MODEL], fingerprint="b1"), think=False
    ).run(MODEL, (GSM8K,))
    other_build = FakeLLMProvider(known_models=[MODEL], fingerprint="b2")
    reuse_runner(other_build, stored).run(MODEL, (GSM8K,))
    other_think = FakeLLMProvider(known_models=[MODEL], fingerprint="b1")
    reuse_runner(other_think, stored, think=True).run(MODEL, (GSM8K,))
    changed = FakeLLMProvider(known_models=[MODEL], fingerprint="b1")
    edited = replace(GSM8K, prompt="How many now?")
    reuse_runner(changed, stored).run(MODEL, (edited,))
    for provider in (other_build, other_think, changed):
        assert len(item_requests(provider)) == 1


def test_two_presets_of_one_model_never_share_results() -> None:
    """
    A stored result of `m1:agent` is not used for `m1:chat` or for `m1`.

    :returns: Nothing. Passes when the other ids send their item, and the
        same preset does not.
    :rtype: None
    """
    ids = ["m1", "m1:agent", "m1:chat"]
    stored = make_runner(
        FakeLLMProvider(known_models=ids, fingerprint="b1"), think=False
    ).run("m1:agent", (GSM8K,))
    for other, sent in (("m1:chat", 1), ("m1", 1), ("m1:agent", 0)):
        provider = FakeLLMProvider(known_models=ids, fingerprint="b1")
        reuse_runner(provider, stored).run(other, (GSM8K,))
        assert len(item_requests(provider)) == sent


def test_an_unknown_build_is_never_reused() -> None:
    """
    Without a build id the result cannot be tied to a server, so it is
    asked again.

    :returns: Nothing. Passes when the item is sent in spite of a stored
        result.
    :rtype: None
    """
    stored = make_runner(
        FakeLLMProvider(known_models=[MODEL]), think=False
    ).run(MODEL, (GSM8K,))
    provider = FakeLLMProvider(known_models=[MODEL])
    runner = reuse_runner(provider, stored)
    runner.run(MODEL, (GSM8K,))
    assert len(item_requests(provider)) == 1
    assert runner.reused == 0


def test_a_suite_stopped_early_is_marked_quick_stopped() -> None:
    """
    A reference of zero is matched at the first item, so the other items
    are skipped and the rows are marked; a suite that ends on its own, or
    is decided only at its last item, keeps its mode.

    :returns: Nothing. Passes when the stopped suite is `quick-stopped`
        and the others stay `quick`.
    :rtype: None
    """
    second = replace(GSM8K, item_id="gs-2")
    provider = FakeLLMProvider(known_models=[MODEL], fingerprint="b1")
    stopping = EvalRunner(
        provider,
        LoggedRuntime(),
        clock=fixed_clock,
        mode="quick",
        against={"gsm8k": 0},
        against_builds=frozenset({"b1"}),
    )
    stopped = stopping.run(MODEL, (IFEVAL, GSM8K, second))
    assert [(r.item_id, r.mode) for r in stopped] == [
        ("if-1", "quick"),
        ("gs-1", "quick-stopped"),
    ]
    last = stopping.run(MODEL, (GSM8K,))
    assert [r.mode for r in last] == ["quick"]


def test_a_copied_result_takes_the_run_id_and_the_time_of_this_run() -> None:
    """
    A reused row is stamped with the new run's id (its start time) and
    the clock reading, not the stored ones.

    :returns: Nothing. Passes when run id and time are those of the clock.
    :rtype: None
    """
    first = make_runner(
        FakeLLMProvider(known_models=[MODEL], fingerprint="b1"), think=False
    ).run(MODEL, (GSM8K,))
    provider = FakeLLMProvider(known_models=[MODEL], fingerprint="b1")
    later = datetime(2026, 12, 23, tzinfo=UTC)
    runner = EvalRunner(
        provider,
        LoggedRuntime(),
        clock=lambda: later,
        think=False,
        reuse=reuse_index(first),
    )
    again = runner.run(MODEL, (GSM8K,))
    assert item_requests(provider) == []
    assert again[0].run_id == later.isoformat()
    assert again[0].at == later


def test_the_item_hash_separates_its_parts() -> None:
    """
    Moving text from the tools into the prompt, with the join text in
    between, does not give the same hash.

    :returns: Nothing. Passes when the two items hash differently.
    :rtype: None
    """
    split = replace(GSM8K, prompt="a", tools=("b",))
    joined = replace(GSM8K, prompt="aXX\x00XXb", tools=())
    assert item_hash(split, 512) != item_hash(joined, 512)


def test_the_reuse_index_needs_both_a_hash_and_a_build() -> None:
    """
    A row with a hash but no build, or a build but no hash, is left out.

    :returns: Nothing. Passes when only the complete row is indexed.
    :rtype: None
    """
    provider = FakeLLMProvider(known_models=[MODEL], fingerprint="b1")
    full = make_runner(provider, think=False).run(MODEL, (GSM8K,))[0]
    no_build = replace(full, server_build="")
    no_hash = replace(full, item_hash="")
    assert len(reuse_index([full])) == 1
    assert reuse_index([no_build, no_hash]) == {}
