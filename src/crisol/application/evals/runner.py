"""The eval use case: run public quality items through one model and score.

The runner talks to the engine only through ports. Each item is one
non-streaming request at temperature 0, scored by the checker of its suite.
It always releases the GPU at the end (plan section 7), so an eval never
leaves a model loaded.

A malformed answer of the model is a failed item, never an error. Only a
provider failure stops the run.

The file is ordered constants, classes, then functions.
"""

import hashlib
import json
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime

from crisol.application.evals.auto import Choice, EvalAutoRouter
from crisol.application.evals.bfcl import ReturnedCall, check_bfcl
from crisol.application.evals.compare import (
    EarlyStop,
    check_reference_build,
)
from crisol.application.evals.gsm8k import check_gsm8k
from crisol.application.evals.ifeval_checks import check_ifeval
from crisol.application.runner_support import release_after, utc_now
from crisol.domain.chat import (
    ChatRequest,
    ChatResult,
    GenerationOptions,
    Message,
    Role,
    ToolCall,
)
from crisol.domain.evals import (
    EvalItem,
    EvalResult,
    EvalSuite,
    RunMode,
    one_line,
)
from crisol.domain.models import PRESET_SEPARATOR
from crisol.domain.ports import LLMProvider, ModelRuntime
from crisol.domain.routing import AUTO

# Greedy decoding: the same item gives the same answer, so a rerun differs
# only by the server, not by sampling.
TEMPERATURE = 0.0
# Answer budget when thinking is off. The longest answers asked for (a
# worked GSM8K solution, an IFEval essay) fit with room to spare.
NO_THINK_MAX_TOKENS = 1024
# Answer budget when the model may think: the thinking text counts against
# it, and a budget that is too small cuts the answer, which would score as
# a failure of the model instead of a limit of the run.
THINK_MAX_TOKENS = 4096
# The build probe only needs the final chunk, which carries the fingerprint.
PROBE_TOKENS = 1
PROBE_PROMPT = "Hi."
NO_CALL_HINT = (
    "no tool call returned, only text; does the server run with --jinja?"
)
# Model, preset, think switch, server build, item id and item hash: what
# makes two runs of an item the same greedy request (ADR-0040).
type ReuseKey = tuple[str, str, bool | None, str, str, str]
LENGTH_FINISH = "length"
TRUNCATED_PREFIX = "truncated: "


@dataclass(frozen=True, slots=True)
class ItemProgress:
    """
    One finished item, as the runner reports it while the entry runs.

    :ivar str suite: The suite of the item.
    :ivar int position: Items of that suite finished so far, this one
        included, starting at 1.
    :ivar int total: Items of that suite in this run.
    :ivar EvalResult result: The scored result of the item.
    :ivar str served_by: The runtime id that answered, set only by an
        `auto` run; empty otherwise.
    :ivar str decision: What this item decided against the reference
        (the rest of its suite is skipped), or empty.
    """

    suite: str
    position: int
    total: int
    result: EvalResult
    served_by: str = ""
    decision: str = ""


class EvalRunner:
    """
    Runs `EvalItem`s through a model and collects `EvalResult`s.
    """

    def __init__(
        self,
        provider: LLMProvider,
        runtime: ModelRuntime,
        clock: Callable[[], datetime] | None = None,
        think: bool | None = None,
        on_item: Callable[[ItemProgress], None] | None = None,
        max_tokens: int | None = None,
        against: Mapping[str, int] | None = None,
        mode: str = RunMode.FULL,
        reuse: Mapping[ReuseKey, EvalResult] | None = None,
        against_builds: frozenset[str] = frozenset(),
    ) -> None:
        """
        Build the runner.

        :param LLMProvider provider: Where the prompts are sent.
        :param ModelRuntime runtime: Released when a run ends.
        :param Callable[[], datetime] | None clock: Time source, for
            tests. None means the current UTC time.
        :param bool | None think: The thinking switch sent with every
            prompt. None leaves the server default.
        :param Callable[[ItemProgress], None] | None on_item: Called once
            after each item is scored, so a caller can show progress. None
            means no report.
        :param int | None max_tokens: The answer budget of every item, in
            place of the default of the thinking switch. None keeps the
            default. The build probe is not affected.
        :param Mapping[str, int] | None against: The passes of a
            reference model by suite, on the same items. A suite stops as
            soon as its verdict against that score is decided (ADR-0040);
            the items left are not run. None runs every item. Not used by
            `run_auto`.
        :param str mode: `quick` or `full`, recorded on every result.
        :param Mapping[ReuseKey, EvalResult] | None reuse: Stored results
            by `reuse_index`. An item whose key is in it is copied, not
            requested. None asks for every item. Not used by `run_auto`.
        :param frozenset[str] against_builds: The server builds of the
            reference rows. With `against` set, a run whose server build is
            not exactly this one (or is unknown) is refused after the
            build probe, before any item.
        :returns: Nothing.
        :rtype: None
        """
        self._provider = provider
        self._runtime = runtime
        self._clock = clock or utc_now
        self._think = think
        self._on_item = on_item
        self._max_tokens = max_tokens
        self._against = against
        self._against_builds = against_builds
        self._mode = mode
        self._reuse = reuse or {}
        self.reused = 0

    def run(
        self, model_id: str, items: Sequence[EvalItem]
    ) -> list[EvalResult]:
        """
        Score every item, then release the GPU, even when one fails.

        One tiny request is sent first to read the server build from the
        final chunk, because a whole reply does not carry it. Then each
        item is one request. A provider error ends the run and no result
        of this call is returned. Every result carries the same run id,
        the time the call started.

        :param str model_id: The runtime id, `model` or `model:preset`.
        :param Sequence[EvalItem] items: The items, run in order.
        :returns: One result per item, in order.
        :rtype: list[EvalResult]
        :raises ProviderError: If the provider fails, or if the GPU cannot
            be released after a good run.
        :raises ReferenceBuildError: If `against` is set and the server
            build differs from the reference's or is unknown.
        """
        run_id = self._clock().isoformat()
        self.reused = 0
        return self._released(lambda: self._run_items(model_id, items, run_id))

    def run_auto(
        self, items: Sequence[EvalItem], router: EvalAutoRouter
    ) -> list[EvalResult]:
        """
        Score every item on the model the router chooses for it.

        The rows are recorded under the model `auto`; the runtime id that
        answered goes at the start of each detail, after any truncation
        marker. The loaded model handed to the router is the alias that
        served the previous item, none for the first. The server build is
        read the first time each model is used. The GPU is released once at
        the end, even when an item fails.

        :param Sequence[EvalItem] items: The items, run in order.
        :param EvalAutoRouter router: Chooses the model of each item.
        :returns: One result per item, in order.
        :rtype: list[EvalResult]
        :raises ProviderError: If the provider fails, or if the GPU cannot
            be released after a good run.
        """
        run_id = self._clock().isoformat()
        return self._released(lambda: self._run_routed(items, router, run_id))

    def _released(
        self, work: Callable[[], list[EvalResult]]
    ) -> list[EvalResult]:
        """
        Do the work, then release the GPU, even when it fails.

        :param Callable[[], list[EvalResult]] work: The run.
        :returns: What the work returned.
        :rtype: list[EvalResult]
        :raises ProviderError: If the provider fails, or if the GPU cannot
            be released after a good run.
        """
        try:
            results = work()
        except BaseException as error:
            release_after(self._runtime, error)
            raise
        self._runtime.unload_all()
        return results

    def _run_routed(
        self, items: Sequence[EvalItem], router: EvalAutoRouter, run_id: str
    ) -> list[EvalResult]:
        """
        Choose, answer and score each item in turn.

        :param Sequence[EvalItem] items: The items.
        :param EvalAutoRouter router: Chooses the model of each item.
        :param str run_id: The id put on every result.
        :returns: One result per item.
        :rtype: list[EvalResult]
        :raises ProviderError: If the provider fails.
        """
        totals = Counter(item.suite for item in items)
        done: Counter[str] = Counter()
        builds: dict[str, str] = {}
        loaded: str | None = None
        results: list[EvalResult] = []
        for item in items:
            choice = router.choose(item, loaded)
            loaded = choice.alias
            build = self._build_of(choice, builds)
            result = self._run_item(
                choice.runtime_id, item, build, run_id, AUTO
            )
            done[item.suite] += 1
            results.append(result)
            progress = ItemProgress(
                item.suite,
                done[item.suite],
                totals[item.suite],
                result,
                choice.runtime_id,
            )
            self._report(progress)
        return results

    def _build_of(self, choice: Choice, builds: dict[str, str]) -> str:
        """
        Read the build of a model the first time it is used.

        :param Choice choice: The chosen model.
        :param dict[str, str] builds: Builds read so far, by runtime id;
            updated here.
        :returns: The server build, or empty when not reported.
        :rtype: str
        :raises ProviderError: If the provider fails.
        """
        if choice.runtime_id not in builds:
            builds[choice.runtime_id] = self._read_build(choice.runtime_id)
        return builds[choice.runtime_id]

    def _run_items(
        self, model_id: str, items: Sequence[EvalItem], run_id: str
    ) -> list[EvalResult]:
        """
        Read the build, then answer and score each item.

        :param str model_id: The runtime id.
        :param Sequence[EvalItem] items: The items.
        :param str run_id: The id put on every result.
        :returns: One result per item.
        :rtype: list[EvalResult]
        :raises ProviderError: If the provider fails.
        :raises ReferenceBuildError: If `against` is set and the server
            build differs from the reference's or is unknown.
        """
        build = self._read_build(model_id)
        if self._against is not None:
            check_reference_build(self._against_builds, build)
        totals = Counter(item.suite for item in items)
        done: Counter[str] = Counter()
        stop = EarlyStop(self._against or {}, totals)
        results: list[EvalResult] = []
        for item in items:
            if stop.decided(item.suite):
                continue
            result = self._answered(model_id, item, build, run_id)
            results.append(result)
            done[item.suite] += 1
            self._noted(item, result, stop, totals, done)
        return self._marked(results, stop, totals, done)

    def _noted(
        self,
        item: EvalItem,
        result: EvalResult,
        stop: EarlyStop,
        totals: Counter[str],
        done: Counter[str],
    ) -> None:
        """
        Tell the stop tracker and the callback about a finished item.

        :param EvalItem item: The item.
        :param EvalResult result: Its result.
        :param EarlyStop stop: The tracker of the run.
        :param Counter[str] totals: Items of each suite in the run.
        :param Counter[str] done: Items of each suite scored, this one
            included.
        :returns: Nothing.
        :rtype: None
        """
        suite = item.suite
        decision = stop.note(suite, result.passed, done[suite])
        progress = ItemProgress(
            suite, done[suite], totals[suite], result, decision=decision
        )
        self._report(progress)

    def _answered(
        self, model_id: str, item: EvalItem, build: str, run_id: str
    ) -> EvalResult:
        """
        Copy the stored result of the item, or request and score it.

        :param str model_id: The runtime id.
        :param EvalItem item: The item.
        :param str build: The server build, or empty.
        :param str run_id: The id of the run.
        :returns: The result.
        :rtype: EvalResult
        :raises ProviderError: If the provider fails.
        """
        copied = self._copied(model_id, item, build, run_id)
        return copied or self._run_item(model_id, item, build, run_id)

    def _copied(
        self, model_id: str, item: EvalItem, build: str, run_id: str
    ) -> EvalResult | None:
        """
        Copy the stored result of an unchanged item, when there is one.

        An unknown build is never matched: the result could not be tied to
        a server.

        :param str model_id: The runtime id.
        :param EvalItem item: The item.
        :param str build: The server build, or empty.
        :param str run_id: The id of the run.
        :returns: The stored result under this run's id, time and mode, or
            None when the item must be requested.
        :rtype: EvalResult | None
        """
        if not build:
            return None
        stored = self._reuse.get(self._reuse_key(model_id, item, build))
        if stored is None:
            return None
        self.reused += 1
        return replace(
            stored, at=self._clock(), run_id=run_id, mode=self._mode
        )

    def _reuse_key(
        self, model_id: str, item: EvalItem, build: str
    ) -> ReuseKey:
        """
        Name what makes a stored result the same request as this one.

        :param str model_id: The runtime id.
        :param EvalItem item: The item.
        :param str build: The server build.
        :returns: The key into the reuse index.
        :rtype: ReuseKey
        """
        base, _, preset = model_id.partition(PRESET_SEPARATOR)
        hashed = item_hash(item, self._budget())
        return (base, preset, self._think, build, item.item_id, hashed)

    def _marked(
        self,
        results: list[EvalResult],
        stop: EarlyStop,
        totals: Counter[str],
        done: Counter[str],
    ) -> list[EvalResult]:
        """
        Mark the rows of every suite that `--against` ended early.

        :param list[EvalResult] results: The results of the run.
        :param EarlyStop stop: The tracker of the run.
        :param Counter[str] totals: Items of each suite in the run.
        :param Counter[str] done: Items of each suite scored.
        :returns: The results, those of a suite with items skipped marked
            `quick-stopped`.
        :rtype: list[EvalResult]
        """
        skipped = {
            suite
            for suite in totals
            if stop.decided(suite) and done[suite] < totals[suite]
        }
        return [
            replace(result, mode=RunMode.QUICK_STOPPED)
            if result.suite in skipped
            else result
            for result in results
        ]

    def _budget(self) -> int:
        """
        Give the answer budget of every item of this runner.

        :returns: The `max_tokens` given, else the default of the thinking
            switch.
        :rtype: int
        """
        return answer_budget(self._think, self._max_tokens)

    def _report(self, progress: ItemProgress) -> None:
        """
        Tell the callback about a finished item, when there is one.

        :param ItemProgress progress: The finished item.
        :returns: Nothing.
        :rtype: None
        """
        if self._on_item is not None:
            self._on_item(progress)

    def _read_build(self, model_id: str) -> str:
        """
        Stream a one-token reply and read the build of its final chunk.

        :param str model_id: The runtime id.
        :returns: The server build, or empty when it is not reported.
        :rtype: str
        :raises ProviderError: If the provider fails.
        """
        request = ChatRequest(
            model=model_id,
            messages=(Message(Role.USER, PROBE_PROMPT),),
            options=GenerationOptions(
                temperature=TEMPERATURE,
                max_tokens=PROBE_TOKENS,
                think=self._think,
            ),
        )
        build = ""
        for chunk in self._provider.stream_chat(request):
            build = chunk.server_fingerprint or build
        return build

    def _run_item(
        self,
        model_id: str,
        item: EvalItem,
        build: str,
        run_id: str,
        label: str | None = None,
    ) -> EvalResult:
        """
        Ask the model one item and score its answer.

        :param str model_id: The runtime id.
        :param EvalItem item: The item.
        :param str build: The server build, or empty.
        :param str run_id: The id of the run.
        :param str | None label: The model name to record instead of the
            one answering (`auto`), or None to record the one answering.
        :returns: The result.
        :rtype: EvalResult
        :raises ProviderError: If the provider fails.
        """
        request = self._request_for(model_id, item)
        reply = self._provider.chat(request)
        passed, detail = score(item, reply)
        if label is not None:
            detail = f"[{model_id}] {detail}"
        detail = mark_truncated(reply, detail)
        usage = reply.usage
        model, preset = recorded_name(model_id, label)
        return EvalResult(
            item_id=item.item_id,
            suite=item.suite,
            passed=passed,
            detail=detail,
            model=model,
            at=self._clock(),
            preset=preset,
            think=self._think,
            completion_tokens=usage.completion_tokens if usage else None,
            server_build=build,
            run_id=run_id,
            item_hash=item_hash(item, request.options.max_tokens),
            mode=self._mode,
        )

    def _request_for(self, model_id: str, item: EvalItem) -> ChatRequest:
        """
        Build the request of an item: its prompt as one user message, and
        its tools when it has some.

        :param str model_id: The runtime id.
        :param EvalItem item: The item.
        :returns: The request.
        :rtype: ChatRequest
        """
        budget = self._budget()
        return ChatRequest(
            model=model_id,
            messages=(Message(Role.USER, item.prompt),),
            options=GenerationOptions(
                temperature=TEMPERATURE,
                max_tokens=budget,
                think=self._think,
            ),
            tools=item.tools,
            # Off so an item does not depend on what an earlier one left
            # in the server cache, as in `crisol bench`.
            cache_prompt=False,
        )


def score(item: EvalItem, reply: ChatResult) -> tuple[bool, str]:
    """
    Check a reply with the rule of the item's suite.

    A rule that cannot be applied to the answer (a ValueError of a checker)
    fails the item with a short reason: the model's answer is never a
    reason to stop the run.

    :param EvalItem item: The item.
    :param ChatResult reply: What the model answered.
    :returns: Whether it passed and a one-line reason.
    :rtype: tuple[bool, str]
    """
    try:
        if item.suite == EvalSuite.IFEVAL:
            return score_ifeval(item, reply.message.content)
        if item.suite == EvalSuite.GSM8K:
            return check_gsm8k(item, reply.message.content)
        return score_bfcl(item, reply)
    except ValueError as error:
        return False, one_line(f"could not score the answer: {error}")


def mark_truncated(reply: ChatResult, detail: str) -> str:
    """
    Say in the detail when the reply was cut by the token limit.

    A cut answer is a limit of the run, not a wrong answer of the model,
    and the report must be able to tell them apart.

    :param ChatResult reply: What the model answered.
    :param str detail: The reason from the scoring rule.
    :returns: The detail, prefixed with `truncated: ` when the finish
        reason is `length`, else unchanged.
    :rtype: str
    """
    if reply.finish_reason != LENGTH_FINISH:
        return detail
    return one_line(f"{TRUNCATED_PREFIX}{detail}")


def recorded_name(model_id: str, label: str | None) -> tuple[str, str]:
    """
    Give the model and preset names a result is recorded under.

    :param str model_id: The runtime id, `model` or `model:preset`.
    :param str | None label: The name to record instead (`auto`), or None.
    :returns: The label with no preset when given, else the base model and
        the preset of the id.
    :rtype: tuple[str, str]
    """
    if label is not None:
        return label, ""
    base, _, preset = model_id.partition(PRESET_SEPARATOR)
    return base, preset


def score_ifeval(item: EvalItem, answer: str) -> tuple[bool, str]:
    """
    Score an IFEval answer, naming the first instruction that failed.

    :param EvalItem item: An ifeval item.
    :param str answer: The reply text.
    :returns: Whether all instructions were followed and a reason.
    :rtype: tuple[bool, str]
    """
    verdict = check_ifeval(item, answer)
    if verdict.passed:
        return True, f"all {len(verdict.checks)} instructions followed"
    failed = next(check for check in verdict.checks if not check.passed)
    return False, one_line(f"{failed.instruction_id}: {failed.detail}")


def score_bfcl(item: EvalItem, reply: ChatResult) -> tuple[bool, str]:
    """
    Score the tool calls of a reply.

    :param EvalItem item: A bfcl item.
    :param ChatResult reply: The reply, with the calls the model made.
    :returns: Whether the answer passed and a one-line reason. A call whose
        arguments are not a JSON object fails with that reason; a text
        reply with no call says the server may lack `--jinja`.
    :rtype: tuple[bool, str]
    """
    if not reply.tool_calls and reply.message.content.strip():
        return False, NO_CALL_HINT
    try:
        returned = tuple(returned_call(call) for call in reply.tool_calls)
    except ValueError as error:
        return False, one_line(f"unreadable tool call: {error}")
    return check_bfcl(item, returned)


def returned_call(call: ToolCall) -> ReturnedCall:
    """
    Turn a tool call into what the BFCL check reads.

    :param ToolCall call: The call, with its raw JSON arguments. An empty or
        blank text means no arguments, as servers send for a call without any.
    :returns: The call with parsed arguments.
    :rtype: ReturnedCall
    :raises ValueError: If the arguments are not a JSON object.
    """
    text = call.arguments_json.strip() or "{}"
    try:
        arguments = json.loads(text)
    except json.JSONDecodeError as error:
        raise ValueError(f"arguments are not JSON ({error.msg})") from error
    if not isinstance(arguments, dict):
        raise ValueError("arguments are not a JSON object")
    return ReturnedCall(call.name, tuple(arguments.items()))


def answer_budget(think: bool | None, max_tokens: int | None) -> int:
    """
    Give the answer budget a run uses for every item.

    :param bool | None think: The thinking switch.
    :param int | None max_tokens: The budget given, or None.
    :returns: `max_tokens` when given, else the default of the switch.
    :rtype: int
    """
    if max_tokens is not None:
        return max_tokens
    return NO_THINK_MAX_TOKENS if think is False else THINK_MAX_TOKENS


def item_hash(item: EvalItem, budget: int | None) -> str:
    """
    Hash what decides the answer of an item: its prompt, its tools, the
    answer budget it is run with and what scores the answer (the
    instructions, the expected number and the expected calls). Correcting an
    items file therefore stops the reuse of the old rows. Rows written
    before this change keep their old hashes and never match.

    :param EvalItem item: The item.
    :param int | None budget: The `max_tokens` of the request.
    :returns: The first 16 hex digits of a SHA-256 over those parts.
    :rtype: str
    """
    scoring = repr((item.instructions, item.final_number, item.calls))
    parts = (item.prompt, *item.tools, f"max_tokens={budget}", scoring)
    text = "\x00".join(parts)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def reuse_index(
    stored: Sequence[EvalResult],
) -> dict[ReuseKey, EvalResult]:
    """
    Index stored results by what makes a rerun the same request.

    :param Sequence[EvalResult] stored: Results in file order. Rows
        without an item hash or a build (older files, unknown builds) are
        left out.
    :returns: The newest result of each key.
    :rtype: dict[ReuseKey, EvalResult]
    """
    index: dict[ReuseKey, EvalResult] = {}
    for result in stored:
        if result.item_hash and result.server_build:
            key = (
                result.model,
                result.preset,
                result.think,
                result.server_build,
                result.item_id,
                result.item_hash,
            )
            index[key] = result
    return index
