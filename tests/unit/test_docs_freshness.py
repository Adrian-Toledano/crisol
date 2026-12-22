"""Fast checks that the documents still describe the code.

Standard library only, no network, no model. The file is ordered
constants, then tests.
"""

from tests.unit.docs_adrs import adrs_without_status, missing_adr_references
from tests.unit.docs_counts import (
    doctor_checks_in_code,
    doctor_checks_in_docs,
    eval_items_in_code,
    eval_items_in_docs,
)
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


def test_doctor_check_count_matches_the_code() -> None:
    """
    Check that the docs state the number of checks the code builds.

    :returns: Nothing; a pass means the sentence, the "has N" remark and
        the table of `docs/runtime.md` all equal the code's count.
    :rtype: None
    """
    stated = doctor_checks_in_docs()
    assert stated == [doctor_checks_in_code()] * 3


def test_eval_question_counts_match_the_bundled_files() -> None:
    """
    Check that the stated number of eval questions matches the files.

    :returns: Nothing; a pass means each suite count, the total and the
        "bundled questions" count equal the lines of the bundled files.
    :rtype: None
    """
    actual = eval_items_in_code()
    expected = {**actual, "total": sum(actual.values())}
    expected["bundled"] = expected["total"]
    assert eval_items_in_docs() == expected


def test_every_adr_has_a_known_status() -> None:
    """
    Check that each ADR file has a `- Status:` line with a known word.

    :returns: Nothing; a pass means no ADR lacks a status.
    :rtype: None
    """
    assert adrs_without_status() == []


def test_every_adr_the_docs_cite_has_a_file() -> None:
    """
    Check that each ADR cited by path or number in the docs exists.

    :returns: Nothing; a pass means no current doc cites a missing ADR.
    :rtype: None
    """
    assert missing_adr_references() == []
