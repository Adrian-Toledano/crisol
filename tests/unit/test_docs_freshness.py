"""Fast checks that the documents still describe the code.

Standard library only, no network, no model. The file is ordered
constants, then tests.
"""

from tests.unit.docs_support import command_tree, current_docs, stale_commands


def test_every_quoted_command_exists_in_the_cli() -> None:
    """
    Check that each `crisol ...` command in the current docs exists.

    :returns: Nothing; a pass means the CLI has every quoted command.
    :rtype: None
    """
    root = command_tree()
    problems = []
    for path in current_docs():
        problems.extend(stale_commands(path, root))
    assert problems == []
