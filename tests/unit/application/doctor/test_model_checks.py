"""Tests for the model-file doctor checks (plan section 7).

They run on injected functions and in-memory fakes, so no disk, Docker or
`.env` file is touched.

The file is ordered constants, functions, then tests.
"""

from collections.abc import Mapping
from pathlib import Path

import pytest

from crisol.application.doctor.check import CheckResult, Status
from crisol.application.doctor.model_checks import (
    ModelFilesCheck,
    ModelsFolderCheck,
)
from crisol.domain.errors import SourceUnavailable
from crisol.domain.model_files import ModelFile, ModelSource
from crisol.domain.models import ModelRole, ModelSpec
from crisol.infrastructure.fakes import InMemoryRegistry

SOURCE = ModelSource("org/repo", "a.gguf")
MODELS = Path("/srv/models")
COMPOSE_DIR = Path("/srv/crisol/deploy/runtime")


def spec(
    alias: str,
    file: str | None = None,
    source: ModelSource | None = None,
) -> ModelSpec:
    """
    Build a base model spec.

    :param str alias: The id.
    :param str | None file: The GGUF file name.
    :param ModelSource | None source: Where `pull` fetches it from.
    :returns: The spec.
    :rtype: ModelSpec
    """
    roles = frozenset(ModelRole)
    return ModelSpec(alias, alias, roles, None, file, source)


def files_of(*names: str) -> tuple[ModelFile, ...]:
    """
    Build the files a store would list.

    :param str names: The file names.
    :returns: One file of 1 byte per name.
    :rtype: tuple[ModelFile, ...]
    """
    return tuple(ModelFile(name, 1) for name in names)


def files_check(specs: list[ModelSpec], *on_disk: str) -> ModelFilesCheck:
    """
    Build the check over a registry and a store listing `on_disk`.

    :param list[ModelSpec] specs: The registered models.
    :param str on_disk: The names the store lists.
    :returns: The check.
    :rtype: ModelFilesCheck
    """
    return ModelFilesCheck(InMemoryRegistry(specs), lambda: files_of(*on_disk))


def broken_store() -> tuple[ModelFile, ...]:
    """
    Fail like a store whose folder cannot be listed.

    :returns: Never.
    :rtype: tuple[ModelFile, ...]
    :raises OSError: Always.
    """
    raise OSError("permission denied")


def folder_check(
    env: Mapping[str, str] | None, models_dir: Path = MODELS
) -> CheckResult:
    """
    Run the folder check over a fixed `.env` content.

    :param Mapping[str, str] | None env: What the reader returns.
    :param Path models_dir: The configured folder.
    :returns: Its result.
    :rtype: CheckResult
    """
    return ModelsFolderCheck(models_dir, lambda: env, COMPOSE_DIR).run()


def test_files_pass_when_every_file_is_present() -> None:
    """
    Every registered file on disk is a PASS with no hint.

    :returns: Nothing. Passes when PASS and no hint.
    :rtype: None
    """
    result = files_check([spec("a", "a.gguf")], "a.gguf").run()
    assert result.status is Status.PASS
    assert result.fix_hint is None


def test_files_pass_when_no_model_names_a_file() -> None:
    """
    A model with no `file` has nothing to be missing.

    :returns: Nothing. Passes when PASS.
    :rtype: None
    """
    assert files_check([spec("a")]).run().status is Status.PASS


def test_files_warn_names_the_missing_ids_and_the_commands() -> None:
    """
    A missing file with a source is a WARN naming the pull and remove cmds.

    :returns: Nothing. Passes when WARN, the id is in the message and the
        hint holds both commands for it; the present one is not named.
    :rtype: None
    """
    specs = [spec("a", "a.gguf", SOURCE), spec("b", "b.gguf", SOURCE)]
    result = files_check(specs, "b.gguf").run()
    assert result.status is Status.WARN
    assert "a" in result.message
    assert result.fix_hint is not None
    assert "crisol model pull a" in result.fix_hint
    assert "crisol model remove a --all" in result.fix_hint
    assert "model pull b" not in result.fix_hint
    assert "optional" in result.fix_hint


def test_files_warn_says_which_missing_ids_have_no_source() -> None:
    """
    A missing file with no source cannot be pulled and the hint says so.

    :returns: Nothing. Passes when the hint does not offer a pull and says
        the id has no source.
    :rtype: None
    """
    result = files_check([spec("a", "a.gguf")]).run()
    assert result.status is Status.WARN
    assert result.fix_hint is not None
    assert "model pull" not in result.fix_hint
    assert "no source" in result.fix_hint


def test_files_in_a_subfolder_are_not_reported_missing() -> None:
    """
    A `file` with a folder part cannot be seen by the store, so it is
    said to be not checked instead of missing.

    :returns: Nothing. Passes when PASS and the message says not checked.
    :rtype: None
    """
    result = files_check([spec("a", "sub/a.gguf")]).run()
    assert result.status is Status.PASS
    assert "not checked" in result.message
    assert "sub/a.gguf" not in result.message


def test_files_warn_skipped_when_the_store_cannot_be_read() -> None:
    """
    A store that fails is a "skipped" WARN, never an exception.

    :returns: Nothing. Passes when WARN and the message starts "skipped".
    :rtype: None
    """
    registry = InMemoryRegistry([spec("a", "a.gguf")])
    check = ModelFilesCheck(registry, broken_store)
    result = check.run()
    assert result.status is Status.WARN
    assert result.message.startswith("skipped")


def test_files_warn_skipped_for_a_store_error() -> None:
    """
    A store-level error is also a "skipped" WARN.

    :returns: Nothing. Passes when WARN and the message starts "skipped".
    :rtype: None
    """

    def unreachable() -> tuple[ModelFile, ...]:
        raise SourceUnavailable("down")

    registry = InMemoryRegistry([spec("a", "a.gguf")])
    check = ModelFilesCheck(registry, unreachable)
    assert check.run().message.startswith("skipped")


def test_files_warn_skipped_when_nothing_is_wired() -> None:
    """
    No store (the fake runtime) is a "skipped" WARN.

    :returns: Nothing. Passes when WARN and the message starts "skipped".
    :rtype: None
    """
    result = ModelFilesCheck(InMemoryRegistry([]), None).run()
    assert result.status is Status.WARN
    assert result.message.startswith("skipped")


def test_folder_passes_when_both_are_the_same() -> None:
    """
    The same folder on both sides is a PASS.

    :returns: Nothing. Passes when PASS and no hint.
    :rtype: None
    """
    result = folder_check({"MODELS_DIR": "/srv/models"})
    assert result.status is Status.PASS
    assert result.fix_hint is None


def test_folder_ignores_a_trailing_slash() -> None:
    """
    `/srv/models/` and `/srv/models` are the same folder.

    :returns: Nothing. Passes when PASS.
    :rtype: None
    """
    assert folder_check({"MODELS_DIR": "/srv/models/"}).status is Status.PASS


def test_folder_resolves_a_relative_value_against_the_compose_dir() -> None:
    """
    Compose reads a relative `MODELS_DIR` from its own folder.

    :returns: Nothing. Passes when PASS for a value that points at the
        configured folder from the compose folder.
    :rtype: None
    """
    models = Path("/srv/crisol/deploy/runtime/models")
    result = folder_check({"MODELS_DIR": "./models"}, models)
    assert result.status is Status.PASS


def test_folder_warns_when_they_differ() -> None:
    """
    Different folders are a WARN naming both and a fix.

    :returns: Nothing. Passes when WARN, both paths are in the message and
        the hint names both variables.
    :rtype: None
    """
    result = folder_check({"MODELS_DIR": "/other/models"})
    assert result.status is Status.WARN
    assert "/srv/models" in result.message
    assert "/other/models" in result.message
    assert result.fix_hint is not None
    assert "CRISOL_MODELS_DIR" in result.fix_hint
    assert "MODELS_DIR" in result.fix_hint


def test_folder_not_checked_when_the_env_cannot_be_read() -> None:
    """
    An unreadable `.env` is a WARN that says "not checked".

    :returns: Nothing. Passes when WARN and "not checked" is in the message.
    :rtype: None
    """
    result = folder_check(None)
    assert result.status is Status.WARN
    assert "not checked" in result.message


def test_folder_not_checked_when_models_dir_is_not_set() -> None:
    """
    An `.env` without `MODELS_DIR` (or an empty one) is "not checked".

    :returns: Nothing. Passes when both cases are a WARN "not checked".
    :rtype: None
    """
    for env in ({}, {"MODELS_DIR": ""}):
        result = folder_check(env)
        assert result.status is Status.WARN
        assert "not checked" in result.message


def test_folder_not_checked_when_nothing_is_wired() -> None:
    """
    No reader (the fake runtime) is "not checked" too.

    :returns: Nothing. Passes when WARN and "not checked" is in the message.
    :rtype: None
    """
    result = ModelsFolderCheck(MODELS, None, COMPOSE_DIR).run()
    assert result.status is Status.WARN
    assert "not checked" in result.message


def test_folder_not_checked_names_the_env_file_it_looked_in() -> None:
    """
    The "no MODELS_DIR" message says which file was read.

    :returns: None; a pass means the message holds the `.env` path.
    :rtype: None
    """
    result = folder_check({})
    assert str(COMPOSE_DIR / ".env") in result.message


def test_folder_expands_the_home_folder(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    A `~` in the configured folder is read as the home folder.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: A folder used as the home.
    :returns: None; a pass means PASS when MODELS_DIR is the expansion.
    :rtype: None
    """
    monkeypatch.setenv("HOME", str(tmp_path))
    result = folder_check({"MODELS_DIR": f"{tmp_path}/m"}, Path("~/m"))
    assert result.status is Status.PASS


@pytest.mark.parametrize(
    "mounted",
    ["./models/../models", "./a/./../models", "../runtime/./models"],
)
def test_folder_ignores_dot_and_dotdot_parts(mounted: str) -> None:
    """
    `.` and `..` parts do not make two spellings differ.

    :param str mounted: A spelling of the compose folder's `models`.
    :returns: None; a pass means PASS.
    :rtype: None
    """
    result = folder_check({"MODELS_DIR": mounted}, COMPOSE_DIR / "models")
    assert result.status is Status.PASS


def test_files_warn_names_every_missing_id_and_joins_the_hints() -> None:
    """
    Two missing files are both in the message; the hint has one clause
    each, joined by a semicolon.

    :returns: None; a pass means both ids are in the message and the hint
        has both pull commands separated by "; ".
    :rtype: None
    """
    specs = [spec("a", "a.gguf", SOURCE), spec("b", "b.gguf", SOURCE)]
    result = files_check(specs).run()
    assert "a, b" in result.message
    assert result.fix_hint is not None
    clauses = result.fix_hint.split("; ")
    assert len(clauses) == 2
    assert "crisol model pull a" in clauses[0]
    assert "crisol model pull b" in clauses[1]


def test_folder_resolves_a_relative_models_dir_against_the_cwd(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    A relative `CRISOL_MODELS_DIR` means a folder under the working
    directory, not under the compose folder.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: A folder used as the working directory.
    :returns: None; a pass means PASS when MODELS_DIR is that folder.
    :rtype: None
    """
    monkeypatch.chdir(tmp_path)
    result = folder_check({"MODELS_DIR": str(tmp_path / "m")}, Path("m"))
    assert result.status is Status.PASS


@pytest.mark.parametrize("spelling", ["$HOME/m", "${HOME}/m"])
def test_folder_expands_environment_variables(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, spelling: str
) -> None:
    """
    `$HOME` and `${HOME}` in `MODELS_DIR` are read as the variable.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: A folder used as the home.
    :param str spelling: How the variable is written.
    :returns: None; a pass means PASS against the expanded folder.
    :rtype: None
    """
    monkeypatch.setenv("HOME", str(tmp_path))
    result = folder_check({"MODELS_DIR": spelling}, tmp_path / "m")
    assert result.status is Status.PASS


def test_folder_follows_symlinks_on_both_sides(tmp_path: Path) -> None:
    """
    A link and the folder it points to are the same folder.

    :param Path tmp_path: A folder holding the real folder and the link.
    :returns: None; a pass means PASS in both directions.
    :rtype: None
    """
    real = tmp_path / "real"
    real.mkdir()
    link = tmp_path / "link"
    link.symlink_to(real)
    assert folder_check({"MODELS_DIR": str(real)}, link).status is Status.PASS
    assert folder_check({"MODELS_DIR": str(link)}, real).status is Status.PASS


def test_folder_messages_name_the_env_not_the_container() -> None:
    """
    The messages say they compare the `.env`, not what a container mounts.

    :returns: None. A pass means both texts name `MODELS_DIR` in the `.env`
        next to the config and neither says "container".
    :rtype: None
    """
    same = folder_check({"MODELS_DIR": str(MODELS)})
    other = folder_check({"MODELS_DIR": "/elsewhere"})

    assert "the .env" in same.message
    assert "MODELS_DIR" in other.message
    assert "/elsewhere" in other.message
    assert "the .env next to the config sets MODELS_DIR to" in other.message
    for result in (same, other):
        assert "container" not in result.message
