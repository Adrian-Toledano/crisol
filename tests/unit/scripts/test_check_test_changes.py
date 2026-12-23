"""Tests for `scripts/check_test_changes.py`.

Every test builds a throwaway git repository in `tmp_path` and runs the
script as CI does, in a child process. Git is hermetic: the global and
system configuration are ignored and the identity is set by the test.

The file is ordered constants, classes, functions, then tests.
"""

import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[3] / "scripts"
CHECK = SCRIPT / "check_test_changes.py"
TEST_A = "tests/unit/test_a.py"
TEST_B = "tests/unit/test_b.py"
ONE = "def test_one() -> None:\n    assert True\n"
TWO = "def test_two() -> None:\n    assert True\n"
METHOD = "class TestThing:\n    def test_method(self) -> None:\n        pass\n"
SKIPPED = "import pytest\n\n\n@pytest.mark.skip\n" + ONE
NEW_SKIPS = (
    "import pytest\n\n\n@pytest.mark.skip\n" + ONE,
    'import pytest\n\n\n@pytest.mark.skip(reason="later")\n' + ONE,
    'import pytest\n\n\n@pytest.mark.skipif(True, reason="x")\n' + ONE,
    "import pytest\n\n\n@pytest.mark.xfail\n" + ONE,
    "import pytest\n\npytestmark = pytest.mark.skip\n\n\n" + ONE,
    "import pytest\n\nCASES = [pytest.param(1, marks=pytest.mark.xfail)]\n"
    + ONE,
    'import pytest\n\n\ndef test_one() -> None:\n    pytest.skip("x")\n',
    'import pytest\n\n\ndef test_one() -> None:\n    pytest.xfail("x")\n',
    'import pytest\n\npytest.importorskip("yaml")\n\n\n' + ONE,
)


@dataclass(frozen=True, slots=True)
class Repo:
    """
    A temporary git repository.

    :ivar Path root: Its working tree.
    """

    root: Path

    def git(self, *args: str) -> str:
        """
        Run git in the repository.

        :param str args: The git arguments.
        :returns: The standard output, stripped.
        :rtype: str
        """
        done = subprocess.run(
            ["git", *args],
            cwd=self.root,
            env=git_environment(self.root),
            capture_output=True,
            text=True,
            check=True,
        )
        return done.stdout.strip()

    def commit(
        self, files: dict[str, str | None], message: str = "change"
    ) -> str:
        """
        Write or delete files and commit them.

        :param dict files: Path to new text, or None to delete the file.
        :param str message: The full commit message.
        :returns: The commit id.
        :rtype: str
        """
        for name, text in files.items():
            path = self.root / name
            if text is None:
                path.unlink()
                continue
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        self.git("add", "--all")
        self.git("commit", "--quiet", "--allow-empty", "-m", message)
        return self.git("rev-parse", "HEAD")

    def check(self, *args: str) -> subprocess.CompletedProcess[str]:
        """
        Run the script in the repository.

        :param str args: The script arguments.
        :returns: The finished process.
        :rtype: subprocess.CompletedProcess[str]
        """
        return subprocess.run(
            [sys.executable, str(CHECK), *args],
            cwd=self.root,
            env=git_environment(self.root),
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )


def git_environment(home: Path) -> dict[str, str]:
    """
    Build an environment where git reads no outside configuration.

    :param Path home: The folder used as HOME.
    :returns: The environment.
    :rtype: dict[str, str]
    """
    return {
        "PATH": os.environ["PATH"],
        "HOME": str(home),
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_AUTHOR_NAME": "Test",
        "GIT_AUTHOR_EMAIL": "test@example.invalid",
        "GIT_COMMITTER_NAME": "Test",
        "GIT_COMMITTER_EMAIL": "test@example.invalid",
    }


def make_repo(tmp_path: Path, files: dict[str, str | None]) -> Repo:
    """
    Build a repository with `files` on `main` and a checked out branch.

    :param Path tmp_path: The test's temporary folder.
    :param dict files: The files of the first commit.
    :returns: The repository, on the branch `work`.
    :rtype: Repo
    """
    root = tmp_path / "repo"
    root.mkdir()
    repo = Repo(root)
    repo.git("init", "--quiet", "--initial-branch=main")
    repo.commit(files, "base")
    repo.git("checkout", "--quiet", "-b", "work")
    return repo


def test_new_tests_and_quoted_skips_pass(tmp_path: Path) -> None:
    """
    Adding tests, or naming a skip inside a string, is not a violation.

    :param Path tmp_path: The test's temporary folder.
    :returns: Nothing. Passes when the script exits 0.
    :rtype: None
    """
    repo = make_repo(tmp_path, {TEST_A: ONE})
    repo.commit({TEST_A: ONE + TWO + 'TEXT = "pytest.mark.skip"\n'})

    done = repo.check("--base", "main")

    assert done.returncode == 0, done.stdout + done.stderr


@pytest.mark.parametrize("removed", [TWO, METHOD])
def test_removed_test_function_fails(tmp_path: Path, removed: str) -> None:
    """
    A test function or method that disappears is reported.

    :param Path tmp_path: The test's temporary folder.
    :param str removed: The source that the branch deletes.
    :returns: Nothing. Passes when the exit is 1 and the output names the
        function, the file and the trailer.
    :rtype: None
    """
    repo = make_repo(tmp_path, {TEST_A: ONE + removed})
    repo.commit({TEST_A: ONE})

    done = repo.check("--base", "main")

    assert done.returncode == 1
    name = "test_two" if removed == TWO else "test_method"
    assert name in done.stdout
    assert TEST_A in done.stdout
    assert "Test-change:" in done.stdout


def test_function_moved_to_another_file_passes(tmp_path: Path) -> None:
    """
    A test moved between files still exists, so it is not a violation.

    :param Path tmp_path: The test's temporary folder.
    :returns: Nothing. Passes when the script exits 0.
    :rtype: None
    """
    repo = make_repo(tmp_path, {TEST_A: ONE + TWO})
    repo.commit({TEST_A: ONE, TEST_B: TWO})

    done = repo.check("--base", "main")

    assert done.returncode == 0, done.stdout


def test_renamed_file_keeps_its_tests_and_skips(tmp_path: Path) -> None:
    """
    A file rename removes no test and adds no skip.

    :param Path tmp_path: The test's temporary folder.
    :returns: Nothing. Passes when the script exits 0.
    :rtype: None
    """
    repo = make_repo(tmp_path, {TEST_A: SKIPPED + TWO})
    repo.commit({TEST_A: None, TEST_B: SKIPPED + TWO})

    done = repo.check("--base", "main")

    assert done.returncode == 0, done.stdout


def test_deleted_test_file_fails(tmp_path: Path) -> None:
    """
    Deleting a test file removes its tests.

    :param Path tmp_path: The test's temporary folder.
    :returns: Nothing. Passes when the exit is 1 and the test is named.
    :rtype: None
    """
    repo = make_repo(tmp_path, {TEST_A: ONE, TEST_B: TWO})
    repo.commit({TEST_B: None})

    done = repo.check("--base", "main")

    assert done.returncode == 1
    assert "test_two" in done.stdout


def test_one_of_two_same_named_tests_removed_fails(tmp_path: Path) -> None:
    """
    Names are counted, so a namesake elsewhere does not hide a removal.

    :param Path tmp_path: The test's temporary folder.
    :returns: Nothing. Passes when the exit is 1.
    :rtype: None
    """
    repo = make_repo(tmp_path, {TEST_A: ONE, TEST_B: ONE})
    repo.commit({TEST_B: None})

    done = repo.check("--base", "main")

    assert done.returncode == 1


@pytest.mark.parametrize("source", NEW_SKIPS)
def test_new_skip_or_xfail_fails(tmp_path: Path, source: str) -> None:
    """
    Each way of skipping or expecting failure is reported when added.

    :param Path tmp_path: The test's temporary folder.
    :param str source: The new content of the test file.
    :returns: Nothing. Passes when the exit is 1 and the file is named.
    :rtype: None
    """
    repo = make_repo(tmp_path, {TEST_A: ONE})
    repo.commit({TEST_A: source})

    done = repo.check("--base", "main")

    assert done.returncode == 1, done.stdout + done.stderr
    assert TEST_A in done.stdout


def test_skip_that_already_existed_passes(tmp_path: Path) -> None:
    """
    Editing a file that already had a skip is not a violation.

    :param Path tmp_path: The test's temporary folder.
    :returns: Nothing. Passes when the script exits 0.
    :rtype: None
    """
    repo = make_repo(tmp_path, {TEST_A: SKIPPED})
    repo.commit({TEST_A: SKIPPED + TWO})

    done = repo.check("--base", "main")

    assert done.returncode == 0, done.stdout


def test_trailer_accepts_and_prints_the_reason(tmp_path: Path) -> None:
    """
    A `Test-change:` trailer on the commit that touched the file accepts.

    :param Path tmp_path: The test's temporary folder.
    :returns: Nothing. Passes when the exit is 0 and the reason is shown.
    :rtype: None
    """
    repo = make_repo(tmp_path, {TEST_A: ONE + TWO})
    repo.commit(
        {TEST_A: ONE},
        "drop\n\nTest-change: the feature is gone\n"
        "Co-Authored-By: A <a@example.invalid>",
    )

    done = repo.check("--base", "main")

    assert done.returncode == 0, done.stdout
    assert "the feature is gone" in done.stdout


@pytest.mark.parametrize(
    "message",
    [
        "drop\n\nTest-change:",
        "drop\n\nTest-change: in the body\n\nThe last paragraph.",
    ],
)
def test_empty_or_misplaced_trailer_fails(
    tmp_path: Path, message: str
) -> None:
    """
    Only a real git trailer with a reason counts.

    :param Path tmp_path: The test's temporary folder.
    :param str message: A commit message without a valid trailer.
    :returns: Nothing. Passes when the exit is 1.
    :rtype: None
    """
    repo = make_repo(tmp_path, {TEST_A: ONE + TWO})
    repo.commit({TEST_A: ONE}, message)

    done = repo.check("--base", "main")

    assert done.returncode == 1


def test_trailer_on_a_commit_of_another_file_fails(tmp_path: Path) -> None:
    """
    A trailer does not cover files its commit did not touch.

    :param Path tmp_path: The test's temporary folder.
    :returns: Nothing. Passes when the exit is 1.
    :rtype: None
    """
    repo = make_repo(tmp_path, {TEST_A: ONE + TWO})
    repo.commit({TEST_A: ONE})
    repo.commit({TEST_B: ONE}, "add\n\nTest-change: unrelated")

    done = repo.check("--base", "main")

    assert done.returncode == 1


@pytest.mark.parametrize(
    ("message", "code"),
    [("drop\n\nTest-change: obsolete", 0), ("drop", 1)],
)
def test_pull_request_merge_commit_as_head(
    tmp_path: Path, message: str, code: int
) -> None:
    """
    CI checks out a merge of the branch into `main`: trailers are found.

    :param Path tmp_path: The test's temporary folder.
    :param str message: The message of the branch commit.
    :param int code: The expected exit code.
    :returns: Nothing. Passes when the exit code is `code`.
    :rtype: None
    """
    repo = make_repo(tmp_path, {TEST_A: ONE + TWO})
    repo.commit({TEST_A: ONE}, message)
    repo.git("checkout", "--quiet", "main")
    base = repo.commit({"notes.txt": "x"}, "main moved")
    repo.git("merge", "--quiet", "--no-ff", "-m", "Merge work", "work")

    done = repo.check("--base", base)

    assert done.returncode == code, done.stdout + done.stderr


def test_default_base_is_origin_main(tmp_path: Path) -> None:
    """
    Without `--base` the script compares with `origin/main`.

    :param Path tmp_path: The test's temporary folder.
    :returns: Nothing. Passes when the removal is found.
    :rtype: None
    """
    repo = make_repo(tmp_path, {TEST_A: ONE + TWO})
    repo.git("update-ref", "refs/remotes/origin/main", "main")
    repo.commit({TEST_A: ONE})

    done = repo.check()

    assert done.returncode == 1, done.stdout + done.stderr


def test_unknown_base_exits_2(tmp_path: Path) -> None:
    """
    A base that does not resolve is an error, never a silent pass.

    :param Path tmp_path: The test's temporary folder.
    :returns: Nothing. Passes when the exit is 2 and the base is named.
    :rtype: None
    """
    repo = make_repo(tmp_path, {TEST_A: ONE})

    done = repo.check("--base", "no-such-ref")

    assert done.returncode == 2
    assert "no-such-ref" in done.stderr


def test_unparseable_test_file_exits_2(tmp_path: Path) -> None:
    """
    A test file that cannot be read as Python is an error.

    :param Path tmp_path: The test's temporary folder.
    :returns: Nothing. Passes when the exit is 2 and the file is named.
    :rtype: None
    """
    repo = make_repo(tmp_path, {TEST_A: ONE})
    repo.commit({TEST_A: "def broken(:\n"})

    done = repo.check("--base", "main")

    assert done.returncode == 2
    assert TEST_A in done.stderr


def test_one_of_two_namesakes_in_one_file_fails(tmp_path: Path) -> None:
    """
    Two methods of one name in one file are counted separately.

    :param Path tmp_path: The test's temporary folder.
    :returns: Nothing. Passes when the exit is 1.
    :rtype: None
    """
    other = METHOD.replace("TestThing", "TestOther")
    repo = make_repo(tmp_path, {TEST_A: METHOD + other})
    repo.commit({TEST_A: METHOD})

    done = repo.check("--base", "main")

    assert done.returncode == 1, done.stdout + done.stderr


def test_test_added_to_main_later_is_not_a_removal(tmp_path: Path) -> None:
    """
    The branch is compared with the merge-base, not with the base tip.

    :param Path tmp_path: The test's temporary folder.
    :returns: Nothing. Passes when the script exits 0.
    :rtype: None
    """
    repo = make_repo(tmp_path, {TEST_A: ONE})
    repo.commit({TEST_B: TWO})
    repo.git("checkout", "--quiet", "main")
    repo.commit({TEST_A: ONE + METHOD}, "main moved")
    repo.git("checkout", "--quiet", "work")

    done = repo.check("--base", "main")

    assert done.returncode == 0, done.stdout + done.stderr


def test_several_edited_renames_keep_their_skips(tmp_path: Path) -> None:
    """
    Renames are followed with no limit on how many files moved.

    :param Path tmp_path: The test's temporary folder.
    :returns: Nothing. Passes when the script exits 0.
    :rtype: None
    """
    other = SKIPPED.replace("test_one", "test_other") + METHOD
    repo = make_repo(tmp_path, {TEST_A: SKIPPED + TWO, TEST_B: other})
    moved: dict[str, str | None] = {
        TEST_A: None,
        TEST_B: None,
        "tests/unit/test_c.py": SKIPPED + TWO + "# moved\n",
        "tests/unit/test_d.py": other + "# moved\n",
    }
    repo.commit(moved)

    done = repo.check("--base", "main")

    assert done.returncode == 0, done.stdout + done.stderr


def test_removed_async_test_fails(tmp_path: Path) -> None:
    """
    An `async def` test counts as a test.

    :param Path tmp_path: The test's temporary folder.
    :returns: Nothing. Passes when the exit is 1.
    :rtype: None
    """
    repo = make_repo(tmp_path, {TEST_A: ONE + "async " + TWO})
    repo.commit({TEST_A: ONE})

    done = repo.check("--base", "main")

    assert done.returncode == 1, done.stdout + done.stderr


def test_second_skip_in_a_file_fails(tmp_path: Path) -> None:
    """
    A file that already had a skip cannot gain another one.

    :param Path tmp_path: The test's temporary folder.
    :returns: Nothing. Passes when the exit is 1.
    :rtype: None
    """
    repo = make_repo(tmp_path, {TEST_A: SKIPPED})
    repo.commit({TEST_A: SKIPPED + "\n\n@pytest.mark.skip\n" + TWO})

    done = repo.check("--base", "main")

    assert done.returncode == 1, done.stdout + done.stderr


def test_trailer_still_counts_after_a_later_rename(tmp_path: Path) -> None:
    """
    The commits of both names of a renamed file are searched.

    :param Path tmp_path: The test's temporary folder.
    :returns: Nothing. Passes when the script exits 0.
    :rtype: None
    """
    kept = ONE + METHOD
    repo = make_repo(tmp_path, {TEST_A: kept + TWO})
    repo.commit({TEST_A: kept}, "drop\n\nTest-change: obsolete")
    repo.commit({TEST_A: None, TEST_B: kept})

    done = repo.check("--base", "main")

    assert done.returncode == 0, done.stdout + done.stderr


def test_trailer_only_on_a_merge_commit_fails(tmp_path: Path) -> None:
    """
    A merge commit's trailer does not count, even if it touched the file.

    :param Path tmp_path: The test's temporary folder.
    :returns: Nothing. Passes when the exit is 1.
    :rtype: None
    """
    repo = make_repo(tmp_path, {TEST_A: ONE + TWO})
    repo.git("checkout", "--quiet", "-b", "side")
    repo.commit({TEST_A: ONE + TWO + "# side\n"})
    repo.git("checkout", "--quiet", "work")
    repo.commit({"notes.txt": "x"})
    repo.git("merge", "--quiet", "--no-ff", "--no-commit", "side")
    repo.commit({TEST_A: ONE}, "Merge side\n\nTest-change: in the merge")

    done = repo.check("--base", "main")

    assert done.returncode == 1, done.stdout + done.stderr


def test_reason_on_a_merged_side_branch_counts(tmp_path: Path) -> None:
    """
    A side commit explains a removal that the branch also made itself.

    :param Path tmp_path: The test's temporary folder.
    :returns: Nothing. Passes when the exit is 0 and the reason is shown.
    :rtype: None
    """
    repo = make_repo(tmp_path, {TEST_A: ONE + TWO})
    repo.git("checkout", "--quiet", "-b", "side")
    repo.commit({TEST_A: ONE}, "drop\n\nTest-change: side reason")
    repo.git("checkout", "--quiet", "work")
    repo.commit({TEST_A: ONE}, "drop too")
    repo.git("merge", "--quiet", "--no-ff", "-m", "Merge side", "side")

    done = repo.check("--base", "main")

    assert done.returncode == 0, done.stdout + done.stderr
    assert "side reason" in done.stdout


def test_glob_characters_in_a_path_are_literal(tmp_path: Path) -> None:
    """
    `test_[a].py` does not take the trailers of `test_a.py`.

    :param Path tmp_path: The test's temporary folder.
    :returns: Nothing. Passes when the exit is 1.
    :rtype: None
    """
    bracketed = "tests/unit/test_[a].py"
    repo = make_repo(tmp_path, {bracketed: ONE + TWO, TEST_A: METHOD})
    repo.commit({bracketed: ONE})
    repo.commit({TEST_A: METHOD + "# x\n"}, "edit\n\nTest-change: other")

    done = repo.check("--base", "main")

    assert done.returncode == 1, done.stdout + done.stderr


def test_trailer_older_than_the_branch_does_not_count(tmp_path: Path) -> None:
    """
    Only the commits after the merge-base can justify a change.

    :param Path tmp_path: The test's temporary folder.
    :returns: Nothing. Passes when the exit is 1.
    :rtype: None
    """
    repo = make_repo(tmp_path, {TEST_B: ONE})
    repo.git("checkout", "--quiet", "main")
    repo.commit({TEST_A: ONE + TWO}, "add\n\nTest-change: old reason")
    repo.git("checkout", "--quiet", "-B", "work")
    repo.commit({TEST_A: ONE})

    done = repo.check("--base", "main")

    assert done.returncode == 1, done.stdout + done.stderr


def test_each_violation_needs_its_own_reason(tmp_path: Path) -> None:
    """
    Explaining one removal does not explain another in a different file.

    :param Path tmp_path: The test's temporary folder.
    :returns: Nothing. Passes when the exit is 1 and one removal of each
        kind, accepted and rejected, is printed.
    :rtype: None
    """
    repo = make_repo(tmp_path, {TEST_A: ONE, TEST_B: TWO})
    repo.commit({TEST_A: None}, "drop a\n\nTest-change: obsolete")
    repo.commit({TEST_B: None}, "drop b")

    done = repo.check("--base", "main")

    assert done.returncode == 1, done.stdout + done.stderr
    assert "accepted: removed test test_one" in done.stdout
    assert "VIOLATION: removed test test_two" in done.stdout


def test_every_reason_of_a_commit_is_printed(tmp_path: Path) -> None:
    """
    Two `Test-change:` lines on one commit are both shown.

    :param Path tmp_path: The test's temporary folder.
    :returns: Nothing. Passes when the exit is 0 and both reasons appear.
    :rtype: None
    """
    repo = make_repo(tmp_path, {TEST_A: ONE + TWO})
    repo.commit(
        {TEST_A: ONE},
        "drop\n\nTest-change: first reason\nTest-change: second reason",
    )

    done = repo.check("--base", "main")

    assert done.returncode == 0, done.stdout + done.stderr
    assert "first reason" in done.stdout
    assert "second reason" in done.stdout


def test_deleted_contract_test_fails(tmp_path: Path) -> None:
    """
    All of `tests/` is checked, not only the unit tests.

    :param Path tmp_path: The test's temporary folder.
    :returns: Nothing. Passes when the exit is 1.
    :rtype: None
    """
    contract = "tests/contracts/test_port.py"
    repo = make_repo(tmp_path, {contract: ONE})
    repo.commit({contract: None})

    done = repo.check("--base", "main")

    assert done.returncode == 1, done.stdout + done.stderr


def test_help_shows_the_summary_line(tmp_path: Path) -> None:
    """
    `--help` describes the script with the first line of its docstring.

    :param Path tmp_path: The test's temporary folder.
    :returns: Nothing. Passes when the exit is 0 and the line is shown.
    :rtype: None
    """
    repo = make_repo(tmp_path, {TEST_A: ONE})

    done = repo.check("--help")

    assert done.returncode == 0
    assert "Fail a branch that removes or skips" in done.stdout
