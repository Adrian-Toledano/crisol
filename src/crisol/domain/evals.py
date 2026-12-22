"""Eval entities: public quality items and what a model scored on them."""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

MAX_DETAIL_CHARS = 200


class EvalSuite(StrEnum):
    """
    The eval suites, spelled as in `--suite` and `eval.csv`.
    """

    IFEVAL = "ifeval"
    GSM8K = "gsm8k"
    BFCL = "bfcl"


EVAL_SUITES = tuple(suite.value for suite in EvalSuite)


class RunMode(StrEnum):
    """
    How a run chose its items, spelled as stored in the `mode` column of
    `eval.csv`. A row written before the field existed has an empty mode.

    `QUICK_STOPPED` marks a suite that `--against` ended early.
    """

    QUICK = "quick"
    FULL = "full"
    QUICK_STOPPED = "quick-stopped"


RUN_MODES = tuple(mode.value for mode in RunMode)

type AnswerValue = (
    str | int | float | bool | tuple[AnswerValue, ...] | AnswerObject | None
)


@dataclass(frozen=True, slots=True)
class AnswerObject:
    """
    A nested object as an answer value, hashable and immutable.

    :ivar tuple[tuple[str, AnswerValue], ...] pairs: The object's
        (key, value) pairs. Their order carries no meaning for scoring.
    """

    pairs: tuple[tuple[str, AnswerValue], ...] = ()


@dataclass(frozen=True, slots=True)
class ExpectedInstruction:
    """
    One IFEval instruction the answer must follow.

    :ivar str instruction_id: The IFEval id, such as
        `change_case:english_lowercase`, not blank.
    :ivar tuple[tuple[str, AnswerValue], ...] kwargs: The instruction's
        arguments as (name, value) pairs, in the order of the source.
    """

    instruction_id: str
    kwargs: tuple[tuple[str, AnswerValue], ...] = ()

    def __post_init__(self) -> None:
        """
        Validate the instruction.

        :returns: Nothing.
        :rtype: None
        :raises ValueError: If the id is blank.
        """
        if not self.instruction_id.strip():
            raise ValueError("instruction_id must not be blank")


@dataclass(frozen=True, slots=True)
class ExpectedCall:
    """
    One BFCL ground-truth function call.

    :ivar str name: The function name as in the source (it may hold dots),
        not blank.
    :ivar tuple[tuple[str, tuple[AnswerValue, ...]], ...] arguments: For
        each parameter, its name and the values accepted for it, as in the
        BFCL ground truth. A parameter may be left out only when `""` is
        among its values; an empty value tuple accepts nothing.
    """

    name: str
    arguments: tuple[tuple[str, tuple[AnswerValue, ...]], ...] = ()

    def __post_init__(self) -> None:
        """
        Validate the call.

        :returns: Nothing.
        :rtype: None
        :raises ValueError: If the name is blank.
        """
        if not self.name.strip():
            raise ValueError("name must not be blank")


@dataclass(frozen=True, slots=True)
class EvalItem:
    """
    One public quality item: a prompt and the data that scores its answer.

    Which answer field is used depends on the suite.

    :ivar str item_id: A stable id, not blank.
    :ivar str suite: One of `EVAL_SUITES`.
    :ivar str prompt: The text sent as the user message, not blank.
    :ivar tuple[ExpectedInstruction, ...] instructions: IFEval only: the
        instructions to check, at least one for that suite.
    :ivar int | None final_number: GSM8K only: the expected final answer,
        required for that suite. Zero is a valid answer.
    :ivar tuple[ExpectedCall, ...] calls: BFCL only: the accepted calls, at
        least one for that suite.
    :ivar tuple[str, ...] tools: BFCL only: the tool schemas offered to the
        model, one JSON text each (OpenAI function format), at least one
        for that suite.
    """

    item_id: str
    suite: str
    prompt: str
    instructions: tuple[ExpectedInstruction, ...] = ()
    final_number: int | None = None
    calls: tuple[ExpectedCall, ...] = ()
    tools: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        """
        Validate the item.

        :returns: Nothing.
        :rtype: None
        :raises ValueError: If a value is invalid. The message names the
            field.
        """
        if not self.item_id.strip():
            raise ValueError("item_id must not be blank")
        _check_suite(self.suite)
        if not self.prompt.strip():
            raise ValueError("prompt must not be blank")
        self._check_answer()

    def _check_answer(self) -> None:
        """
        Validate the answer data the suite needs.

        :returns: Nothing.
        :rtype: None
        :raises ValueError: If the suite's answer data is missing.
        """
        if self.suite == EvalSuite.IFEVAL and not self.instructions:
            raise ValueError("instructions must not be empty for ifeval")
        if self.suite == EvalSuite.GSM8K and self.final_number is None:
            raise ValueError("final_number is required for gsm8k")
        if self.suite == EvalSuite.BFCL and not self.calls:
            raise ValueError("calls must not be empty for bfcl")
        if self.suite == EvalSuite.BFCL and not self.tools:
            raise ValueError("tools must not be empty for bfcl")


@dataclass(frozen=True, slots=True)
class EvalResult:
    """
    How one model answered one item.

    :ivar str item_id: The `EvalItem` id, not blank.
    :ivar str suite: One of `EVAL_SUITES`.
    :ivar bool passed: Whether the answer met the item's rule.
    :ivar str detail: A short reason on one line, at most 200 characters.
    :ivar str model: The runtime model id, not blank.
    :ivar datetime at: When the answer was scored.
    :ivar str preset: The preset name, or empty for a base model.
    :ivar bool | None think: The thinking switch used: True on, False off,
        None when left to the server default.
    :ivar int | None completion_tokens: Tokens the model generated for the
        answer, zero or greater, or None when the server did not say.
    :ivar str server_build: The llama.cpp build id, or empty when unknown.
    :ivar str run_id: Names the run this result belongs to: one id for every
        result of one `crisol bench eval` entry (model, preset, think
        switch), its start time. Empty when unknown.
    :ivar str item_hash: A short hash of the prompt, the tools and the
        answer budget the item was run with, so a stored result can be told
        from one of a changed item. Empty when unknown.
    :ivar str mode: `quick`, `full` or `quick-stopped` (a suite ended early by
        `--against`), how the run chose its items; empty
        when unknown (a row of an older file). A quick row is still a valid
        row of the full run.
    """

    item_id: str
    suite: str
    passed: bool
    detail: str
    model: str
    at: datetime
    preset: str = ""
    think: bool | None = None
    completion_tokens: int | None = None
    server_build: str = ""
    run_id: str = ""
    item_hash: str = ""
    mode: str = ""

    def __post_init__(self) -> None:
        """
        Validate the result.

        :returns: Nothing.
        :rtype: None
        :raises ValueError: If a value is invalid. The message names the
            field.
        """
        if not self.item_id.strip():
            raise ValueError("item_id must not be blank")
        _check_suite(self.suite)
        if not self.model.strip():
            raise ValueError("model must not be blank")
        if "\n" in self.detail or len(self.detail) > MAX_DETAIL_CHARS:
            raise ValueError("detail must be one line of 200 characters")
        if self.completion_tokens is not None and self.completion_tokens < 0:
            raise ValueError("completion_tokens must be 0 or greater")
        if self.mode and self.mode not in RUN_MODES:
            raise ValueError(f"mode must be empty or one of {RUN_MODES}")


def _check_suite(suite: str) -> None:
    """
    Check that a suite name is known.

    :param str suite: The name to check.
    :returns: Nothing.
    :rtype: None
    :raises ValueError: If the name is not in `EVAL_SUITES`.
    """
    if suite not in EVAL_SUITES:
        raise ValueError(f"suite must be one of {EVAL_SUITES}")


def one_line(text: str) -> str:
    """
    Make a detail text fit one line of at most `MAX_DETAIL_CHARS`.

    :param str text: The text.
    :returns: The text without line breaks, cut to the limit.
    :rtype: str
    """
    return " ".join(text.split())[:MAX_DETAIL_CHARS]
