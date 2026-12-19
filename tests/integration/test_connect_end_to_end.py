"""`connect continue|copilot --write` end to end on real parts.

The repo's `config/models.yaml` goes through the real `YamlModelRegistry`,
the real adapters and the real safe write, to a file in a temp directory
that starts from a recorded or realistic fixture. No network, no server and
no real editor folder is touched: every path is under `tmp_path`.

The file is ordered constants, classes, functions, then tests.
"""

import json
import os
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
import typer
import yaml

from crisol.application.editor_entries import editor_entries
from crisol.bootstrap import build_editors
from crisol.domain.editors import EditorEntry, MergeResult, VsCodeEdition
from crisol.domain.ports import EditorIntegration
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
MOVED_URL = "http://127.0.0.1:9999/v1"
RACE_NOTE = "\n"
CHANGED_WHILE_WRITING = "changed while writing"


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
    :ivar str key: The field that names a model in the file: `name` for
        Continue, `id` for Copilot.
    :ivar Callable[[Any], list[dict[str, Any]]] models_of: Takes the
        models Crisol may own out of a parsed file.
    """

    name: str
    seed: str
    parse: Callable[[str], Any]
    listed: Callable[[EditorEntry], str]
    skip_label: str
    key: str
    models_of: Callable[[Any], list[dict[str, Any]]]


def copilot_seed() -> str:
    """
    Take the VS Code file and add a group of the user's own.

    :returns: Tab-indented JSON with the Crisol group first.
    :rtype: str
    """
    groups = json.loads(VS_CODE_FILE.read_text(encoding="utf-8"))
    return json.dumps([*groups, OTHER_GROUP], indent="\t") + "\n"


def copilot_models(document: Any) -> list[dict[str, Any]]:
    """
    Take the models of the Crisol group out of a parsed Copilot file.

    :param Any document: The parsed array of groups.
    :returns: The models of the group named Crisol.
    :rtype: list[dict[str, Any]]
    """
    ours = next(group for group in document if group["name"] == "Crisol")
    return list(ours["models"])


CASES = (
    Case(
        "continue",
        CONTINUE_FILE.read_text(encoding="utf-8"),
        yaml.safe_load,
        lambda entry: entry.name,
        "skipped (name exists; --yes replaces)",
        "name",
        lambda document: list(document["models"]),
    ),
    Case(
        "copilot",
        copilot_seed(),
        json.loads,
        lambda entry: entry.model_id,
        "skipped (id exists; --yes replaces)",
        "id",
        copilot_models,
    ),
)


class RacingEditor:
    """
    A real adapter that lets another program touch the file mid-write.

    Every call goes to the adapter; `check` first appends a line to the
    file, the way an editor saving at the wrong moment would.

    :ivar EditorIntegration editor: The real adapter.
    :ivar Path target: The file to touch.
    """

    def __init__(self, editor: EditorIntegration, target: Path) -> None:
        """
        Wrap an adapter.

        :param EditorIntegration editor: The real adapter.
        :param Path target: The file to touch during the check.
        :returns: Nothing.
        :rtype: None
        """
        self.editor = editor
        self.target = target

    @property
    def name(self) -> str:
        """
        Give the name of the real adapter.

        :returns: The name.
        :rtype: str
        """
        return self.editor.name

    def render(
        self, entries: tuple[EditorEntry, ...], base_url: str, version: str
    ) -> str:
        """
        Render with the real adapter.

        :param tuple[EditorEntry, ...] entries: The models.
        :param str base_url: The server URL.
        :param str version: The version.
        :returns: The real text.
        :rtype: str
        """
        return self.editor.render(entries, base_url, version)

    def locate(
        self,
        edition: VsCodeEdition,
        platform: str,
        env: Mapping[str, str],
        home: Path,
    ) -> Path:
        """
        Locate with the real adapter.

        :param VsCodeEdition edition: The VS Code build.
        :param str platform: `sys.platform`.
        :param Mapping[str, str] env: The environment.
        :param Path home: The home directory.
        :returns: The real path.
        :rtype: Path
        """
        return self.editor.locate(edition, platform, env, home)

    def merge(
        self, existing_text: str, rendered: str, replace: bool
    ) -> MergeResult:
        """
        Merge with the real adapter.

        :param str existing_text: The file text.
        :param str rendered: The rendered text.
        :param bool replace: Whether same-name models are replaced.
        :returns: The real merge.
        :rtype: MergeResult
        """
        return self.editor.merge(existing_text, rendered, replace)

    def check(self, written: str, original: str, rendered: str) -> None:
        """
        Touch the file, then check with the real adapter.

        :param str written: The text read back from the temp file.
        :param str original: The text before the merge.
        :param str rendered: The rendered text.
        :returns: Nothing.
        :rtype: None
        """
        with self.target.open("a", encoding="utf-8") as handle:
            handle.write(RACE_NOTE)
        self.editor.check(written, original, rendered)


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


def run_write(
    case: Case,
    target: Path,
    replace: bool = False,
    editor: EditorIntegration | None = None,
) -> str:
    """
    Render the real models and write them with the real safe write.

    :param Case case: The editor.
    :param Path target: The file to create or merge into.
    :param bool replace: Whether same-name models are replaced.
    :param EditorIntegration | None editor: The adapter that merges and
        checks; the real one of the case when None.
    :returns: The summary text.
    :rtype: str
    :raises typer.Exit: When the write fails (the file is unchanged).
    """
    real = editor_of(case)
    rendered = real.render(real_entries(), BASE_URL, VERSION)
    return write_editor_config(
        editor or real, target, rendered, replace, case.skip_label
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
    models = case.models_of(case.parse(text))
    wanted = {case.listed(entry) for entry in real_entries()}
    return [m[case.key] for m in models if m[case.key] in wanted]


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


@dataclass(frozen=True, slots=True)
class SecondRun:
    """
    What the first and the second run of the same models left behind.

    :ivar bytes after_first: The file after the first run.
    :ivar list[str] folder_after_first: The folder listing after it.
    :ivar str summary: The summary of the second run.
    """

    after_first: bytes
    folder_after_first: list[str]
    summary: str


def second_run(case: Case, folder: Path) -> SecondRun:
    """
    Write the real models twice into a seeded file.

    :param Case case: The editor.
    :param Path folder: A temp directory.
    :returns: The state after the first run and the second summary.
    :rtype: SecondRun
    """
    target = seeded(case, folder)
    run_write(case, target)
    after_first = target.read_bytes()
    listing = names_in(folder)
    return SecondRun(after_first, listing, run_write(case, target))


@pytest.mark.parametrize("case", CASES, ids=lambda case: case.name)
def test_a_second_run_leaves_the_file_bytes_alone(
    case: Case, tmp_path: Path
) -> None:
    """
    Writing the same models again does not touch the file.

    :param Case case: The editor.
    :param Path tmp_path: A scratch directory.
    :returns: None; a pass means the bytes equal those after the first run.
    :rtype: None
    """
    run = second_run(case, tmp_path)
    assert (tmp_path / "config-file").read_bytes() == run.after_first


@pytest.mark.parametrize("case", CASES, ids=lambda case: case.name)
def test_a_second_run_says_unchanged_and_lists_the_skipped(
    case: Case, tmp_path: Path
) -> None:
    """
    The second summary tells that nothing was written and why.

    :param Case case: The editor.
    :param Path tmp_path: A scratch directory.
    :returns: None; a pass means the "unchanged" start and the skipped label
        with every model.
    :rtype: None
    """
    summary = second_run(case, tmp_path).summary
    assert summary.startswith("unchanged ")
    names = ", ".join(entry.name for entry in real_entries())
    assert f"{case.skip_label}: {names}" in summary


@pytest.mark.parametrize("case", CASES, ids=lambda case: case.name)
def test_a_second_run_makes_no_new_file_or_backup(
    case: Case, tmp_path: Path
) -> None:
    """
    The folder is as the first run left it, with its one backup.

    :param Case case: The editor.
    :param Path tmp_path: A scratch directory.
    :returns: None; a pass means the same listing and one backup.
    :rtype: None
    """
    run = second_run(case, tmp_path)
    assert names_in(tmp_path) == run.folder_after_first
    assert len(backups_in(tmp_path)) == 1


@pytest.mark.parametrize("case", CASES, ids=lambda case: case.name)
def test_replace_puts_the_models_back_as_rendered(
    case: Case, tmp_path: Path
) -> None:
    """
    `--yes` swaps models that drifted from the rendered ones.

    :param Case case: The editor.
    :param Path tmp_path: A scratch directory.
    :returns: None; a pass means the file after the replace equals the file
        after the first run, and the summary names every replaced model.
    :rtype: None
    """
    target = seeded(case, tmp_path)
    run_write(case, target)
    written = target.read_text(encoding="utf-8")
    drifted = written.replace(BASE_URL + "/v1", MOVED_URL)
    assert drifted != written
    target.write_text(drifted, encoding="utf-8")
    summary = run_write(case, target, replace=True)
    names = ", ".join(entry.name for entry in real_entries())
    assert summary.startswith("wrote ")
    assert f"replaced: {names}" in summary
    assert target.read_text(encoding="utf-8") == written


@pytest.mark.parametrize("case", CASES, ids=lambda case: case.name)
def test_without_replace_the_drifted_models_stay(
    case: Case, tmp_path: Path
) -> None:
    """
    Without `--yes` a model with the same name is skipped, not rewritten.

    :param Case case: The editor.
    :param Path tmp_path: A scratch directory.
    :returns: None; a pass means the drifted file is byte for byte as it
        was and the summary says unchanged.
    :rtype: None
    """
    target = seeded(case, tmp_path)
    run_write(case, target)
    written = target.read_text(encoding="utf-8")
    drifted = written.replace(BASE_URL + "/v1", MOVED_URL)
    target.write_text(drifted, encoding="utf-8")
    summary = run_write(case, target)
    assert summary.startswith("unchanged ")
    assert target.read_text(encoding="utf-8") == drifted


@pytest.mark.parametrize("case", CASES, ids=lambda case: case.name)
def test_a_file_changed_during_the_write_aborts_and_is_kept(
    case: Case, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """
    A file touched between the read and the swap is not overwritten.

    :param Case case: The editor.
    :param Path tmp_path: A scratch directory.
    :param pytest.CaptureFixture[str] capsys: Captures the error line.
    :returns: None; a pass means exit 1 with the "changed while writing"
        message, the other program's bytes kept, and no temp or backup.
    :rtype: None
    """
    target = seeded(case, tmp_path)
    racing = RacingEditor(editor_of(case), target)
    with pytest.raises(typer.Exit) as raised:
        run_write(case, target, editor=racing)
    assert raised.value.exit_code == 1
    assert CHANGED_WHILE_WRITING in capsys.readouterr().err
    assert target.read_text(encoding="utf-8") == case.seed + RACE_NOTE
    assert names_in(tmp_path) == [target.name]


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
