"""
Fail a branch that removes or skips tests without giving a reason.

Standard library only: run it with `python3`, no virtual environment. It
compares `tests/**/*.py` at the merge-base of `--base` and `--head` with
the same files at `--head`, and reports:

- a `def test_*` function or method that no longer exists anywhere under
  `tests/` (names are counted, so moving a test or renaming a file is
  fine);
- a file with more skips or xfails than before: `pytest.mark.skip`,
  `skipif`, `xfail`, `pytest.skip()`, `pytest.xfail()` and
  `pytest.importorskip()` (renames are followed).

A violation is accepted when a non-merge commit of the branch that touched
the file has a `Test-change: <reason>` git trailer. Exit 0 means clean or
accepted, 1 means violations, 2 means the check could not run.

What it does NOT catch: a removed `parametrize` case; a weakened or
removed assert, or an emptied test body; a test renamed out of pytest's
file or class patterns, or disabled with `collect_ignore`, `-k`, a marker
deselection or `__test__ = False`; an early `return`; `unittest` skips; a
skip reached through an alias (`from pytest import skip`, or reusing a
`skipif` object defined earlier); one skip swapped for another in the same
file; uncommitted changes. A change to this script or to the CI step is
judged by the changed version, so a reviewer must read such a diff. A file
rewritten so much that git no longer sees the rename counts all its skips
as new.

The file is ordered constants, classes, then functions.
"""

import argparse
import ast
import subprocess
import sys
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

TESTS_DIR = "tests"
TRAILER = "Test-change"
EXIT_CLEAN = 0
EXIT_VIOLATIONS = 1
EXIT_ERROR = 2


class CheckError(Exception):
    """
    The check could not run, so nothing can be said about the branch.
    """


@dataclass(frozen=True, slots=True)
class Commits:
    """
    The two commits compared.

    :ivar Path root: The top folder of the repository.
    :ivar str base: The merge-base commit id.
    :ivar str head: The head commit id.
    """

    root: Path
    base: str
    head: str


@dataclass(frozen=True, slots=True)
class Facts:
    """
    What one version of a test file holds.

    :ivar Counter names: How many test functions of each name.
    :ivar int skips: How many skips and xfails.
    """

    names: Counter[str] = field(default_factory=Counter)
    skips: int = 0


@dataclass(frozen=True, slots=True)
class Change:
    """
    One changed file, before and after.

    :ivar tuple paths: Its path, or the old and the new one if renamed.
    :ivar Facts before: The facts at the merge-base.
    :ivar Facts after: The facts at the head.
    """

    paths: tuple[str, ...]
    before: Facts
    after: Facts


@dataclass(frozen=True, slots=True)
class Violation:
    """
    One removal or new skip.

    :ivar str what: What happened, for people.
    :ivar tuple paths: The files whose commits may justify it.
    """

    what: str
    paths: tuple[str, ...]


def main(argv: Sequence[str] | None = None) -> int:
    """
    Run the check and print the result.

    :param Sequence[str] | None argv: The arguments, or None for the real
        command line.
    :returns: The exit code.
    :rtype: int
    """
    args = parse_arguments(argv)
    try:
        commits = resolve_commits(args.base, args.head)
        changes = read_changes(commits)
        violations = removed_tests(changes) + added_skips(changes)
        return report(commits, violations)
    except CheckError as error:
        print(f"test-changes: cannot check: {error}", file=sys.stderr)
        return EXIT_ERROR


def parse_arguments(argv: Sequence[str] | None) -> argparse.Namespace:
    """
    Parse the command line.

    :param Sequence[str] | None argv: The arguments.
    :returns: The `base` and `head` references.
    :rtype: argparse.Namespace
    """
    summary = __doc__.strip().split("\n", 1)[0]
    parser = argparse.ArgumentParser(description=summary)
    parser.add_argument("--base", default="origin/main")
    parser.add_argument("--head", default="HEAD")
    return parser.parse_args(argv)


def resolve_commits(base: str, head: str) -> Commits:
    """
    Find the repository, the head and the merge-base.

    :param str base: The base reference.
    :param str head: The head reference.
    :returns: The commits to compare.
    :rtype: Commits
    :raises CheckError: If a reference or the merge-base does not resolve.
    """
    top = git(Path.cwd(), "rev-parse", "--show-toplevel")
    root = Path(decode(top).rstrip("\n"))
    head_id = commit_id(root, head)
    base_id = commit_id(root, base)
    merge_base = git(root, "merge-base", base_id, head_id)
    return Commits(root, decode(merge_base).strip(), head_id)


def commit_id(root: Path, reference: str) -> str:
    """
    Resolve a reference to a commit id.

    :param Path root: The repository.
    :param str reference: A branch, tag or commit.
    :returns: The full commit id.
    :rtype: str
    :raises CheckError: If it names no commit.
    """
    wanted = f"{reference}^{{commit}}"
    try:
        found = git(root, "rev-parse", "--verify", "--end-of-options", wanted)
    except CheckError as error:
        raise CheckError(f"unknown commit {reference!r}") from error
    return decode(found).strip()


def git(root: Path, *args: str) -> bytes:
    """
    Run git and return what it printed.

    :param Path root: The folder to run in.
    :param str args: The git arguments.
    :returns: The standard output.
    :rtype: bytes
    :raises CheckError: If git fails.
    """
    done = subprocess.run(
        ["git", *args], cwd=root, capture_output=True, check=False
    )
    if done.returncode != 0:
        detail = decode(done.stderr).strip()
        raise CheckError(f"git {args[0]} failed: {detail}")
    return done.stdout


def decode(raw: bytes) -> str:
    """
    Decode git output, keeping any odd byte of a path.

    :param bytes raw: The output.
    :returns: The text.
    :rtype: str
    """
    return raw.decode("utf-8", errors="surrogateescape")


def read_changes(commits: Commits) -> list[Change]:
    """
    Read the facts of every test file the branch changed.

    Unchanged files count the same on both sides, so they are not read.

    :param Commits commits: The commits to compare.
    :returns: One entry per changed file.
    :rtype: list[Change]
    :raises CheckError: If git fails or a file is not valid Python.
    """
    output = git(
        commits.root,
        "diff",
        "--name-status",
        "-z",
        "--find-renames",
        "-l0",
        commits.base,
        commits.head,
        "--",
        TESTS_DIR,
    )
    changes = []
    for old, new in parse_name_status(decode(output)):
        paths = tuple(dict.fromkeys(p for p in (old, new) if p))
        before = read_facts(commits.root, commits.base, old)
        after = read_facts(commits.root, commits.head, new)
        changes.append(Change(paths, before, after))
    return changes


def parse_name_status(output: str) -> list[tuple[str, str]]:
    """
    Split `git diff --name-status -z` output.

    :param str output: The NUL separated output.
    :returns: `(old path, new path)`; a missing side is empty.
    :rtype: list[tuple[str, str]]
    """
    fields = iter(output.split("\0"))
    entries = []
    for status in fields:
        if not status:
            continue
        path = next(fields)
        if status.startswith(("R", "C")):
            new = next(fields)
            old = path if status.startswith("R") else ""
        else:
            old = "" if status == "A" else path
            new = "" if status == "D" else path
        entries.append((old, new))
    return entries


def read_facts(root: Path, revision: str, path: str) -> Facts:
    """
    Read one version of a file.

    :param Path root: The repository.
    :param str revision: The commit id.
    :param str path: The file, or empty when this side has none.
    :returns: Its facts; empty for no file or a file that is not Python.
    :rtype: Facts
    :raises CheckError: If git fails or the file is not valid Python.
    """
    if not path.endswith(".py"):
        return Facts()
    source = git(root, "cat-file", "blob", f"{revision}:{path}")
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError) as error:
        where = f"{path} at {revision[:10]}"
        raise CheckError(f"cannot parse {where}: {error}") from error
    nodes = list(ast.walk(tree))
    names = Counter(
        node.name
        for node in nodes
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
        if node.name.startswith("test_")
    )
    return Facts(names, sum(map(is_skip, nodes)))


def is_skip(node: ast.AST) -> bool:
    """
    Say whether a node is a skip or an xfail.

    :param ast.AST node: Any node of a test file.
    :returns: True for a `pytest.mark` skip marker or a skipping call.
    :rtype: bool
    """
    markers = ("skip", "skipif", "xfail")
    calls = ("skip", "xfail", "importorskip")
    match node:
        case ast.Attribute(
            value=ast.Attribute(value=ast.Name(id="pytest"), attr="mark"),
            attr=name,
        ):
            return name in markers
        case ast.Call(
            func=ast.Attribute(value=ast.Name(id="pytest"), attr=name)
        ):
            return name in calls
    return False


def removed_tests(changes: list[Change]) -> list[Violation]:
    """
    Find the test functions that exist nowhere any more.

    :param list[Change] changes: The changed files.
    :returns: One violation per lost name.
    :rtype: list[Violation]
    """
    before: Counter[str] = Counter()
    after: Counter[str] = Counter()
    for change in changes:
        before.update(change.before.names)
        after.update(change.after.names)
    lost = before - after
    violations = []
    for name, count in sorted(lost.items()):
        paths = tuple(
            path
            for change in changes
            if change.before.names[name] > change.after.names[name]
            for path in change.paths
        )
        what = f"removed test {name} (x{count}) from {', '.join(paths)}"
        violations.append(Violation(what, paths))
    return violations


def added_skips(changes: list[Change]) -> list[Violation]:
    """
    Find the files with more skips than before.

    :param list[Change] changes: The changed files.
    :returns: One violation per such file.
    :rtype: list[Violation]
    """
    violations = []
    for change in changes:
        added = change.after.skips - change.before.skips
        if added > 0:
            what = f"added {added} skip/xfail in {change.paths[-1]}"
            violations.append(Violation(what, change.paths))
    return violations


def report(commits: Commits, violations: list[Violation]) -> int:
    """
    Print each violation as accepted or not.

    :param Commits commits: The commits compared.
    :param list[Violation] violations: What was found.
    :returns: The exit code.
    :rtype: int
    :raises CheckError: If git fails.
    """
    rejected = 0
    for violation in violations:
        reasons = trailer_reasons(commits, violation.paths)
        if reasons:
            print(f"accepted: {violation.what}")
            for reason in reasons:
                print(f"  {TRAILER}: {reason}")
        else:
            rejected += 1
            print(f"VIOLATION: {violation.what}")
    if rejected:
        print(how_to_accept(rejected))
        return EXIT_VIOLATIONS
    print(f"test-changes: OK ({len(violations)} accepted)")
    return EXIT_CLEAN


def trailer_reasons(commits: Commits, paths: tuple[str, ...]) -> list[str]:
    """
    Collect the reasons given by the commits that touched some files.

    :param Commits commits: The commits compared.
    :param tuple[str, ...] paths: The files.
    :returns: `reason (commit id)` for each non-empty trailer.
    :rtype: list[str]
    :raises CheckError: If git fails.
    """
    separator = "%x1f"
    trailers = f"key={TRAILER},valueonly,unfold,separator={separator}"
    output = git(
        commits.root,
        "--literal-pathspecs",
        "log",
        "--no-merges",
        "--full-history",
        f"--format=%x1e%h{separator}%(trailers:{trailers})",
        f"{commits.base}..{commits.head}",
        "--",
        *paths,
    )
    reasons = []
    for record in decode(output).split("\x1e")[1:]:
        commit, *values = record.rstrip("\n").split("\x1f")
        reasons += [
            f"{value.strip()} ({commit})" for value in values if value.strip()
        ]
    return reasons


def how_to_accept(rejected: int) -> str:
    """
    Explain how to justify a test change.

    :param int rejected: The number of violations without a reason.
    :returns: The help text.
    :rtype: str
    """
    return (
        f"\ntest-changes: {rejected} without a reason. Restore the test, or,"
        " if the change is intended,\nadd this git trailer to a commit of"
        " the branch that touched the file (last paragraph\nof the message,"
        " next to Co-Authored-By, no blank line between):\n\n"
        f"    {TRAILER}: <why this test is removed or skipped>"
    )


if __name__ == "__main__":
    sys.exit(main())
