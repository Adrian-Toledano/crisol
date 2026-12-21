"""Tests that pin the exact words of the tune tool bundle.

The file is ordered constants, then tests.
"""

from dataclasses import fields

import pytest

from crisol.application.tuning.tools import (
    BlockResult,
    RunEstimate,
    StopReason,
    TuneError,
    TuneTools,
)
from tests.unit.application.tuning.tool_support import unavailable_tools

TOOL_NAMES = tuple(field.name for field in fields(TuneTools))


@pytest.mark.parametrize("name", TOOL_NAMES)
def test_each_unwired_tool_names_itself_exactly(name: str) -> None:
    """
    An unwired tool refuses with its own name and nothing else.

    :param str name: The tool under test.
    :returns: None when the message is exactly the expected text and the
        tool is callable.
    :rtype: None
    """
    tool = getattr(unavailable_tools(), name)
    with pytest.raises(TuneError, match=r".") as caught:
        tool()
    assert str(caught.value) == f"{name} is not available in this build"


def test_the_bundle_has_the_eleven_tools_of_the_cli() -> None:
    """
    The bundle holds the tools the commands call, so none is forgotten.

    :returns: None when the field names are the expected ones.
    :rtype: None
    """
    assert TOOL_NAMES == (
        "plan",
        "estimate_run",
        "run_block",
        "estimate_noise",
        "run_noise",
        "report",
        "choose",
        "estimate_confirm",
        "confirm",
        "apply_preview",
        "apply",
    )


def test_estimate_and_block_messages_name_the_field_exactly() -> None:
    """
    A negative count or time says exactly which field is wrong.

    :returns: None when each message is exactly the expected text.
    :rtype: None
    """
    with pytest.raises(ValueError, match=r".") as runs:
        RunEstimate(runs=-1, minutes=1.0, block=None)
    with pytest.raises(ValueError, match=r".") as minutes:
        RunEstimate(runs=1, minutes=-1.0, block=None)
    with pytest.raises(ValueError, match=r".") as remaining:
        BlockResult(1, (), -1, StopReason.FINISHED)
    assert str(runs.value) == "runs must be zero or more"
    assert str(minutes.value) == "minutes must be zero or more"
    assert str(remaining.value) == "remaining must be zero or more"
