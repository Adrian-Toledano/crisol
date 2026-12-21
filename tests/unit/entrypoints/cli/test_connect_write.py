"""Tests for `crisol connect continue --write`.

Every file lives under a pytest temp directory; the real home directory is
never read or written. An in-memory registry replaces `models.yaml`.

The file is ordered constants, functions, then tests.
"""

from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

from crisol.domain.editors import InvalidEditorConfig
from crisol.entrypoints.cli.main import app
from crisol.infrastructure.editors import continue_editor as write_module
from crisol.infrastructure.files import safe_write as safe_module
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
    monkeypatch.setattr(safe_module, "backup_stamp", lambda: STAMP)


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


def test_the_new_file_goes_through_the_checked_swap(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    Check a new file is checked too: a failing check creates nothing.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: A scratch directory.
    :returns: Nothing; a pass means exit 1 and an empty directory.
    :rtype: None
    """
    prepare(monkeypatch)

    def reject(_written: str, _original: str, _rendered: str) -> None:
        raise InvalidEditorConfig("forced")

    monkeypatch.setattr(write_module, "validate_continue_write", reject)
    result = RUNNER.invoke(app, write_args(tmp_path / "config.yaml"))
    assert result.exit_code == 1
    assert list(tmp_path.iterdir()) == []


def test_a_symlinked_config_stays_a_link(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    Check the file behind a link is merged and the link is kept.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: A scratch directory.
    :returns: Nothing; a pass means the link is still a link and the real
        file has our models and a backup beside it.
    :rtype: None
    """
    prepare(monkeypatch)
    real_dir = tmp_path / "dotfiles"
    real_dir.mkdir()
    real = real_dir / "config.yaml"
    real.write_text(OLD_TEXT)
    link = tmp_path / "config.yaml"
    link.symlink_to(real)
    result = RUNNER.invoke(app, write_args(link))
    assert result.exit_code == 0
    assert link.is_symlink()
    assert OTHER_NAME in real.read_text()
    assert (real_dir / f"config.yaml.bak-{STAMP}").read_text() == OLD_TEXT
    assert sorted(p.name for p in tmp_path.iterdir()) == [
        "config.yaml",
        "dotfiles",
    ]


def test_a_whitespace_only_file_is_filled_like_a_new_one(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    Check a blank file gets the models; it is backed up.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: A scratch directory.
    :returns: Nothing; a pass means both models and one backup.
    :rtype: None
    """
    prepare(monkeypatch)
    target = tmp_path / "config.yaml"
    target.write_text("\n  \n")
    result = RUNNER.invoke(app, write_args(target))
    assert result.exit_code == 0
    assert listed_ids(target.read_text()) == [BASE_ID, OTHER_ID]
    assert len(backups(tmp_path)) == 1
