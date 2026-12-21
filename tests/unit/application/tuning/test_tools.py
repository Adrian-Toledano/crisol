"""Tests for the tune tool bundle and the report types the CLI prints.

The file is ordered constants, helpers, then tests.
"""

from dataclasses import FrozenInstanceError, replace
from pathlib import Path

import pytest

from crisol.application.tuning.tools import (
    ApplyPreview,
    ApplyResult,
    BlockResult,
    RunEstimate,
    StopReason,
    TuneError,
)
from crisol.domain.tuning import RunSetting
from crisol.domain.tuning_runs import (
    Choice,
    ChoiceOutcome,
    ConfirmVerdict,
)
from tests.unit.application.tuning.tool_support import (
    refuse,
    unavailable_tools,
)

FILE = Path("experiment.yaml")


def fixed_estimate(path: Path, block: int | None) -> RunEstimate:
    """
    Answer every estimate with the same numbers.

    :param Path path: Ignored.
    :param int | None block: Ignored.
    :returns: Nine runs, 14.5 minutes, block 1.
    :rtype: RunEstimate
    """
    del path, block
    return RunEstimate(runs=9, minutes=14.5, block=1)


def test_unavailable_tools_raise_a_tune_error_naming_the_tool() -> None:
    """
    A bundle with nothing wired refuses every call with a readable error.

    :returns: None. A pass means calling `plan` raises TuneError whose
        message names the tool.
    :rtype: None
    """
    tools = unavailable_tools()
    with pytest.raises(TuneError, match="plan"):
        tools.plan(FILE)
    with pytest.raises(TuneError, match="apply"):
        tools.apply(FILE, "fast")


def test_tools_are_replaceable_one_by_one() -> None:
    """
    A caller builds a bundle by replacing only the tools it needs.

    :returns: None. A pass means the replaced tool answers and the others
        still refuse.
    :rtype: None
    """
    tools = replace(unavailable_tools(), estimate_run=fixed_estimate)
    assert tools.estimate_run(FILE, 1) == fixed_estimate(FILE, 1)
    with pytest.raises(TuneError, match="choose"):
        tools.choose(FILE)


def test_tools_are_frozen() -> None:
    """
    A bundle cannot be changed after it is built.

    :returns: None. A pass means assigning a tool raises.
    :rtype: None
    """
    with pytest.raises(FrozenInstanceError):
        unavailable_tools().plan = refuse("plan")  # type: ignore[misc]


@pytest.mark.parametrize(
    ("runs", "minutes", "field"),
    [(-1, 1.0, "runs"), (1, -1.0, "minutes")],
)
def test_run_estimate_rejects_negative_values(
    runs: int, minutes: float, field: str
) -> None:
    """
    An estimate with a negative count or time is refused.

    :param int runs: The run count to try.
    :param float minutes: The minutes to try.
    :param str field: The field the message must name.
    :returns: None. A pass means ValueError names the field.
    :rtype: None
    """
    with pytest.raises(ValueError, match=field):
        RunEstimate(runs=runs, minutes=minutes, block=None)


def test_block_result_says_why_it_stopped() -> None:
    """
    A block result keeps what was done, what is left and why it stopped.

    :returns: None. A pass means the fields are kept and a negative
        remaining count is refused.
    :rtype: None
    """
    result = BlockResult(
        block=1, done=(), remaining=3, stopped_by=StopReason.INTERRUPTED
    )
    assert (result.remaining, result.stopped_by) == (
        3,
        StopReason.INTERRUPTED,
    )
    with pytest.raises(ValueError, match="remaining"):
        BlockResult(1, (), -1, StopReason.FINISHED)


def test_apply_types_keep_their_fields() -> None:
    """
    The apply preview and result store the preset id and the evidence.

    :returns: None. A pass means the fields are kept.
    :rtype: None
    """
    setting = RunSetting(("--batch-size 512",), 4096)
    preview = ApplyPreview("m:fast", setting, ("confirmed",))
    result = ApplyResult("m:fast", Path("applied.csv"))
    assert preview.setting == setting
    assert result.applied_csv == Path("applied.csv")


def test_choice_and_verdict_types_are_reachable_from_here() -> None:
    """
    The CLI can print the domain records the reports carry.

    :returns: None. A pass means a no-gain choice and a verdict build.
    :rtype: None
    """
    choice = Choice(ChoiceOutcome.NO_GAIN, None, 0.0, 1.0, ())
    assert choice.warnings == ()
    assert ConfirmVerdict(True, ()).passed
