"""Fast checks that the documents still describe the code.

Standard library only, no network, no model. The file is ordered
constants, then tests.
"""

from tests.unit.docs_support import (
    command_tree,
    current_docs,
    missing_paths,
    stale_commands,
)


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


def test_every_path_and_link_in_the_docs_exists() -> None:
    """
    Check that each link target and repository path in the docs exists.

    :returns: Nothing; a pass means no current doc points at a missing file.
    :rtype: None
    """
    problems = []
    for path in current_docs():
        problems.extend(missing_paths(path))
    assert problems == []
