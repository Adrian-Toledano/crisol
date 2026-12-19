"""`connect continue|copilot --write` end to end on real parts.

The repo's `config/models.yaml` goes through the real `YamlModelRegistry`,
the real adapters and the real safe write, to a file in a temp directory
that starts from a recorded or realistic fixture. No network, no server and
no real editor folder is touched: every path is under `tmp_path`.

The file is ordered constants, classes, functions, then tests.
"""

import json
import os
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
import typer
import yaml

from crisol.application.editor_entries import editor_entries
from crisol.application.editor_integration import EditorIntegration
from crisol.bootstrap import build_editors
from crisol.domain.editors import EditorEntry
from crisol.entrypoints.cli.editor_write import write_editor_config
from crisol.infrastructure.registry.yaml_registry import YamlModelRegistry

REPO_ROOT = Path(__file__).resolve().parents[2]
MODELS_YAML = REPO_ROOT / "config" / "models.yaml"
FIXTURES = REPO_ROOT / "tests" / "fixtures"
VS_CODE_FILE = FIXTURES / "vscode_chat_language_models_1.150.0.json"
CONTINUE_FILE = FIXTURES / "continue_config_existing.yaml"
BASE_URL = "http://127.0.0.1:8080"
VERSION = "0.0.0"
KEY_REFERENCE = "${input:chat.lm.secret.-302051a9}"
OTHER_GROUP = {
    "name": "Mine",
    "vendor": "customendpoint",
    "apiKey": "${input:chat.lm.secret.7}",
    "apiType": "chat-completions",
    "models": [{"id": "m", "name": "M", "url": "http://m/v1"}],
}
CONTINUE_KEPT_KEYS = (
    "name",
    "version",
    "schema",
    "context",
    "rules",
    "prompts",
)
CONTINUE_OTHER_MODELS = ("Claude Sonnet", "Local Ollama")
BACKUP_MARK = ".bak-"


@dataclass(frozen=True, slots=True)
class Case:
    """
    One editor with a realistic file to start from.

    :ivar str name: The adapter name and the test id.
    :ivar str seed: The text of the existing file.
    :ivar Callable[[str], Any] parse: Parses the file's format.
    :ivar Callable[[EditorEntry], str] listed: The key a model has in the
        file: its name for Continue, its id for Copilot.
    :ivar str skip_label: The summary label of skipped names.
    """

    name: str
    seed: str
    parse: Callable[[str], Any]
    listed: Callable[[EditorEntry], str]
    skip_label: str


def copilot_seed() -> str:
    """
    Take the VS Code file and add a group of the user's own.

    :returns: Tab-indented JSON with the Crisol group first.
    :rtype: str
    """
    groups = json.loads(VS_CODE_FILE.read_text(encoding="utf-8"))
    return json.dumps([*groups, OTHER_GROUP], indent="\t") + "\n"


CASES = (
    Case(
        "continue",
        CONTINUE_FILE.read_text(encoding="utf-8"),
        yaml.safe_load,
        lambda entry: entry.name,
        "skipped (name exists; --yes replaces)",
    ),
    Case(
        "copilot",
        copilot_seed(),
        json.loads,
        lambda entry: entry.model_id,
        "skipped (id exists; --yes replaces)",
    ),
)


def real_entries() -> tuple[EditorEntry, ...]:
    """
    Read the repo's model list the way the commands do.

    :returns: The entries of every model, without presets.
    :rtype: tuple[EditorEntry, ...]
    """
    registry = YamlModelRegistry(MODELS_YAML)
    return editor_entries(registry, registry.shared, (), False)


def editor_of(case: Case) -> EditorIntegration:
    """
    Take the real adapter of a case from the composition root.

    :param Case case: The case.
    :returns: The adapter.
    :rtype: EditorIntegration
    """
    return build_editors()[case.name]


def run_write(case: Case, target: Path, replace: bool = False) -> str:
    """
    Render the real models and write them with the real safe write.

    :param Case case: The editor.
    :param Path target: The file to create or merge into.
    :param bool replace: Whether same-name models are replaced.
    :returns: The summary text.
    :rtype: str
    :raises typer.Exit: When the write fails (the file is unchanged).
    """
    editor = editor_of(case)
    rendered = editor.render(real_entries(), BASE_URL, VERSION)
    return write_editor_config(
        editor, target, rendered, replace, case.skip_label
    )


def seeded(case: Case, folder: Path) -> Path:
    """
    Write the case's existing file into a folder.

    :param Case case: The editor.
    :param Path folder: A temp directory.
    :returns: The file.
    :rtype: Path
    """
    target = folder / "config-file"
    target.write_text(case.seed, encoding="utf-8")
    return target


def names_in(folder: Path) -> list[str]:
    """
    List what is in a folder.

    :param Path folder: The folder.
    :returns: The sorted file names.
    :rtype: list[str]
    """
    return sorted(path.name for path in folder.iterdir())


def backups_in(folder: Path) -> list[str]:
    """
    List the backups in a folder.

    :param Path folder: The folder.
    :returns: The sorted names that hold the backup mark.
    :rtype: list[str]
    """
    return [name for name in names_in(folder) if BACKUP_MARK in name]


def listed_keys(case: Case, text: str) -> list[str]:
    """
    Read the keys of the models a written file lists, by the case's rule.

    :param Case case: The editor.
    :param str text: The file text.
    :returns: The `name` (Continue) or `id` (Copilot) of every model that
        is Crisol's.
    :rtype: list[str]
    """
    document = case.parse(text)
    wanted = {case.listed(entry) for entry in real_entries()}
    if case.name == "continue":
        models = document["models"]
        return [m["name"] for m in models if m["name"] in wanted]
    ours = next(g for g in document if g["name"] == "Crisol")
    return [m["id"] for m in ours["models"] if m["id"] in wanted]


@pytest.mark.parametrize("case", CASES, ids=lambda case: case.name)
def test_the_written_file_parses_and_lists_every_registry_model(
    case: Case, tmp_path: Path
) -> None:
    """
    The real models.yaml ends up, as parseable text, in the editor's file.

    :param Case case: The editor.
    :param Path tmp_path: A scratch directory.
    :returns: None; a pass means the file parses and lists each model once.
    :rtype: None
    """
    target = seeded(case, tmp_path)
    summary = run_write(case, target)
    expected = [case.listed(entry) for entry in real_entries()]
    assert summary.startswith("wrote ")
    assert sorted(listed_keys(case, target.read_text("utf-8"))) == sorted(
        expected
    )
    assert len(expected) >= 1


@pytest.mark.parametrize("case", CASES, ids=lambda case: case.name)
def test_a_second_run_changes_nothing_and_makes_no_backup(
    case: Case, tmp_path: Path
) -> None:
    """
    Writing the same models again leaves the file and the folder alone.

    :param Case case: The editor.
    :param Path tmp_path: A scratch directory.
    :returns: None; a pass means identical bytes, the "unchanged" summary,
        the skipped label and the same one backup as after the first run.
    :rtype: None
    """
    target = seeded(case, tmp_path)
    run_write(case, target)
    after_first = target.read_bytes()
    folder_after_first = names_in(tmp_path)
    summary = run_write(case, target)
    assert summary.startswith("unchanged ")
    assert case.skip_label in summary
    assert target.read_bytes() == after_first
    assert names_in(tmp_path) == folder_after_first
    assert len(backups_in(tmp_path)) == 1


@pytest.mark.parametrize("case", CASES, ids=lambda case: case.name)
def test_the_first_run_backs_up_the_original_bytes(
    case: Case, tmp_path: Path
) -> None:
    """
    The one backup holds the file exactly as it was.

    :param Case case: The editor.
    :param Path tmp_path: A scratch directory.
    :returns: None; a pass means one backup equal to the seed.
    :rtype: None
    """
    target = seeded(case, tmp_path)
    original = target.read_bytes()
    run_write(case, target)
    backups = backups_in(tmp_path)
    assert len(backups) == 1
    assert (tmp_path / backups[0]).read_bytes() == original


def test_copilot_keeps_other_groups_and_the_key_reference(
    tmp_path: Path,
) -> None:
    """
    VS Code's own group data and the user's other groups survive.

    :param Path tmp_path: A scratch directory.
    :returns: None; a pass means the `apiKey` reference and the other group
        are unchanged and the placeholder model is gone.
    :rtype: None
    """
    case = CASES[1]
    target = seeded(case, tmp_path)
    summary = run_write(case, target)
    groups = json.loads(target.read_text(encoding="utf-8"))
    assert len(groups) == 2
    assert groups[0]["apiKey"] == KEY_REFERENCE
    assert groups[1] == OTHER_GROUP
    assert all(model["id"] for model in groups[0]["models"])
    assert "dropped placeholder models: 1" in summary
    assert target.read_text(encoding="utf-8").startswith('[\n\t{\n\t\t"name"')


def test_continue_keeps_the_other_keys_and_models(tmp_path: Path) -> None:
    """
    A realistic Continue file keeps its keys and its own models.

    :param Path tmp_path: A scratch directory.
    :returns: None; a pass means every key but `models` is equal and the two
        user models come first, unchanged.
    :rtype: None
    """
    case = CASES[0]
    target = seeded(case, tmp_path)
    run_write(case, target)
    before = yaml.safe_load(case.seed)
    after = yaml.safe_load(target.read_text(encoding="utf-8"))
    for key in CONTINUE_KEPT_KEYS:
        assert after[key] == before[key]
    assert after["models"][:2] == before["models"]
    assert [m["name"] for m in after["models"][:2]] == list(
        CONTINUE_OTHER_MODELS
    )


@pytest.mark.parametrize("case", CASES, ids=lambda case: case.name)
def test_a_symlinked_target_stays_a_link(case: Case, tmp_path: Path) -> None:
    """
    The write follows the link: the real file changes, the link stays.

    :param Case case: The editor.
    :param Path tmp_path: A scratch directory.
    :returns: None; a pass means the target is still a symlink to the same
        file and that file holds the models.
    :rtype: None
    """
    real_dir = tmp_path / "dotfiles"
    real_dir.mkdir()
    real = seeded(case, real_dir)
    link = tmp_path / "linked-config"
    link.symlink_to(real)
    run_write(case, link)
    assert link.is_symlink()
    assert link.resolve() == real.resolve()
    assert listed_keys(case, real.read_text("utf-8"))
    assert names_in(tmp_path) == ["dotfiles", "linked-config"]


@pytest.mark.parametrize("case", CASES, ids=lambda case: case.name)
def test_a_failing_replace_leaves_the_original_untouched(
    case: Case, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    When the final swap fails, nothing changes and nothing is left behind.

    :param Case case: The editor.
    :param Path tmp_path: A scratch directory.
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None; a pass means exit 1, identical bytes, no temp file and
        no backup.
    :rtype: None
    """
    target = seeded(case, tmp_path)
    original = target.read_bytes()

    def fail(_self: Path, _target: str | os.PathLike[str]) -> Path:
        raise OSError("disk went away")

    monkeypatch.setattr(Path, "replace", fail)
    with pytest.raises(typer.Exit) as raised:
        run_write(case, target)
    assert raised.value.exit_code == 1
    assert target.read_bytes() == original
    assert names_in(tmp_path) == [target.name]
