"""Tests for the one table of eval suite files."""

from crisol.application.evals.suites import SUITE_SOURCES
from crisol.entrypoints.cli.common import SuiteChoice


def test_every_suite_choice_has_one_source() -> None:
    """
    Specify that the table names exactly the suites `--suite` accepts.

    :returns: None when the table keys equal the choice values.
    :rtype: None
    """
    assert set(SUITE_SOURCES) == {choice.value for choice in SuiteChoice}


def test_sources_name_their_folder_and_file() -> None:
    """
    Specify the folder and file of each suite.

    :returns: None when each folder and file is the pinned one.
    :rtype: None
    """
    found = {
        name: (source.folder, source.filename)
        for name, source in SUITE_SOURCES.items()
    }
    assert found == {
        "ifeval": ("ifeval", "prompts.jsonl"),
        "gsm8k": ("gsm8k", "problems.jsonl"),
        "bfcl": ("bfcl", "items.jsonl"),
    }
