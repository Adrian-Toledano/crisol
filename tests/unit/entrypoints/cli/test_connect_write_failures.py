"""Failure modes of `crisol connect ... --write`, for every editor.

Both write commands reach the same safe-write routine. Each failure is
checked once per editor, through the CLI: exit code, message and the state
of the folder. The mechanics below the CLI are in
`tests/unit/infrastructure/files/test_safe_write.py`.

The file is ordered constants, classes, functions, then tests.
"""

import os
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType

import pytest
from typer.testing import CliRunner

from crisol.domain.editors import InvalidEditorConfig
from crisol.entrypoints.cli.main import app
from crisol.infrastructure.editors import continue_editor, copilot_editor
from tests.unit.entrypoints.cli.test_connect_copilot_write import (
    FILE as COPILOT_FILE,
)
from tests.unit.entrypoints.cli.test_connect_copilot_write import (
    MINE,
    real_text,
)
from tests.unit.entrypoints.cli.test_connect_write import (
    OLD_TEXT,
    STAMP,
    prepare,
)

RUNNER = CliRunner()


@dataclass(frozen=True)
class Editor:
    """
    What differs between the two write commands.

    :ivar str command: The `connect` sub-command.
    :ivar str file_name: The config file the tests write.
    :ivar str valid_text: A valid existing file.
    :ivar str saved_text: What the editor saves while the command runs.
    :ivar bytes non_utf8: A file that is not UTF-8.
    :ivar ModuleType module: The module that holds the validator.
    :ivar str validator: The name of the validator in that module.
    """

    command: str
    file_name: str
    valid_text: str
    saved_text: str
    non_utf8: bytes
    module: ModuleType
    validator: str


CONTINUE = Editor(
    command="continue",
    file_name="config.yaml",
    valid_text=OLD_TEXT,
    saved_text=OLD_TEXT + "# saved by the editor\n",
    non_utf8=b"name: \xff\xfe\n",
    module=continue_editor,
    validator="validate_continue_write",
)
COPILOT = Editor(
    command="copilot",
    file_name=COPILOT_FILE,
    valid_text=real_text(),
    saved_text=real_text([MINE]),
    non_utf8=b'[{"name": "\xff\xfe"}]',
    module=copilot_editor,
    validator="validate_copilot_write",
)
EDITORS = [
    pytest.param(CONTINUE, id="continue"),
    pytest.param(COPILOT, id="copilot"),
]
BAD_FILES = [
    pytest.param(CONTINUE, "models: [oops\n", id="continue-broken-yaml"),
    pytest.param(CONTINUE, "models: nope\n", id="continue-models-not-list"),
    pytest.param(CONTINUE, "- 1\n", id="continue-not-a-mapping"),
    pytest.param(
        COPILOT,
        "// VS Code writes comments sometimes\n[]\n",
        id="copilot-line-comment",
    ),
    pytest.param(COPILOT, "[ { /* inline */ } ]", id="copilot-block-comment"),
    pytest.param(COPILOT, "[1, 2,]", id="copilot-trailing-comma"),
    pytest.param(COPILOT, "{}", id="copilot-not-an-array"),
    pytest.param(COPILOT, "not json", id="copilot-not-json"),
]


def write_args(editor: Editor, path: Path) -> list[str]:
    """
    Build the arguments of a `--write` run.

    :param Editor editor: The editor under test.
    :param Path path: The target file.
    :returns: The argument list.
    :rtype: list[str]
    """
    return ["connect", editor.command, "--write", "--path", str(path)]


def backups(directory: Path, editor: Editor) -> list[Path]:
    """
    List the backup files next to the config.

    :param Path directory: The config's directory.
    :param Editor editor: The editor under test.
    :returns: The backups, sorted.
    :rtype: list[Path]
    """
    return sorted(directory.glob(f"{editor.file_name}.bak-*"))


def leftovers(directory: Path, editor: Editor) -> list[str]:
    """
    List everything in a directory except the config and its backups.

    :param Path directory: The config's directory.
    :param Editor editor: The editor under test.
    :returns: The other names, sorted.
    :rtype: list[str]
    """
    names = [p.name for p in directory.iterdir()]
    return sorted(
        n for n in names if n != editor.file_name and ".bak-" not in n
    )


@pytest.mark.parametrize("editor", EDITORS)
def test_a_backup_never_overwrites_an_older_one(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, editor: Editor
) -> None:
    """
    Check a second backup in the same second gets a new name.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: A scratch directory.
    :param Editor editor: The editor under test.
    :returns: Nothing; a pass means the older backup keeps its content.
    :rtype: None
    """
    prepare(monkeypatch)
    target = tmp_path / editor.file_name
    target.write_text(editor.valid_text)
    older = tmp_path / f"{editor.file_name}.bak-{STAMP}"
    older.write_text("precious")
    result = RUNNER.invoke(app, write_args(editor, target))
    assert result.exit_code == 0
    assert older.read_text() == "precious"
    newer = tmp_path / f"{editor.file_name}.bak-{STAMP}-1"
    assert newer.read_text() == editor.valid_text


@pytest.mark.parametrize(("editor", "text"), BAD_FILES)
def test_bad_existing_file_exits_1_and_changes_nothing(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    editor: Editor,
    text: str,
) -> None:
    """
    Check an unusable file is left alone, with no backup and no temp file.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: A scratch directory.
    :param Editor editor: The editor under test.
    :param str text: The bad file content.
    :returns: Nothing; a pass means exit 1, same text, nothing else made.
    :rtype: None
    """
    prepare(monkeypatch)
    target = tmp_path / editor.file_name
    target.write_text(text)
    result = RUNNER.invoke(app, write_args(editor, target))
    assert result.exit_code == 1
    assert "error:" in result.stderr
    assert "not changed" in result.stderr
    assert target.read_text() == text
    assert backups(tmp_path, editor) == []
    assert leftovers(tmp_path, editor) == []


@pytest.mark.parametrize("editor", EDITORS)
def test_a_failing_replace_leaves_the_original(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, editor: Editor
) -> None:
    """
    Check an error in the final swap keeps the old file and no temp file.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: A scratch directory.
    :param Editor editor: The editor under test.
    :returns: Nothing; a pass means exit 1, original bytes, no temp file,
        no backup.
    :rtype: None
    """
    prepare(monkeypatch)
    target = tmp_path / editor.file_name
    target.write_bytes(editor.valid_text.encode())

    def boom(_src: object, _dst: object) -> None:
        raise OSError("disk says no")

    monkeypatch.setattr(os, "replace", boom)
    result = RUNNER.invoke(app, write_args(editor, target))
    assert result.exit_code == 1
    assert "disk says no" in result.stderr
    assert "not changed" in result.stderr
    assert target.read_bytes() == editor.valid_text.encode()
    assert leftovers(tmp_path, editor) == []
    assert backups(tmp_path, editor) == []


@pytest.mark.parametrize("editor", EDITORS)
def test_a_failing_validation_leaves_the_original(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, editor: Editor
) -> None:
    """
    Check a failed check of the temp file keeps the old file untouched.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: A scratch directory.
    :param Editor editor: The editor under test.
    :returns: Nothing; a pass means exit 1, original bytes, no temp file
        and the swap was never called.
    :rtype: None
    """
    prepare(monkeypatch)
    target = tmp_path / editor.file_name
    target.write_bytes(editor.valid_text.encode())
    swapped: list[str] = []

    def reject(_written: str, _original: str, _rendered: str) -> None:
        raise InvalidEditorConfig("forced validation failure")

    monkeypatch.setattr(editor.module, editor.validator, reject)
    monkeypatch.setattr(os, "replace", lambda _s, _d: swapped.append("x"))
    result = RUNNER.invoke(app, write_args(editor, target))
    assert result.exit_code == 1
    assert "forced validation failure" in result.stderr
    assert target.read_bytes() == editor.valid_text.encode()
    assert leftovers(tmp_path, editor) == []
    assert swapped == []


@pytest.mark.parametrize("editor", EDITORS)
def test_a_partial_write_leaves_the_original(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, editor: Editor
) -> None:
    """
    Check an error while writing the temp file keeps the old file.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: A scratch directory.
    :param Editor editor: The editor under test.
    :returns: Nothing; a pass means exit 1, original bytes, no temp file.
    :rtype: None
    """
    prepare(monkeypatch)
    target = tmp_path / editor.file_name
    target.write_bytes(editor.valid_text.encode())

    def full(_descriptor: int) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(os, "fsync", full)
    result = RUNNER.invoke(app, write_args(editor, target))
    assert result.exit_code == 1
    assert "disk full" in result.stderr
    assert target.read_bytes() == editor.valid_text.encode()
    assert leftovers(tmp_path, editor) == []


@pytest.mark.parametrize("editor", EDITORS)
def test_a_failure_creating_a_new_file_leaves_nothing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, editor: Editor
) -> None:
    """
    Check a failed swap for a new file leaves no file and no temp file.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: A scratch directory.
    :param Editor editor: The editor under test.
    :returns: Nothing; a pass means exit 1 and an empty directory.
    :rtype: None
    """
    prepare(monkeypatch)
    target = tmp_path / editor.file_name

    def boom(_src: object, _dst: object) -> None:
        raise OSError("nope")

    monkeypatch.setattr(os, "replace", boom)
    result = RUNNER.invoke(app, write_args(editor, target))
    assert result.exit_code == 1
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("editor", EDITORS)
def test_a_dangling_symlink_exits_1_and_creates_nothing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, editor: Editor
) -> None:
    """
    Check a link to a missing file is an error, not a new file.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: A scratch directory.
    :param Editor editor: The editor under test.
    :returns: Nothing; a pass means exit 1 and only the link remains.
    :rtype: None
    """
    prepare(monkeypatch)
    link = tmp_path / editor.file_name
    link.symlink_to(tmp_path / "gone")
    result = RUNNER.invoke(app, write_args(editor, link))
    assert result.exit_code == 1
    assert "symlink" in result.stderr
    assert "not changed" in result.stderr
    assert [p.name for p in tmp_path.iterdir()] == [editor.file_name]


@pytest.mark.parametrize("editor", EDITORS)
def test_a_non_utf8_file_exits_1_without_a_traceback(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, editor: Editor
) -> None:
    """
    Check undecodable bytes give a clean error and leave the file.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: A scratch directory.
    :param Editor editor: The editor under test.
    :returns: Nothing; a pass means exit 1, the message, same bytes, no
        backup.
    :rtype: None
    """
    prepare(monkeypatch)
    target = tmp_path / editor.file_name
    target.write_bytes(editor.non_utf8)
    result = RUNNER.invoke(app, write_args(editor, target))
    assert result.exit_code == 1
    assert "not valid UTF-8; the file was not changed" in result.stderr
    assert "Traceback" not in result.output
    assert target.read_bytes() == editor.non_utf8
    assert backups(tmp_path, editor) == []


@pytest.mark.parametrize("editor", EDITORS)
def test_a_file_changed_meanwhile_is_not_replaced(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, editor: Editor
) -> None:
    """
    Check an editor saving between read and swap wins.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: A scratch directory.
    :param Editor editor: The editor under test.
    :returns: Nothing; a pass means exit 1, the editor's text kept, no
        temp file and no backup.
    :rtype: None
    """
    prepare(monkeypatch)
    target = tmp_path / editor.file_name
    target.write_text(editor.valid_text)

    def editor_saves(_w: str, _o: str, _r: str) -> None:
        target.write_text(editor.saved_text)

    monkeypatch.setattr(editor.module, editor.validator, editor_saves)
    result = RUNNER.invoke(app, write_args(editor, target))
    assert result.exit_code == 1
    assert "changed while writing; run again" in result.stderr
    assert target.read_text() == editor.saved_text
    assert leftovers(tmp_path, editor) == []
    assert backups(tmp_path, editor) == []
