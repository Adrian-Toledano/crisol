"""Tests for `crisol connect copilot --write`.

Every file lives under a pytest temp directory; the real VS Code files and
the real home directory are never read or written. An in-memory registry
replaces `models.yaml`.

The file is ordered constants, functions, then tests.
"""

import json
import os
import sys
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from crisol.domain.editors import InvalidEditorConfig
from crisol.entrypoints.cli.main import app
from crisol.infrastructure.editors import copilot_editor as write_module
from crisol.infrastructure.files import safe_write as safe_module
from tests.unit.entrypoints.cli.test_connect import (
    BASE_ID,
    OTHER_ID,
    install,
)

RUNNER = CliRunner()
STAMP = "20260101-000000"
FILE = "chatLanguageModels.json"
KEY_REFERENCE = "${input:chat.lm.secret.-302051a9}"
PLACEHOLDER = {
    "id": "",
    "name": "",
    "url": "",
    "toolCalling": True,
    "vision": True,
    "maxInputTokens": 128000,
    "maxOutputTokens": 16000,
}
MINE = {
    "name": "Mine",
    "vendor": "customendpoint",
    "apiKey": "${input:chat.lm.secret.7}",
    "apiType": "chat-completions",
    "models": [{"id": "m", "name": "M", "url": "http://m/v1"}],
}
REAL_SHAPED = [
    {
        "name": "Crisol",
        "vendor": "customendpoint",
        "apiKey": KEY_REFERENCE,
        "apiType": "chat-completions",
        "models": [PLACEHOLDER],
    },
    MINE,
]


def real_text(document: Any = None) -> str:
    """
    Write a document as VS Code does: tab-indented, newline at the end.

    :param Any document: The value; default the real-shaped file.
    :returns: The text.
    :rtype: str
    """
    value = REAL_SHAPED if document is None else document
    return json.dumps(value, indent="\t") + "\n"


def write_args(path: Path, *extra: str) -> list[str]:
    """
    Build the arguments of a `--write` run.

    :param Path path: The target file.
    :param str extra: More options.
    :returns: The argument list.
    :rtype: list[str]
    """
    return ["connect", "copilot", "--write", "--path", str(path), *extra]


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
    List the backup files next to the file.

    :param Path directory: The file's directory.
    :returns: The backups, sorted.
    :rtype: list[Path]
    """
    return sorted(directory.glob(f"{FILE}.bak-*"))


def leftovers(directory: Path) -> list[str]:
    """
    List everything in a directory except the file and its backups.

    :param Path directory: The file's directory.
    :returns: The other names, sorted.
    :rtype: list[str]
    """
    names = [p.name for p in directory.iterdir()]
    return sorted(n for n in names if n != FILE and ".bak-" not in n)


def model_ids(path: Path) -> list[str]:
    """
    Read the ids of our group's models.

    :param Path path: The file.
    :returns: The ids, in order.
    :rtype: list[str]
    """
    groups = json.loads(path.read_text())
    crisol = next(g for g in groups if g["name"] == "Crisol")
    return [m["id"] for m in crisol["models"]]


def test_creates_the_file_and_its_parent(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    Check a missing file is created with our group, without a key.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: A scratch directory.
    :returns: Nothing; a pass means one group, both models, no apiKey, no
        backup, no temp file.
    :rtype: None
    """
    prepare(monkeypatch)
    target = tmp_path / "nested" / FILE
    result = RUNNER.invoke(app, write_args(target))
    assert result.exit_code == 0
    text = target.read_text()
    assert model_ids(target) == [BASE_ID, OTHER_ID]
    assert "apiKey" not in text
    assert text.splitlines()[1].startswith("\t")
    assert backups(target.parent) == []
    assert leftovers(target.parent) == []
    assert "wrote" in result.stdout


def test_merges_into_the_real_shaped_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    Check the placeholder goes, the key reference stays, others are equal.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: A scratch directory.
    :returns: Nothing; a pass means our group has the two models, keeps its
        apiKey, and the other group equals the original.
    :rtype: None
    """
    prepare(monkeypatch)
    target = tmp_path / FILE
    target.write_text(real_text())
    result = RUNNER.invoke(app, write_args(target))
    assert result.exit_code == 0
    groups = json.loads(target.read_text())
    assert model_ids(target) == [BASE_ID, OTHER_ID]
    assert groups[0]["apiKey"] == KEY_REFERENCE
    assert groups[1] == MINE
    assert len(groups) == 2
    assert leftovers(tmp_path) == []
    assert "dropped" in result.stdout


def test_backup_equals_the_original_and_is_reported(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    Check the backup holds the original bytes and the path is printed.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: A scratch directory.
    :returns: Nothing; a pass means one backup with the old text.
    :rtype: None
    """
    prepare(monkeypatch)
    target = tmp_path / FILE
    target.write_text(real_text())
    result = RUNNER.invoke(app, write_args(target))
    backup = tmp_path / f"{FILE}.bak-{STAMP}"
    assert backups(tmp_path) == [backup]
    assert backup.read_text() == real_text()
    assert str(backup) in result.stdout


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
    target = tmp_path / FILE
    target.write_text(real_text())
    older = tmp_path / f"{FILE}.bak-{STAMP}"
    older.write_text("precious")
    result = RUNNER.invoke(app, write_args(target))
    assert result.exit_code == 0
    assert older.read_text() == "precious"
    assert (tmp_path / f"{FILE}.bak-{STAMP}-1").read_text() == real_text()


def test_same_id_is_skipped_and_yes_replaces(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    Check a hand-made model with the same id is kept, or replaced by --yes.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: A scratch directory.
    :returns: Nothing; a pass means skipped first, replaced with `--yes`.
    :rtype: None
    """
    prepare(monkeypatch)
    target = tmp_path / FILE
    hand = {"id": BASE_ID, "name": "Hand made", "url": "http://h/v1"}
    group = {**REAL_SHAPED[0], "models": [hand]}
    target.write_text(real_text([group]))
    first = RUNNER.invoke(app, write_args(target))
    kept = json.loads(target.read_text())[0]["models"][0]
    assert kept == hand
    assert "skipped" in first.stdout
    second = RUNNER.invoke(app, write_args(target, "--yes"))
    swapped = json.loads(target.read_text())[0]["models"][0]
    assert swapped["name"] != "Hand made"
    assert "replaced" in second.stdout


@pytest.mark.parametrize(
    "text",
    [
        "// VS Code writes comments sometimes\n[]\n",
        "[ { /* inline */ } ]",
        "[1, 2,]",
        "{}",
        "not json",
    ],
)
def test_bad_existing_file_exits_1_and_changes_nothing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, text: str
) -> None:
    """
    Check an unusable file is left alone, with no backup and no temp file.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: A scratch directory.
    :param str text: The bad file content.
    :returns: Nothing; a pass means exit 1, same text, nothing else made.
    :rtype: None
    """
    prepare(monkeypatch)
    target = tmp_path / FILE
    target.write_text(text)
    result = RUNNER.invoke(app, write_args(target))
    assert result.exit_code == 1
    assert "error:" in result.stderr
    assert "not changed" in result.stderr
    assert target.read_text() == text
    assert backups(tmp_path) == []
    assert leftovers(tmp_path) == []


def test_nothing_to_change_touches_nothing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    Check a file that already has the models is not rewritten or backed up.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: A scratch directory.
    :returns: Nothing; a pass means "unchanged", same bytes, same mtime, no
        backup.
    :rtype: None
    """
    prepare(monkeypatch)
    target = tmp_path / FILE
    RUNNER.invoke(app, write_args(target))
    before = (target.read_bytes(), target.stat().st_mtime_ns)
    result = RUNNER.invoke(app, write_args(target))
    assert result.exit_code == 0
    assert "unchanged" in result.stdout
    assert (target.read_bytes(), target.stat().st_mtime_ns) == before
    assert backups(tmp_path) == []


def test_a_failing_replace_leaves_the_original(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    Check an error in the final swap keeps the old file and no temp file.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: A scratch directory.
    :returns: Nothing; a pass means exit 1, original bytes, no temp file.
    :rtype: None
    """
    prepare(monkeypatch)
    target = tmp_path / FILE
    target.write_bytes(real_text().encode())

    def boom(_src: object, _dst: object) -> None:
        raise OSError("disk says no")

    monkeypatch.setattr(os, "replace", boom)
    result = RUNNER.invoke(app, write_args(target))
    assert result.exit_code == 1
    assert "disk says no" in result.stderr
    assert target.read_bytes() == real_text().encode()
    assert leftovers(tmp_path) == []


def test_a_failing_validation_leaves_the_original(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    Check a failed check of the temp file keeps the old file untouched.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: A scratch directory.
    :returns: Nothing; a pass means exit 1, original bytes, no temp file,
        and the swap was never called.
    :rtype: None
    """
    prepare(monkeypatch)
    target = tmp_path / FILE
    target.write_bytes(real_text().encode())
    swapped: list[str] = []

    def reject(_written: str, _original: str, _rendered: str) -> None:
        raise InvalidEditorConfig("forced validation failure")

    monkeypatch.setattr(write_module, "validate_copilot_write", reject)
    monkeypatch.setattr(os, "replace", lambda _s, _d: swapped.append("x"))
    result = RUNNER.invoke(app, write_args(target))
    assert result.exit_code == 1
    assert "forced validation failure" in result.stderr
    assert target.read_bytes() == real_text().encode()
    assert leftovers(tmp_path) == []
    assert swapped == []


def test_a_failure_creating_a_new_file_leaves_nothing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    Check a failed swap for a new file leaves no file and no temp file.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: A scratch directory.
    :returns: Nothing; a pass means exit 1 and an empty directory.
    :rtype: None
    """
    prepare(monkeypatch)
    target = tmp_path / FILE

    def boom(_src: object, _dst: object) -> None:
        raise OSError("nope")

    monkeypatch.setattr(os, "replace", boom)
    result = RUNNER.invoke(app, write_args(target))
    assert result.exit_code == 1
    assert list(tmp_path.iterdir()) == []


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
    target = tmp_path / "elsewhere.json"
    result = RUNNER.invoke(app, write_args(target))
    assert result.exit_code == 0
    assert target.is_file()
    assert list(home.iterdir()) == []


@pytest.mark.parametrize(
    ("editor", "folder"),
    [
        ("code", "Code"),
        ("insiders", "Code - Insiders"),
        ("vscodium", "VSCodium"),
    ],
)
def test_editor_picks_the_default_location(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    editor: str,
    folder: str,
) -> None:
    """
    Check `--editor` chooses the folder under the config directory.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: A scratch directory standing in for the config.
    :param str editor: The `--editor` value.
    :param str folder: The expected folder name.
    :returns: Nothing; a pass means the file is created there.
    :rtype: None
    """
    prepare(monkeypatch)
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    args = ["connect", "copilot", "--write", "--editor", editor]
    result = RUNNER.invoke(app, args)
    assert result.exit_code == 0
    created = tmp_path / folder / "User" / FILE
    assert model_ids(created) == [BASE_ID, OTHER_ID]


def test_default_editor_is_code(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    Check without `--editor` the Code folder is used.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: A scratch directory standing in for the config.
    :returns: Nothing; a pass means the file is under `Code/User`.
    :rtype: None
    """
    prepare(monkeypatch)
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    result = RUNNER.invoke(app, ["connect", "copilot", "--write"])
    assert result.exit_code == 0
    assert (tmp_path / "Code" / "User" / FILE).is_file()


def test_unknown_editor_is_refused(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    Check an unknown `--editor` is a usage error and writes nothing.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: A scratch directory.
    :returns: Nothing; a pass means a non-zero exit and no file.
    :rtype: None
    """
    prepare(monkeypatch)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    args = ["connect", "copilot", "--write", "--editor", "notepad"]
    result = RUNNER.invoke(app, args)
    assert result.exit_code != 0
    assert list(tmp_path.iterdir()) == []


def test_without_write_only_prints(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    Check `--path` and `--editor` alone still only print.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: A scratch directory.
    :returns: Nothing; a pass means the group is printed, no file made.
    :rtype: None
    """
    prepare(monkeypatch)
    target = tmp_path / FILE
    args = ["connect", "copilot", "--path", str(target), "--editor", "code"]
    result = RUNNER.invoke(app, args)
    assert result.exit_code == 0
    assert json.loads(result.stdout)[0]["vendor"] == "customendpoint"
    assert not target.exists()
    assert list(tmp_path.iterdir()) == []


def test_a_partial_write_leaves_the_original(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    Check an error while writing the temp file keeps the old file.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: A scratch directory.
    :returns: Nothing; a pass means exit 1, original bytes, no temp file.
    :rtype: None
    """
    prepare(monkeypatch)
    target = tmp_path / FILE
    target.write_bytes(real_text().encode())

    def full(_descriptor: int) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(os, "fsync", full)
    result = RUNNER.invoke(app, write_args(target))
    assert result.exit_code == 1
    assert target.read_bytes() == real_text().encode()
    assert leftovers(tmp_path) == []


def test_a_symlinked_file_stays_a_link(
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
    real = real_dir / FILE
    real.write_text(real_text())
    link = tmp_path / FILE
    link.symlink_to(real)
    result = RUNNER.invoke(app, write_args(link))
    assert result.exit_code == 0
    assert link.is_symlink()
    assert model_ids(real) == [BASE_ID, OTHER_ID]
    assert (real_dir / f"{FILE}.bak-{STAMP}").read_text() == real_text()
    assert sorted(p.name for p in tmp_path.iterdir()) == sorted(
        ["dotfiles", FILE]
    )


def test_a_dangling_symlink_exits_1_and_creates_nothing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    Check a link to a missing file is an error, not a new file.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: A scratch directory.
    :returns: Nothing; a pass means exit 1 and only the link remains.
    :rtype: None
    """
    prepare(monkeypatch)
    link = tmp_path / FILE
    link.symlink_to(tmp_path / "gone.json")
    result = RUNNER.invoke(app, write_args(link))
    assert result.exit_code == 1
    assert "symlink" in result.stderr
    assert "not changed" in result.stderr
    assert [p.name for p in tmp_path.iterdir()] == [FILE]


def test_a_non_utf8_file_exits_1_without_a_traceback(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    Check undecodable bytes give a clean error and leave the file.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: A scratch directory.
    :returns: Nothing; a pass means exit 1, the message, same bytes, no
        backup.
    :rtype: None
    """
    prepare(monkeypatch)
    target = tmp_path / FILE
    target.write_bytes(b'[{"name": "\xff\xfe"}]')
    result = RUNNER.invoke(app, write_args(target))
    assert result.exit_code == 1
    assert "not valid UTF-8; the file was not changed" in result.stderr
    assert "Traceback" not in result.output
    assert target.read_bytes() == b'[{"name": "\xff\xfe"}]'
    assert backups(tmp_path) == []


@pytest.mark.parametrize("text", ["", "  \n\t\n"])
def test_an_empty_file_counts_as_an_empty_array(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, text: str
) -> None:
    """
    Check an empty or blank file is filled like `[]`.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: A scratch directory.
    :param str text: The blank content.
    :returns: Nothing; a pass means both models and one backup.
    :rtype: None
    """
    prepare(monkeypatch)
    target = tmp_path / FILE
    target.write_text(text)
    result = RUNNER.invoke(app, write_args(target))
    assert result.exit_code == 0
    assert model_ids(target) == [BASE_ID, OTHER_ID]
    assert len(backups(tmp_path)) == 1


def test_a_file_changed_meanwhile_is_not_replaced(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    Check VS Code saving between read and swap wins.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: A scratch directory.
    :returns: Nothing; a pass means exit 1, the editor's text kept, no
        temp file and no backup.
    :rtype: None
    """
    prepare(monkeypatch)
    target = tmp_path / FILE
    target.write_text(real_text())
    saved = real_text([MINE])

    def editor_saves(_w: str, _o: str, _r: str) -> None:
        target.write_text(saved)

    monkeypatch.setattr(write_module, "validate_copilot_write", editor_saves)
    result = RUNNER.invoke(app, write_args(target))
    assert result.exit_code == 1
    assert "changed while writing; run again" in result.stderr
    assert target.read_text() == saved
    assert leftovers(tmp_path) == []
    assert backups(tmp_path) == []


def test_models_that_are_not_objects_are_kept(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    Check strange items in our group's models do not crash the write.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: A scratch directory.
    :returns: Nothing; a pass means exit 0 and the strange item kept first.
    :rtype: None
    """
    prepare(monkeypatch)
    target = tmp_path / FILE
    group = {**REAL_SHAPED[0], "models": ["x"]}
    target.write_text(real_text([group]))
    result = RUNNER.invoke(app, write_args(target))
    assert result.exit_code == 0
    assert "Traceback" not in result.output
    kept = json.loads(target.read_text())[0]["models"]
    assert kept[0] == "x"
    assert len(kept) == 3


def stale_file(target: Path, tokens: int) -> str:
    """
    Write a file whose Crisol models differ only in `maxInputTokens`.

    :param Path target: The file to create.
    :param int tokens: The `maxInputTokens` of every Crisol model.
    :returns: The text written.
    :rtype: str
    """
    RUNNER.invoke(app, write_args(target))
    document = json.loads(target.read_text())
    for item in document[0]["models"]:
        item["maxInputTokens"] = tokens
    text = json.dumps(document, indent="\t") + "\n"
    target.write_text(text)
    return text


def test_yes_over_changed_models_says_wrote_and_names_them(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    Check models that differ only in `maxInputTokens` are replaced.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: A scratch directory.
    :returns: Nothing; a pass means the output starts with "wrote", has a
        `replaced:` line and a backup line, the file holds the new value
        and the backup holds the old file.
    :rtype: None
    """
    prepare(monkeypatch)
    target = tmp_path / FILE
    old = stale_file(target, 1)
    result = RUNNER.invoke(app, write_args(target, "--yes"))
    assert result.stdout.startswith("wrote ")
    assert "replaced: " in result.stdout
    assert "backup: " in result.stdout
    values = {
        m["maxInputTokens"]
        for m in json.loads(target.read_text())[0]["models"]
    }
    assert 1 not in values
    assert [b.read_text() for b in backups(tmp_path)] == [old]


def test_yes_over_identical_models_says_unchanged_and_makes_no_backup(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    Check identical models are left alone and nothing is listed.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: A scratch directory.
    :returns: Nothing; a pass means the output starts with "unchanged", has
        no `replaced` or `backup` line, the file is as it was and no backup
        exists.
    :rtype: None
    """
    prepare(monkeypatch)
    target = tmp_path / FILE
    RUNNER.invoke(app, write_args(target))
    before = target.read_text()
    result = RUNNER.invoke(app, write_args(target, "--yes"))
    assert result.stdout.startswith("unchanged ")
    assert "replaced" not in result.stdout
    assert "backup" not in result.stdout
    assert target.read_text() == before
    assert backups(tmp_path) == []
