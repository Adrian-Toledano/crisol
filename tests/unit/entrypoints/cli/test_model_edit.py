"""Tests for `crisol model add` and `crisol model set`.

They run on real files in a temporary directory. They must edit
`models.yaml` only: docker is replaced by a runner that fails the test if it
is reached, and the llama-swap config must stay byte for byte as it was.

The file is ordered constants, classes, functions, then tests.
"""

from pathlib import Path

import pytest
from typer.testing import CliRunner

from crisol.entrypoints.cli.main import app
from tests.unit.bootstrap_support import patch_bootstrap
from tests.unit.entrypoints.cli.docker_support import forbid_docker

RUNNER = CliRunner()
BASE_ID = "qwen3-8b-q4_k_m"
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
"""
ADD_BASE = [
    "model",
    "add",
    "qwen3-14b-q4_k_m",
    "--file",
    "Qwen3-14B-Q4_K_M.gguf",
    "--ctx-size",
    "8192",
]


class Project:
    """
    The files of a pretend checkout.

    :ivar Path models: The models file.
    :ivar Path config: The llama-swap config file.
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
        self.models.write_text(MODELS)
        self.config.write_text("old: config\n")

    def snapshot(self) -> tuple[str, str]:
        """
        Read both files.

        :returns: The models text and the config text.
        :rtype: tuple[str, str]
        """
        return self.models.read_text(), self.config.read_text()


@pytest.fixture
def project(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Project:
    """
    Point the settings at temporary files and forbid docker.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: An empty directory.
    :returns: The files; any call to docker fails the test.
    :rtype: Project
    """
    made = Project(tmp_path)
    monkeypatch.setenv("CRISOL_CONFIG", str(tmp_path / "none.yaml"))
    (tmp_path / "none.yaml").write_text("{}\n")
    monkeypatch.setenv("CRISOL_MODELS_FILE", str(made.models))
    monkeypatch.setenv("CRISOL_LLAMA_SWAP_CONFIG", str(made.config))
    patch_bootstrap(monkeypatch, "run_captured", forbid_docker)
    return made


def test_add_a_base_writes_models_yaml_and_not_the_config(
    project: Project,
) -> None:
    """
    A new base is appended to models.yaml; llama-swap's config is left alone.

    :param Project project: The temporary files.
    :returns: None; a pass means exit 0, the comment kept, the entry in
        models.yaml, the config unchanged and the apply line printed.
    :rtype: None
    """
    result = RUNNER.invoke(app, ADD_BASE)
    assert result.exit_code == 0, result.output
    text = project.models.read_text()
    assert text.startswith(MODELS)
    assert "id: qwen3-14b-q4_k_m" in text
    assert "file: Qwen3-14B-Q4_K_M.gguf" in text
    assert "context_length: 8192" in text
    assert project.config.read_text() == "old: config\n"
    assert "added qwen3-14b-q4_k_m" in result.output
    assert "run 'crisol model apply'" in result.output


def test_add_a_preset_changes_the_entry_in_models_yaml(
    project: Project,
) -> None:
    """
    A preset is added to its base, with its own ctx, flag and ttl.

    :param Project project: The temporary files.
    :returns: None; a pass means the preset is in models.yaml and the
        config is untouched.
    :rtype: None
    """
    args = ["model", "add", f"{BASE_ID}:long", "--ctx-size", "32768"]
    args += ["--flag", "--no-mmap", "--ttl", "300"]
    result = RUNNER.invoke(app, args)
    assert result.exit_code == 0, result.output
    text = project.models.read_text()
    assert "long:" in text
    assert "context_length: 32768" in text
    assert "--no-mmap" in text
    assert "ttl: 300" in text
    assert project.config.read_text() == "old: config\n"


def test_flags_are_repeatable_and_keep_their_spaces(project: Project) -> None:
    """
    Several `--flag` values each become one entry of the flag list.

    :param Project project: The temporary files.
    :returns: None; a pass means both flags are in models.yaml, the first
        with its space.
    :rtype: None
    """
    args = [*ADD_BASE, "--flag", "--n-cpu-moe 28", "--flag=--no-mmap"]
    result = RUNNER.invoke(app, args)
    assert result.exit_code == 0, result.output
    text = project.models.read_text()
    assert "--n-cpu-moe 28" in text
    assert "--no-mmap" in text


def test_set_changes_a_base_in_models_yaml_only(project: Project) -> None:
    """
    `set` rewrites the entry in models.yaml and leaves the config alone.

    :param Project project: The temporary files.
    :returns: None; a pass means ctx and ttl changed in models.yaml only.
    :rtype: None
    """
    result = RUNNER.invoke(
        app, ["model", "set", BASE_ID, "--ctx-size", "4096", "--ttl", "60"]
    )
    assert result.exit_code == 0, result.output
    assert "updated qwen3-8b-q4_k_m" in result.output
    text = project.models.read_text()
    assert "context_length: 4096" in text
    assert "ttl: 60" in text
    assert project.config.read_text() == "old: config\n"
    assert "run 'crisol model apply'" in result.output


def test_set_with_the_current_values_says_nothing_changed(
    project: Project,
) -> None:
    """
    `set` to the values already there writes nothing and says so.

    :param Project project: The temporary files.
    :returns: None; a pass means exit 0, no "updated", files untouched.
    :rtype: None
    """
    RUNNER.invoke(app, ["model", "set", BASE_ID, "--ctx-size", "4096"])
    before = project.snapshot()
    args = ["model", "set", BASE_ID, "--ctx-size", "4096"]
    result = RUNNER.invoke(app, args)
    assert result.exit_code == 0, result.output
    assert "nothing changed" in result.output
    assert "updated" not in result.output
    assert project.snapshot() == before


@pytest.mark.parametrize(
    "args",
    [
        ADD_BASE,
        ["model", "set", BASE_ID, "--ctx-size", "4096"],
        ["model", "add", f"{BASE_ID}:long", "--ctx-size", "32768"],
    ],
)
def test_a_crlf_models_file_stays_crlf(
    project: Project, args: list[str]
) -> None:
    """
    Editing through the real read and write keeps every line ending CRLF.

    :param Project project: The temporary files.
    :param list[str] args: The command.
    :returns: None; a pass means each line of the file ends in CRLF.
    :rtype: None
    """
    project.models.write_bytes(MODELS.replace("\n", "\r\n").encode())
    result = RUNNER.invoke(app, args)
    assert result.exit_code == 0, result.output
    data = project.models.read_bytes()
    assert data.count(b"\r\n") == data.count(b"\n") > 0


@pytest.mark.parametrize(
    ("args", "message"),
    [
        (["add", BASE_ID, "--ctx-size", "1", "--file", "a"], "already"),
        (["add", "Bad_Id", "--ctx-size", "1", "--file", "a"], "canonical"),
        (["add", "qwen3-14b-q4_k_m:x", "--ttl", "5"], "not registered"),
        (["add", f"{BASE_ID}:x"], "nothing to set"),
        (["add", "qwen3-14b-q4_k_m", "--file", "a"], "--ctx-size"),
        (["set", "qwen3-14b-q4_k_m", "--ttl", "5"], "unknown model"),
        (["set", f"{BASE_ID}:typo", "--ttl", "5"], "unknown model"),
        (["set", BASE_ID], "nothing to set"),
        (["set", f"{BASE_ID}", "--flag", "--ctx-size 5"], "flags"),
        (["set", f"{BASE_ID}", "--file", "../x"], "file"),
        (["add", "a:b:c", "--ttl", "1"], "model id"),
    ],
)
def test_a_wrong_command_fails_and_changes_nothing(
    project: Project, args: list[str], message: str
) -> None:
    """
    Every refusal exits 1, names the problem and leaves both files alone.

    :param Project project: The temporary files.
    :param list[str] args: The arguments after `model`.
    :param str message: Text the output must contain.
    :returns: None; a pass means exit 1, the text and unchanged files.
    :rtype: None
    """
    before = project.snapshot()
    result = RUNNER.invoke(app, ["model", *args])
    assert result.exit_code == 1, result.output
    assert message in result.output
    assert project.snapshot() == before


def test_a_missing_models_file_is_an_error(
    project: Project, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    No models file is reported, with its path, and creates nothing.

    :param Project project: The temporary files.
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: The temporary directory.
    :returns: None; a pass means exit 1, the path in the output, no file.
    :rtype: None
    """
    missing = tmp_path / "nope.yaml"
    monkeypatch.setenv("CRISOL_MODELS_FILE", str(missing))
    result = RUNNER.invoke(app, ADD_BASE)
    assert result.exit_code == 1
    assert str(missing) in result.output
    assert not missing.exists()
    assert project.config.read_text() == "old: config\n"


def test_add_passes_every_source_option_to_the_entry(
    project: Project,
) -> None:
    """
    The alias, repository, source file and revision reach models.yaml.

    :param Project project: The temporary files.
    :returns: None; a pass means each given value is written under its own
        key, and the report names the models file.
    :rtype: None
    """
    args = ["model", "add", "qwen3-14b-q4_k_m", "--file", "q.gguf"]
    args += ["--ctx-size", "4096"]
    args += ["--alias", "big", "--repo", "org/repo"]
    args += ["--source-file", "remote.gguf", "--revision", "v9"]
    result = RUNNER.invoke(app, args)
    assert result.exit_code == 0, result.output
    text = project.models.read_text()
    assert "alias: big" in text
    assert "org/repo" in text
    assert "remote.gguf" in text
    assert "v9" in text
    assert f"in {project.models}\n" in result.output


def test_add_and_set_pin_a_sha256_in_the_source(project: Project) -> None:
    """
    `--sha256` is written under `source` and survives a later `set`.

    :param Project project: The temporary files.
    :returns: None; a pass means the digest is in models.yaml after `add`
        and still there after a `--revision` change.
    :rtype: None
    """
    pin = "ab" * 32
    args = ["model", "add", "qwen3-14b-q4_k_m", "--file", "q.gguf"]
    args += ["--ctx-size", "4096", "--repo", "org/repo", "--sha256", pin]
    assert RUNNER.invoke(app, args).exit_code == 0
    assert pin in project.models.read_text()
    changed = RUNNER.invoke(
        app, ["model", "set", "qwen3-14b-q4_k_m", "--revision", "v2"]
    )
    assert changed.exit_code == 0, changed.output
    assert pin in project.models.read_text()


def test_a_bad_sha256_changes_nothing(project: Project) -> None:
    """
    A digest that is not 64 hex characters is refused before any write.

    :param Project project: The temporary files.
    :returns: None; a pass means exit 1, the message names sha256 and the
        files are as they were.
    :rtype: None
    """
    before = project.snapshot()
    args = ["model", "set", BASE_ID, "--repo", "org/repo", "--sha256", "xyz"]
    result = RUNNER.invoke(app, args)
    assert result.exit_code == 1
    assert "sha256" in result.output
    assert project.snapshot() == before
