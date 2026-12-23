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
