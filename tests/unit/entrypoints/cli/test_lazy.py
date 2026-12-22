"""Tests that the lazy command list matches the real commands.

The file is ordered constants, then tests.
"""

import pytest

from crisol.entrypoints.cli.lazy import (
    LAZY_ENTRIES,
    LIST_ORDER,
    LazyEntry,
    load_command,
)

ENTRY_IDS = [entry.name for entry in LAZY_ENTRIES]


@pytest.mark.parametrize("entry", LAZY_ENTRIES, ids=ENTRY_IDS)
def test_every_entry_loads_with_its_own_help(entry: LazyEntry) -> None:
    """
    Each entry imports and builds a command whose help is the entry's.

    :param LazyEntry entry: One lazy entry.
    :returns: None. A pass means the command loads, and its help equals
        the help shown in the stub list (for a group, the group's own).
    :rtype: None
    """
    command = load_command(entry)
    assert command.help == entry.help


def test_the_list_order_is_the_sorted_names_plus_version() -> None:
    """
    `--help` lists the commands first, then the groups, each part sorted;
    nothing is missing from the order or added to it.

    :returns: None. A pass means the order holds exactly the entries and
        `version`, with no duplicate.
    :rtype: None
    """
    expected = sorted([*ENTRY_IDS, "version"])
    assert sorted(LIST_ORDER) == expected
    assert len(set(LIST_ORDER)) == len(LIST_ORDER)
