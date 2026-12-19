"""Edge tests shared by both `connect --write` commands.

Paths with `~`, the default Copilot location per platform, files that
cannot be written, the exact summary lines and the backup names. Every file
lives under a pytest temp directory; HOME and the working directory are
moved there, so nothing real is read or written. An in-memory registry
replaces `models.yaml`.

The file is ordered constants, functions, then tests.
"""

import os
import re
import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner, Result

from crisol.entrypoints.cli.main import app
from crisol.infrastructure.files import safe_write as safe_module
from tests.unit.entrypoints.cli.test_connect import install
from tests.unit.entrypoints.cli.test_connect_copilot_write import (
    FILE as COPILOT_FILE,
)
from tests.unit.entrypoints.cli.test_connect_copilot_write import (
    real_text,
)
from tests.unit.entrypoints.cli.test_connect_write import (
    BASE_NAME,
    OLD_TEXT,
    OTHER_NAME,
)

RUNNER = CliRunner()
STAMP = "20260101-000000"
COPILOT = "copilot"
CONTINUE = "continue"
COMMANDS = (CONTINUE, COPILOT)
NO_CHANGE = "the file was not changed"
STAMP_SHAPE = re.compile(r"\d{8}-\d{6}")
SKIP_CONTINUE = "skipped (name exists; --yes replaces)"
SKIP_COPILOT = "skipped (id exists; --yes replaces)"
PLATFORM_CASES = (
    ("win32", "code", "appdata", "Code"),
    ("win32", "insiders", "appdata", "Code - Insiders"),
    ("win32", "vscodium", "appdata", "VSCodium"),
    ("darwin", "code", "home/Library/Application Support", "Code"),
    (
        "darwin",
        "insiders",
        "home/Library/Application Support",
        "Code - Insiders",
    ),
    ("darwin", "vscodium", "home/Library/Application Support", "VSCodium"),
    ("linux", "code", "xdg", "Code"),
    ("linux", "insiders", "xdg", "Code - Insiders"),
    ("linux", "vscodium", "home/.config", "VSCodium"),
)


def sandbox(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """
    Install the registry, move HOME and the cwd into a scratch folder.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: A scratch directory.
    :returns: The fake home directory.
    :rtype: Path
    """
    install(monkeypatch)
    home = tmp_path / "home"
    work = tmp_path / "work"
    home.mkdir()
    work.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    monkeypatch.delenv("APPDATA", raising=False)
    monkeypatch.chdir(work)
    return home


def run(command: str, path: Path, *extra: str) -> Result:
    """
    Run `connect <command> --write --path <path>`.

    :param str command: "continue" or "copilot".
    :param Path path: The target.
    :param str extra: More options.
    :returns: The runner result.
    :rtype: Result
    """
    args = ["connect", command, "--write", "--path", str(path), *extra]
    return RUNNER.invoke(app, args)


def seed(command: str, target: Path) -> str:
    """
    Write an existing file for a command, with the models of a user.

    :param str command: "continue" or "copilot".
    :param Path target: The file to write.
    :returns: The text written.
    :rtype: str
    """
    text = OLD_TEXT if command == CONTINUE else real_text()
    target.write_text(text)
    return text


def file_name(command: str) -> str:
    """
    Name the file a command edits.

    :param str command: "continue" or "copilot".
    :returns: The file name.
    :rtype: str
    """
    return "config.yaml" if command == CONTINUE else COPILOT_FILE


@pytest.mark.parametrize("command", COMMANDS)
def test_a_tilde_path_is_expanded_to_home(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, command: str
) -> None:
    """
    Check `--path ~/x/file` lands under HOME and not in the cwd.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: A scratch directory.
    :param str command: The command under test.
    :returns: Nothing; a pass means the file is under the fake home and the
        working directory is still empty.
    :rtype: None
    """
    home = sandbox(monkeypatch, tmp_path)
    result = run(command, Path("~/x") / file_name(command))
    assert result.exit_code == 0
    assert (home / "x" / file_name(command)).is_file()
    assert list(Path.cwd().iterdir()) == []


@pytest.mark.parametrize(
    ("platform", "editor", "base", "folder"), PLATFORM_CASES
)
def test_the_default_copilot_path_follows_platform_and_editor(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    platform: str,
    editor: str,
    base: str,
    folder: str,
) -> None:
    """
    Check the default target per platform, environment and `--editor`.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: A scratch directory.
    :param str platform: The faked `sys.platform`.
    :param str editor: The `--editor` value.
    :param str base: The expected config dir, relative to `tmp_path`;
        "appdata" and "xdg" also set the matching variable.
    :param str folder: The expected edition folder.
    :returns: Nothing; a pass means the file is created exactly there.
    :rtype: None
    """
    sandbox(monkeypatch, tmp_path)
    monkeypatch.setattr(sys, "platform", platform)
    if base == "appdata":
        monkeypatch.setenv("APPDATA", str(tmp_path / "appdata"))
    if base == "xdg":
        monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    args = ["connect", COPILOT, "--write", "--editor", editor]
    result = RUNNER.invoke(app, args)
    assert result.exit_code == 0
    expected = tmp_path / base / folder / "User" / COPILOT_FILE
    assert expected.is_file()
    assert sorted(p.name for p in tmp_path.rglob(COPILOT_FILE)) == [
        COPILOT_FILE
    ]


@pytest.mark.parametrize("command", COMMANDS)
def test_a_directory_as_the_target_is_a_usage_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, command: str
) -> None:
    """
    Check a directory given as `--path` is refused before any write.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: A scratch directory.
    :param str command: The command under test.
    :returns: Nothing; a pass means exit 2, no traceback, nothing created.
    :rtype: None
    """
    sandbox(monkeypatch, tmp_path)
    target = tmp_path / "folder"
    target.mkdir()
    result = run(command, target)
    assert result.exit_code == 2
    assert "Traceback" not in result.output
    assert list(target.iterdir()) == []


@pytest.mark.parametrize("command", COMMANDS)
def test_a_parent_that_is_a_file_exits_1_with_the_path(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, command: str
) -> None:
    """
    Check a target that cannot be created gives one clean error line.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: A scratch directory.
    :param str command: The command under test.
    :returns: Nothing; a pass means exit 1, the path first, the closing
        words, no traceback.
    :rtype: None
    """
    sandbox(monkeypatch, tmp_path)
    blocker = tmp_path / "blocker"
    blocker.write_text("x")
    target = blocker / file_name(command)
    result = run(command, target)
    assert result.exit_code == 1
    stderr = result.stderr
    assert f"{target}: " in stderr
    assert f"; {NO_CHANGE}" in stderr
    assert "Traceback" not in result.output
    assert blocker.read_text() == "x"


@pytest.mark.skipif(os.getuid() == 0, reason="root ignores permissions")
@pytest.mark.parametrize("command", COMMANDS)
def test_an_unwritable_folder_exits_1_and_keeps_the_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, command: str
) -> None:
    """
    Check a read-only folder gives a clean error and an intact file.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: A scratch directory.
    :param str command: The command under test.
    :returns: Nothing; a pass means exit 1, the message, the same bytes and
        no new entry in the folder.
    :rtype: None
    """
    sandbox(monkeypatch, tmp_path)
    folder = tmp_path / "locked"
    folder.mkdir()
    target = folder / file_name(command)
    text = seed(command, target)
    folder.chmod(0o500)
    try:
        result = run(command, target)
    finally:
        folder.chmod(0o700)
    assert result.exit_code == 1
    stderr = result.stderr
    assert f"{target}: " in stderr
    assert f"; {NO_CHANGE}" in stderr
    assert "Traceback" not in result.output
    assert target.read_text() == text
    assert [p.name for p in folder.iterdir()] == [target.name]


def test_continue_creates_with_exact_summary_lines(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    Check the summary of a new Continue file.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: A scratch directory.
    :returns: Nothing; a pass means exactly the wrote and added lines.
    :rtype: None
    """
    sandbox(monkeypatch, tmp_path)
    target = tmp_path / "config.yaml"
    result = run(CONTINUE, target)
    assert result.stdout == (
        f"wrote {target}\nadded: {BASE_NAME}, {OTHER_NAME}\n"
    )


def test_continue_merge_prints_every_line_in_order(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    Check added, skipped and the backup lines of a merge.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: A scratch directory.
    :returns: Nothing; a pass means the exact four lines.
    :rtype: None
    """
    sandbox(monkeypatch, tmp_path)
    monkeypatch.setattr(safe_module, "backup_stamp", lambda: STAMP)
    target = tmp_path / "config.yaml"
    seed(CONTINUE, target)
    result = run(CONTINUE, target)
    assert result.stdout == (
        f"wrote {target}\n"
        f"added: {OTHER_NAME}\n"
        f"{SKIP_CONTINUE}: {BASE_NAME}\n"
        f"backup: {target}.bak-{STAMP}\n"
    )


def test_continue_yes_prints_replaced_and_added(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    Check the replaced line of `--yes`, with no skipped line.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: A scratch directory.
    :returns: Nothing; a pass means the exact four lines.
    :rtype: None
    """
    sandbox(monkeypatch, tmp_path)
    monkeypatch.setattr(safe_module, "backup_stamp", lambda: STAMP)
    target = tmp_path / "config.yaml"
    seed(CONTINUE, target)
    result = run(CONTINUE, target, "--yes")
    assert result.stdout == (
        f"wrote {target}\n"
        f"added: {OTHER_NAME}\n"
        f"replaced: {BASE_NAME}\n"
        f"backup: {target}.bak-{STAMP}\n"
    )


@pytest.mark.parametrize("command", COMMANDS)
def test_a_skip_only_run_says_unchanged_without_other_lines(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, command: str
) -> None:
    """
    Check a run that only skips prints unchanged and the skipped line.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: A scratch directory.
    :param str command: The command under test.
    :returns: Nothing; a pass means two exact lines and no added,
        replaced, backup or wrote text.
    :rtype: None
    """
    sandbox(monkeypatch, tmp_path)
    target = tmp_path / file_name(command)
    run(command, target)
    result = run(command, target)
    label = SKIP_CONTINUE if command == CONTINUE else SKIP_COPILOT
    names = f"{BASE_NAME}, {OTHER_NAME}"
    assert result.stdout == (f"unchanged {target}\n{label}: {names}\n")


def test_copilot_merge_prints_added_dropped_and_backup(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    Check the lines of a merge into the real-shaped file.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: A scratch directory.
    :returns: Nothing; a pass means the exact four lines.
    :rtype: None
    """
    sandbox(monkeypatch, tmp_path)
    monkeypatch.setattr(safe_module, "backup_stamp", lambda: STAMP)
    target = tmp_path / COPILOT_FILE
    seed(COPILOT, target)
    result = run(COPILOT, target)
    assert result.stdout == (
        f"wrote {target}\n"
        f"added: {BASE_NAME}, {OTHER_NAME}\n"
        "dropped placeholder models: 1\n"
        f"backup: {target}.bak-{STAMP}\n"
    )


def test_copilot_yes_that_changes_nothing_lists_no_replaced(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    Check `--yes` over identical models says unchanged and nothing else.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: A scratch directory.
    :returns: Nothing; a pass means the single unchanged line and no file
        touched.
    :rtype: None
    """
    sandbox(monkeypatch, tmp_path)
    target = tmp_path / COPILOT_FILE
    run(COPILOT, target)
    before = (target.read_bytes(), target.stat().st_mtime_ns)
    result = run(COPILOT, target, "--yes")
    assert result.stdout == f"unchanged {target}\n"
    assert (target.read_bytes(), target.stat().st_mtime_ns) == before


@pytest.mark.parametrize("command", COMMANDS)
def test_backup_names_count_up_past_taken_ones(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, command: str
) -> None:
    """
    Check with the stamp frozen and two backups taken, the next is `-2`.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: A scratch directory.
    :param str command: The command under test.
    :returns: Nothing; a pass means the new backup holds the original and
        the two older ones are untouched and the summary names `-2`.
    :rtype: None
    """
    sandbox(monkeypatch, tmp_path)
    monkeypatch.setattr(safe_module, "backup_stamp", lambda: STAMP)
    target = tmp_path / file_name(command)
    text = seed(command, target)
    first = tmp_path / f"{target.name}.bak-{STAMP}"
    second = tmp_path / f"{target.name}.bak-{STAMP}-1"
    first.write_text("one")
    second.write_text("two")
    result = run(command, target)
    third = tmp_path / f"{target.name}.bak-{STAMP}-2"
    assert third.read_text() == text
    assert (first.read_text(), second.read_text()) == ("one", "two")
    assert f"backup: {third}\n" in result.stdout


@pytest.mark.parametrize("command", COMMANDS)
def test_the_real_backup_has_a_stamp_the_bytes_and_the_mtime(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, command: str
) -> None:
    """
    Check an unfrozen backup name, content and modification time.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: A scratch directory.
    :param str command: The command under test.
    :returns: Nothing; a pass means the stamp is `YYYYMMDD-HHMMSS` and the
        backup has the original bytes and mtime.
    :rtype: None
    """
    sandbox(monkeypatch, tmp_path)
    target = tmp_path / file_name(command)
    text = seed(command, target)
    old_time = 1_500_000_000_000_000_000
    os.utime(target, ns=(old_time, old_time))
    run(command, target)
    found = list(tmp_path.glob(f"{target.name}.bak-*"))
    assert len(found) == 1
    stamp = found[0].name.removeprefix(f"{target.name}.bak-")
    assert STAMP_SHAPE.fullmatch(stamp)
    assert found[0].read_bytes() == text.encode()
    assert found[0].stat().st_mtime_ns == old_time
