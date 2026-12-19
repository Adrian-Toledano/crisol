"""Tests for `crisol connect continue --write`.

Every file lives under a pytest temp directory; the real home directory is
never read or written. An in-memory registry replaces `models.yaml`.

The file is ordered constants, functions, then tests.
"""

from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

from crisol.entrypoints.cli import connect as connect_module
from crisol.entrypoints.cli.main import app
from tests.unit.entrypoints.cli.test_connect import (
    BASE_ID,
    OTHER_ID,
    install,
    listed_ids,
)

RUNNER = CliRunner()
BASE_NAME = "Qwen3 8B"
OTHER_NAME = "Qwen3 1.7B"
STAMP = "20260101-000000"
OLD_TEXT = (
    "# my notes\n"
    "name: Mine\n"
    "rules:\n"
    "  - be brief\n"
    "models:\n"
    f"  - name: {BASE_NAME}\n"
    "    model: hand-made\n"
    "  - name: Other\n"
    "    model: other-model\n"
)


def write_args(path: Path, *extra: str) -> list[str]:
    """
    Build the arguments of a `--write` run.

    :param Path path: The target file.
    :param str extra: More options.
    :returns: The argument list.
    :rtype: list[str]
    """
    return ["connect", "continue", "--write", "--path", str(path), *extra]


def prepare(monkeypatch: pytest.MonkeyPatch) -> None:
    """
    Install the in-memory registry and a fixed backup timestamp.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing.
    :rtype: None
    """
    install(monkeypatch)
    monkeypatch.setattr(connect_module, "backup_stamp", lambda: STAMP)


def backups(directory: Path) -> list[Path]:
    """
    List the backup files next to a config.

    :param Path directory: The config's directory.
    :returns: The backups, sorted.
    :rtype: list[Path]
    """
    return sorted(directory.glob("config.yaml.bak-*"))


def test_creates_the_file_and_its_parent(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    Check a missing file is created with the full document.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: A scratch directory.
    :returns: Nothing; a pass means both models are in the new file.
    :rtype: None
    """
    prepare(monkeypatch)
    target = tmp_path / "nested" / "config.yaml"
    result = RUNNER.invoke(app, write_args(target))
    assert result.exit_code == 0
    document = yaml.safe_load(target.read_text())
    assert document["schema"] == "v1"
    assert listed_ids(target.read_text()) == [BASE_ID, OTHER_ID]
    assert backups(target.parent) == []
    assert f"added: {BASE_NAME}, {OTHER_NAME}" in result.stdout


def test_merge_keeps_user_content_and_backs_up(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    Check an existing file keeps its keys and models, and is backed up.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: A scratch directory.
    :returns: Nothing; a pass means the backup holds the original text and
        only the missing model was appended.
    :rtype: None
    """
    prepare(monkeypatch)
    target = tmp_path / "config.yaml"
    target.write_text(OLD_TEXT)
    result = RUNNER.invoke(app, write_args(target))
    assert result.exit_code == 0
    backup = tmp_path / f"config.yaml.bak-{STAMP}"
    assert backups(tmp_path) == [backup]
    assert backup.read_text() == OLD_TEXT
    document = yaml.safe_load(target.read_text())
    assert document["name"] == "Mine"
    assert document["rules"] == ["be brief"]
    names = [item["name"] for item in document["models"]]
    assert names == [BASE_NAME, "Other", OTHER_NAME]
    assert document["models"][0]["model"] == "hand-made"
    assert str(backup) in result.stdout
    assert (
        f"skipped (name exists; --yes replaces): {BASE_NAME}" in result.stdout
    )
    assert f"added: {OTHER_NAME}" in result.stdout


def test_yes_replaces_same_name_models(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    Check `--yes` swaps a same-name model for the rendered one.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: A scratch directory.
    :returns: Nothing; a pass means the hand-made item is gone.
    :rtype: None
    """
    prepare(monkeypatch)
    target = tmp_path / "config.yaml"
    target.write_text(OLD_TEXT)
    result = RUNNER.invoke(app, write_args(target, "--yes"))
    assert result.exit_code == 0
    models = yaml.safe_load(target.read_text())["models"]
    assert models[0]["name"] == BASE_NAME
    assert models[0]["model"] == BASE_ID
    assert f"replaced: {BASE_NAME}" in result.stdout
    assert "skipped" not in result.stdout


@pytest.mark.parametrize(
    "text", ["models: [oops\n", "models: nope\n", "- 1\n"]
)
def test_bad_existing_file_exits_1_and_changes_nothing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, text: str
) -> None:
    """
    Check an unusable file is left alone, with no backup.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: A scratch directory.
    :param str text: The bad file content.
    :returns: Nothing; a pass means exit 1, same text, no backup.
    :rtype: None
    """
    prepare(monkeypatch)
    target = tmp_path / "config.yaml"
    target.write_text(text)
    result = RUNNER.invoke(app, write_args(target))
    assert result.exit_code == 1
    assert "error:" in result.stderr
    assert target.read_text() == text
    assert backups(tmp_path) == []


def test_path_is_honoured_and_home_untouched(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    Check `--path` is the only file written, not the home one.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: A scratch directory.
    :returns: Nothing; a pass means the home directory stays empty.
    :rtype: None
    """
    prepare(monkeypatch)
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    target = tmp_path / "elsewhere.yaml"
    result = RUNNER.invoke(app, write_args(target))
    assert result.exit_code == 0
    assert target.is_file()
    assert list(home.iterdir()) == []


def test_default_path_is_under_home(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    Check without `--path` the file is `~/.continue/config.yaml`.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: A scratch directory standing in for HOME.
    :returns: Nothing; a pass means the file is created there.
    :rtype: None
    """
    prepare(monkeypatch)
    monkeypatch.setenv("HOME", str(tmp_path))
    result = RUNNER.invoke(app, ["connect", "continue", "--write"])
    assert result.exit_code == 0
    created = tmp_path / ".continue" / "config.yaml"
    assert listed_ids(created.read_text()) == [BASE_ID, OTHER_ID]


def test_without_write_nothing_is_written(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    Check `--path` alone still only prints.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: A scratch directory.
    :returns: Nothing; a pass means the document is printed, no file made.
    :rtype: None
    """
    prepare(monkeypatch)
    target = tmp_path / "config.yaml"
    result = RUNNER.invoke(app, ["connect", "continue", "--path", str(target)])
    assert result.exit_code == 0
    assert listed_ids(result.stdout) == [BASE_ID, OTHER_ID]
    assert not target.exists()


def test_a_backup_never_overwrites_an_older_one(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    Check a second backup in the same second gets a new name.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: A scratch directory.
    :returns: Nothing; a pass means the older backup keeps its content.
    :rtype: None
    """
    prepare(monkeypatch)
    target = tmp_path / "config.yaml"
    target.write_text(OLD_TEXT)
    older = tmp_path / f"config.yaml.bak-{STAMP}"
    older.write_text("precious")
    result = RUNNER.invoke(app, write_args(target))
    assert result.exit_code == 0
    assert older.read_text() == "precious"
    newer = tmp_path / f"config.yaml.bak-{STAMP}-1"
    assert newer.read_text() == OLD_TEXT


def test_unknown_model_writes_nothing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    Check a bad `--model` exits 1 and creates no file.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: A scratch directory.
    :returns: Nothing; a pass means exit 1 and no file.
    :rtype: None
    """
    prepare(monkeypatch)
    target = tmp_path / "config.yaml"
    result = RUNNER.invoke(app, write_args(target, "-m", "nope"))
    assert result.exit_code == 1
    assert not target.exists()


def test_a_second_run_changes_nothing_and_makes_no_backup(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    Check a run that adds and replaces nothing leaves the file alone.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: A scratch directory.
    :returns: Nothing; a pass means same text and one backup at most.
    :rtype: None
    """
    prepare(monkeypatch)
    target = tmp_path / "config.yaml"
    RUNNER.invoke(app, write_args(target))
    first = target.read_text()
    result = RUNNER.invoke(app, write_args(target))
    assert result.exit_code == 0
    assert target.read_text() == first
    assert backups(tmp_path) == []
    assert f"skipped (name exists; --yes replaces): {BASE_NAME}" in (
        result.stdout
    )
