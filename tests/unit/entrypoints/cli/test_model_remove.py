"""Tests for `crisol model remove`.

They run on real files in a temporary directory. The runtime is a fake and
docker fails the test if reached, and the llama-swap config must stay
unchanged: `remove` edits `models.yaml` and deletes files only.

The file is ordered constants, classes, functions, then tests.
"""

from collections.abc import Sequence
from pathlib import Path

import pytest
from typer.testing import CliRunner

from crisol.domain.errors import ModelStoreError
from crisol.domain.model_files import ModelFile
from crisol.domain.models import RunningModel
from crisol.entrypoints.cli.main import app
from crisol.infrastructure.fakes.model_store import FakeModelStore
from crisol.infrastructure.fakes.runtime import FakeRuntime
from tests.unit.bootstrap_support import patch_bootstrap
from tests.unit.entrypoints.cli.docker_support import forbid_docker

RUNNER = CliRunner()
BASE_ID = "qwen3-8b-q4_k_m"
FILE = "Qwen3-8B-Q4_K_M.gguf"
MODELS = """\
# Keep this comment.
shared:
  base: llama-server --port ${PORT}
  ttl: 900
models:
  - alias: qwen3-8b-q4_k_m
    id: qwen3-8b-q4_k_m
    file: Qwen3-8B-Q4_K_M.gguf
    roles: [chat]
    context_length: 16384
    presets:
      long:
        context_length: 32768
  - alias: qwen3-14b-q4_k_m
    id: qwen3-14b-q4_k_m
    file: Qwen3-14B-Q4_K_M.gguf
    roles: [chat]
    context_length: 8192
"""


class Project:
    """
    The files of a pretend checkout.

    :ivar Path models: The models file.
    :ivar Path config: The llama-swap config file.
    :ivar Path directory: The models directory with two GGUF files.
    """

    def __init__(self, root: Path) -> None:
        """
        Create the files.

        :param Path root: An empty directory.
        :returns: Nothing.
        :rtype: None
        """
        self.models = root / "models.yaml"
        self.config = root / "llama-swap.yaml"
        self.directory = root / "gguf"
        self.directory.mkdir()
        self.models.write_text(MODELS)
        self.config.write_text("old: config\n")
        (self.directory / FILE).write_bytes(b"x")
        (self.directory / "Qwen3-14B-Q4_K_M.gguf").write_bytes(b"y")

    def snapshot(self) -> tuple[str, str, list[str]]:
        """
        Read the state of every file.

        :returns: The models text, the config text, the GGUF names.
        :rtype: tuple[str, str, list[str]]
        """
        names = sorted(path.name for path in self.directory.iterdir())
        return self.models.read_text(), self.config.read_text(), names


def use_runtime(
    monkeypatch: pytest.MonkeyPatch,
    running: Sequence[str] = (),
    reachable: bool = True,
) -> None:
    """
    Replace the runtime the command builds.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Sequence[str] running: The loaded ids.
    :param bool reachable: False plays llama-swap being down.
    :returns: Nothing.
    :rtype: None
    """
    loaded = [RunningModel(name, "ready", None) for name in running]
    fake = FakeRuntime(available=running, running=loaded, reachable=reachable)
    patch_bootstrap(monkeypatch, "build_runtime", lambda _s: fake)


class FailingStore(FakeModelStore):
    """
    A fake store that cannot list its files.
    """

    def files(self) -> tuple[ModelFile, ...]:
        """
        Fail as a store whose directory cannot be read.

        :returns: Never.
        :rtype: tuple[ModelFile, ...]
        :raises ModelStoreError: Always.
        """
        raise ModelStoreError("models directory is unreadable")


@pytest.fixture
def project(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Project:
    """
    Point the settings at temporary files; nothing is loaded, docker forbidden.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: An empty directory.
    :returns: The files.
    :rtype: Project
    """
    made = Project(tmp_path)
    (tmp_path / "none.yaml").write_text("{}\n")
    monkeypatch.setenv("CRISOL_CONFIG", str(tmp_path / "none.yaml"))
    monkeypatch.setenv("CRISOL_MODELS_FILE", str(made.models))
    monkeypatch.setenv("CRISOL_LLAMA_SWAP_CONFIG", str(made.config))
    monkeypatch.setenv("CRISOL_MODELS_DIR", str(made.directory))
    patch_bootstrap(monkeypatch, "run_captured", forbid_docker)
    use_runtime(monkeypatch)
    return made


def test_remove_file_deletes_only_the_file(project: Project) -> None:
    """
    `--file` deletes the GGUF and keeps models.yaml and the config.

    :param Project project: The temporary files.
    :returns: None; a pass means exit 0, only the file gone.
    :rtype: None
    """
    result = RUNNER.invoke(app, ["model", "remove", BASE_ID, "--file"])
    assert result.exit_code == 0, result.output
    models, config, names = project.snapshot()
    assert (models, config) == (MODELS, "old: config\n")
    assert names == ["Qwen3-14B-Q4_K_M.gguf"]
    assert FILE in result.output


def test_remove_presets_keeps_the_entry_and_the_file(
    project: Project,
) -> None:
    """
    `--presets` drops the presets from models.yaml, not from the config.

    :param Project project: The temporary files.
    :returns: None; a pass means no `long` in models.yaml, the entry and
        the file kept, the config unchanged and the apply line printed.
    :rtype: None
    """
    args = ["model", "remove", BASE_ID, "--presets"]
    result = RUNNER.invoke(app, args)
    assert result.exit_code == 0, result.output
    models, config, names = project.snapshot()
    assert "long" not in models
    assert f"id: {BASE_ID}\n" in models
    assert config == "old: config\n"
    assert len(names) == 2
    assert "run 'crisol model apply'" in result.output


def test_remove_all_deletes_entry_and_file_not_the_config(
    project: Project,
) -> None:
    """
    `--all` removes the file, the presets and the entry itself.

    :param Project project: The temporary files.
    :returns: None; a pass means the other model is untouched, comment
        kept and the config unchanged.
    :rtype: None
    """
    result = RUNNER.invoke(app, ["model", "remove", BASE_ID, "--all"])
    assert result.exit_code == 0, result.output
    models, config, names = project.snapshot()
    assert models.startswith("# Keep this comment.\n")
    assert BASE_ID not in models
    assert "qwen3-14b-q4_k_m" in models
    assert config == "old: config\n"
    assert names == ["Qwen3-14B-Q4_K_M.gguf"]


@pytest.mark.parametrize(
    "args",
    [["--all"], ["--presets"], [f"{BASE_ID}:long"]],
)
def test_a_crlf_models_file_stays_crlf(
    project: Project, args: list[str]
) -> None:
    """
    Removing through the real read and write keeps every ending CRLF.

    :param Project project: The temporary files.
    :param list[str] args: A flag, or a preset id to remove.
    :returns: None; a pass means each line of the file ends in CRLF.
    :rtype: None
    """
    project.models.write_bytes(MODELS.replace("\n", "\r\n").encode())
    target = BASE_ID if args[0].startswith("--") else args[0]
    flags = args if args[0].startswith("--") else []
    result = RUNNER.invoke(app, ["model", "remove", target, *flags])
    assert result.exit_code == 0, result.output
    data = project.models.read_bytes()
    assert data.count(b"\r\n") == data.count(b"\n") > 0


def test_remove_all_with_the_file_already_gone(project: Project) -> None:
    """
    `--all` finishes the removal and says the file was already missing.

    :param Project project: The temporary files.
    :returns: None; a pass means exit 0, the entry gone from models.yaml,
        the config unchanged and the output saying the file was missing.
    :rtype: None
    """
    (project.directory / FILE).unlink()
    result = RUNNER.invoke(app, ["model", "remove", BASE_ID, "--all"])
    assert result.exit_code == 0, result.output
    models, config, _ = project.snapshot()
    assert BASE_ID not in models
    assert config == "old: config\n"
    assert "already missing" in result.output


def test_remove_a_preset_needs_no_flag(project: Project) -> None:
    """
    `<base>:<preset>` deletes only that preset and never a file.

    :param Project project: The temporary files.
    :returns: None; a pass means the preset is gone from models.yaml and
        the config and both files stay.
    :rtype: None
    """
    result = RUNNER.invoke(app, ["model", "remove", f"{BASE_ID}:long"])
    assert result.exit_code == 0, result.output
    models, config, names = project.snapshot()
    assert "long" not in models
    assert config == "old: config\n"
    assert len(names) == 2


@pytest.mark.parametrize(
    "args", [["--presets"], [f"{BASE_ID}:long"]], ids=["presets", "preset"]
)
def test_removing_presets_needs_no_runtime(
    project: Project, monkeypatch: pytest.MonkeyPatch, args: list[str]
) -> None:
    """
    Presets live in models.yaml only, so a loaded or unreachable
    llama-swap does not matter.

    :param Project project: The temporary files.
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param list[str] args: `--presets`, or the preset id on its own.
    :returns: None; a pass means exit 0 and the preset gone from models.yaml
        while llama-swap is unreachable.
    :rtype: None
    """
    use_runtime(monkeypatch, running=[BASE_ID], reachable=False)
    target = BASE_ID if args[0].startswith("--") else args[0]
    flags = args if args[0].startswith("--") else []
    result = RUNNER.invoke(app, ["model", "remove", target, *flags])
    assert result.exit_code == 0, result.output
    assert "long" not in project.models.read_text()


def test_a_loaded_preset_refuses_and_changes_nothing(
    project: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    A loaded preset of the base blocks `--all`.

    :param Project project: The temporary files.
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None; a pass means exit 1, the id named, the real unload
        command suggested and files unchanged.
    :rtype: None
    """
    use_runtime(monkeypatch, running=[f"{BASE_ID}:long"])
    before = project.snapshot()
    result = RUNNER.invoke(app, ["model", "remove", BASE_ID, "--all"])
    assert result.exit_code == 1
    assert f"{BASE_ID}:long" in result.output
    assert "'crisol runtime unload <id>' (or '--all')" in result.output
    assert project.snapshot() == before


def test_an_unreachable_llama_swap_refuses(
    project: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    When llama-swap cannot be asked, the removal is refused.

    :param Project project: The temporary files.
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None; a pass means exit 1 and files unchanged.
    :rtype: None
    """
    use_runtime(monkeypatch, reachable=False)
    before = project.snapshot()
    result = RUNNER.invoke(app, ["model", "remove", BASE_ID, "--file"])
    assert result.exit_code == 1
    assert "error:" in result.output
    assert project.snapshot() == before


def test_a_bare_base_and_flags_on_a_preset_are_errors(
    project: Project,
) -> None:
    """
    No flag on a base, or a flag on a preset id, exits 1 untouched.

    :param Project project: The temporary files.
    :returns: None; a pass means both fail, the first listing the flags.
    :rtype: None
    """
    before = project.snapshot()
    bare = RUNNER.invoke(app, ["model", "remove", BASE_ID])
    flagged = RUNNER.invoke(
        app, ["model", "remove", f"{BASE_ID}:long", "--file"]
    )
    assert (bare.exit_code, flagged.exit_code) == (1, 1)
    assert "--presets" in bare.output
    assert project.snapshot() == before


@pytest.mark.usefixtures("project")
def test_an_unknown_id_exits_1() -> None:
    """
    An id that is not registered is an error.

    :returns: None; a pass means exit 1 and the id in the message.
    :rtype: None
    """
    result = RUNNER.invoke(app, ["model", "remove", "nope-1b-q4", "--all"])
    assert result.exit_code == 1
    assert "nope-1b-q4" in result.output


def test_a_file_missing_on_disk_exits_1_untouched(project: Project) -> None:
    """
    `--file` with the GGUF already gone fails before changing anything.

    :param Project project: The temporary files.
    :returns: None; a pass means exit 1 and unchanged files.
    :rtype: None
    """
    (project.directory / FILE).unlink()
    before = project.snapshot()
    result = RUNNER.invoke(app, ["model", "remove", BASE_ID, "--file"])
    assert result.exit_code == 1
    assert FILE in result.output
    assert project.snapshot() == before


@pytest.mark.parametrize(
    "args", [["--presets"], [f"{BASE_ID}:long"]], ids=["presets", "preset"]
)
def test_presets_go_while_loaded_and_apply_then_asks(
    project: Project, monkeypatch: pytest.MonkeyPatch, args: list[str]
) -> None:
    """
    Removing presets works with the model loaded; the unload waits for apply.

    :param Project project: The temporary files.
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param list[str] args: `--presets`, or the preset id on its own.
    :returns: None; a pass means `remove` exits 0 with llama-swap reachable
        and the model loaded, the llama-swap config is untouched, and a
        following `apply` asks before unloading and writes nothing when
        declined.
    :rtype: None
    """
    use_runtime(monkeypatch, running=[BASE_ID])
    target = BASE_ID if args[0].startswith("--") else args[0]
    flags = args if args[0].startswith("--") else []
    result = RUNNER.invoke(app, ["model", "remove", target, *flags])
    assert result.exit_code == 0, result.output
    assert "long" not in project.models.read_text()
    assert project.config.read_text() == "old: config\n"
    applied = RUNNER.invoke(app, ["model", "apply"], input="n\n")
    assert applied.exit_code == 1
    assert f"this unloads {BASE_ID}; continue?" in applied.output
    assert project.config.read_text() == "old: config\n"


def test_a_store_failure_is_an_error_line_not_a_traceback(
    project: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    A `ModelStoreError` from the store is reported as `error: <msg>`.

    :param Project project: The temporary files.
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None; a pass means exit 1, the message prefixed with
        `error: ` on stderr and no exception left on the result.
    :rtype: None
    """
    store = FailingStore()
    patch_bootstrap(monkeypatch, "build_model_store", lambda _s: store)
    result = RUNNER.invoke(app, ["model", "remove", BASE_ID, "--file"])
    assert result.exit_code == 1
    assert result.exception is None or isinstance(result.exception, SystemExit)
    assert result.stderr.startswith("error: ")
    assert "models directory is unreadable" in result.stderr
    assert "Traceback" not in result.output
    assert project.snapshot()[0] == MODELS
