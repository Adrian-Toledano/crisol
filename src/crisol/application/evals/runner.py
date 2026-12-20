"""The eval use case: run public quality items through one model and score.

The runner talks to the engine only through ports. Each item is one
non-streaming request at temperature 0, scored by the checker of its suite.
It always releases the GPU at the end (plan section 7), so an eval never
leaves a model loaded.

A malformed answer of the model is a failed item, never an error. Only a
provider failure stops the run.

The file is ordered constants, classes, then functions.
"""

import json
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

from crisol.application.evals.bfcl import ReturnedCall, check_bfcl
from crisol.application.evals.gsm8k import check_gsm8k
from crisol.application.evals.ifeval_checks import check_ifeval
from crisol.domain.chat import (
    ChatRequest,
    ChatResult,
    GenerationOptions,
    Message,
    Role,
    ToolCall,
)
from crisol.domain.evals import EvalItem, EvalResult, one_line
from crisol.domain.models import PRESET_SEPARATOR
from crisol.domain.ports import LLMProvider, ModelRuntime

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
LENGTH_FINISH = "length"
TRUNCATED_PREFIX = "truncated: "
SUITE_IFEVAL = "ifeval"
SUITE_GSM8K = "gsm8k"
SUITE_BFCL = "bfcl"


@dataclass(frozen=True, slots=True)
class ItemProgress:
    """
    One finished item, as the runner reports it while the entry runs.

    :ivar str suite: The suite of the item.
    :ivar int position: Items of that suite finished so far, this one
        included, starting at 1.
    :ivar int total: Items of that suite in this run.
    :ivar EvalResult result: The scored result of the item.
    """

    suite: str
    position: int
    total: int
    result: EvalResult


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
        :returns: Nothing.
        :rtype: None
        """
        self._provider = provider
        self._runtime = runtime
        self._clock = clock or utc_now
        self._think = think
        self._on_item = on_item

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
        """
        run_id = self._clock().isoformat()
        try:
            results = self._run_items(model_id, items, run_id)
        except BaseException as error:
            self._release_after(error)
            raise
        self._runtime.unload_all()
        return results

    def _release_after(self, error: BaseException) -> None:
        """
        Release the GPU while `error` propagates, without masking it.

        :param BaseException error: The error of the run. If the release
            fails too, that failure is added to it as a note.
        :returns: Nothing.
        :rtype: None
        """
        try:
            self._runtime.unload_all()
        except Exception as unload_error:
            error.add_note(f"unload_all also failed: {unload_error}")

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
        """
        build = self._read_build(model_id)
        totals = Counter(item.suite for item in items)
        done: Counter[str] = Counter()
        results: list[EvalResult] = []
        for item in items:
            result = self._run_item(model_id, item, build, run_id)
            done[item.suite] += 1
            results.append(result)
            self._report(
                ItemProgress(
                    item.suite, done[item.suite], totals[item.suite], result
                )
            )
        return results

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
        self, model_id: str, item: EvalItem, build: str, run_id: str
    ) -> EvalResult:
        """
        Ask the model one item and score its answer.

        :param str model_id: The runtime id.
        :param EvalItem item: The item.
        :param str build: The server build, or empty.
        :param str run_id: The id of the run.
        :returns: The result.
        :rtype: EvalResult
        :raises ProviderError: If the provider fails.
        """
        reply = self._provider.chat(self._request_for(model_id, item))
        passed, detail = score(item, reply)
        detail = mark_truncated(reply, detail)
        usage = reply.usage
        base, _, preset = model_id.partition(PRESET_SEPARATOR)
        return EvalResult(
            item_id=item.item_id,
            suite=item.suite,
            passed=passed,
            detail=detail,
            model=base,
            at=self._clock(),
            preset=preset,
            think=self._think,
            completion_tokens=usage.completion_tokens if usage else None,
            server_build=build,
            run_id=run_id,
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
        budget = (
            NO_THINK_MAX_TOKENS if self._think is False else THINK_MAX_TOKENS
        )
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


def utc_now() -> datetime:
    """
    Return the current time in UTC.

    :returns: The time, with a UTC offset.
    :rtype: datetime
    """
    return datetime.now(UTC)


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
        if item.suite == SUITE_IFEVAL:
            return score_ifeval(item, reply.message.content)
        if item.suite == SUITE_GSM8K:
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

    :param ToolCall call: The call, with its raw JSON arguments.
    :returns: The call with parsed arguments.
    :rtype: ReturnedCall
    :raises ValueError: If the arguments are not a JSON object.
    """
    try:
        arguments = json.loads(call.arguments_json)
    except json.JSONDecodeError as error:
        raise ValueError(f"arguments are not JSON ({error.msg})") from error
    if not isinstance(arguments, dict):
        raise ValueError("arguments are not a JSON object")
    return ReturnedCall(call.name, tuple(arguments.items()))
