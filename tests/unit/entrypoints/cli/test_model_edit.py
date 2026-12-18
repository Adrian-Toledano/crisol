"""Tests for `crisol model add` and `crisol model set`.

They run on real files in a temporary directory. The docker command that
validates the generated config is replaced by a fake runner, so nothing
touches docker or the network.

The file is ordered constants, classes, functions, then tests.
"""

import subprocess
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest
import yaml
from typer.testing import CliRunner

from crisol import bootstrap
from crisol.entrypoints.cli.main import app
from crisol.infrastructure.exec_result import ExecResult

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


class Docker:
    """
    A fake `docker` runner.

    :ivar str mode: "absent" (no docker), "stopped" (no container),
        "valid" or "invalid".
    :ivar list[str] stdin: The texts sent to `-validate`.
    """

    def __init__(self, mode: str) -> None:
        """
        Create the runner.

        :param str mode: How docker behaves.
        :returns: Nothing.
        :rtype: None
        """
        self.mode = mode
        self.stdin: list[str] = []

    def __call__(self, argv: Sequence[str], stdin: str) -> ExecResult:
        """
        Answer the probe and the validate command.

        :param Sequence[str] argv: The command.
        :param str stdin: The text on standard input.
        :returns: The result.
        :rtype: ExecResult
        :raises FileNotFoundError: In mode "absent".
        """
        if self.mode == "absent":
            raise FileNotFoundError("docker")
        if "-validate" not in argv:
            return ExecResult(0, "" if self.mode == "stopped" else "abc\n")
        self.stdin.append(stdin)
        if self.mode == "invalid":
            return ExecResult(1, "", "bad config line 3")
        return ExecResult(0, "ok\n")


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

    def config_models(self) -> dict[str, dict[str, Any]]:
        """
        Read the `models` of the written config.

        :returns: Runtime id to entry.
        :rtype: dict[str, dict[str, Any]]
        """
        loaded = yaml.safe_load(self.config.read_text())
        assert isinstance(loaded, dict)
        return dict(loaded["models"])


@pytest.fixture
def project(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Project:
    """
    Point the settings at temporary files and stop docker from running.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: An empty directory.
    :returns: The files; docker is "stopped" until a test changes it.
    :rtype: Project
    """
    made = Project(tmp_path)
    monkeypatch.setenv("CRISOL_CONFIG", str(tmp_path / "none.yaml"))
    (tmp_path / "none.yaml").write_text("{}\n")
    monkeypatch.setenv("CRISOL_MODELS_FILE", str(made.models))
    monkeypatch.setenv("CRISOL_LLAMA_SWAP_CONFIG", str(made.config))
    monkeypatch.setattr(bootstrap, "run_captured", Docker("stopped"))
    return made


def use_docker(monkeypatch: pytest.MonkeyPatch, mode: str) -> Docker:
    """
    Replace the docker runner.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param str mode: How docker behaves.
    :returns: The runner, to inspect what it received.
    :rtype: Docker
    """
    docker = Docker(mode)
    monkeypatch.setattr(bootstrap, "run_captured", docker)
    return docker


def test_add_a_base_writes_models_and_the_config(project: Project) -> None:
    """
    A new base is appended to models.yaml and appears in the config.

    :param Project project: The temporary files.
    :returns: None; a pass means exit 0, the comment kept, the entry in
        both files.
    :rtype: None
    """
    result = RUNNER.invoke(app, ADD_BASE)
    assert result.exit_code == 0, result.output
    text = project.models.read_text()
    assert text.startswith("# Keep this comment.\n")
    assert text.startswith(MODELS)
    config = project.config_models()
    assert list(config) == [BASE_ID, "qwen3-14b-q4_k_m"]
    assert "--ctx-size 8192" in config["qwen3-14b-q4_k_m"]["cmd"]
    assert (
        "--model /models/Qwen3-14B-Q4_K_M.gguf"
        in (config["qwen3-14b-q4_k_m"]["cmd"])
    )
    assert "added qwen3-14b-q4_k_m" in result.output


def test_add_without_docker_writes_and_says_not_validated(
    project: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    No docker is not a failure; the output says it was not validated.

    :param Project project: The temporary files.
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None; a pass means exit 0 and the NOT validated line.
    :rtype: None
    """
    use_docker(monkeypatch, "absent")
    result = RUNNER.invoke(app, ADD_BASE)
    assert result.exit_code == 0, result.output
    assert "NOT validated" in result.output
    assert "qwen3-14b-q4_k_m" in project.config_models()


def test_a_running_container_validates_the_candidate(
    project: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    The candidate config goes to `llama-swap -validate` on stdin.

    :param Project project: The temporary files.
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None; a pass means it was validated and reported as such.
    :rtype: None
    """
    docker = use_docker(monkeypatch, "valid")
    result = RUNNER.invoke(app, ADD_BASE)
    assert result.exit_code == 0, result.output
    assert docker.stdin == [project.config.read_text()]
    assert "(validated with llama-swap)" in result.output
    assert "NOT" not in result.output


def test_a_config_llama_swap_rejects_changes_nothing(
    project: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    When validation fails, both files stay as they were and exit is 1.

    :param Project project: The temporary files.
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None; a pass means exit 1, the message and unchanged files.
    :rtype: None
    """
    use_docker(monkeypatch, "invalid")
    before = project.snapshot()
    result = RUNNER.invoke(app, ADD_BASE)
    assert result.exit_code == 1
    assert "bad config line 3" in result.output
    assert project.snapshot() == before


def test_add_a_preset_changes_the_entry_and_the_config(
    project: Project,
) -> None:
    """
    A preset is added to its base and served as `<base>:<name>`.

    :param Project project: The temporary files.
    :returns: None; a pass means the preset is in both files with its ctx.
    :rtype: None
    """
    args = ["model", "add", f"{BASE_ID}:long", "--ctx-size", "32768"]
    args += ["--flag", "--no-mmap", "--ttl", "300"]
    result = RUNNER.invoke(app, args)
    assert result.exit_code == 0, result.output
    config = project.config_models()
    entry = config[f"{BASE_ID}:long"]
    assert "--ctx-size 32768" in entry["cmd"]
    assert "--no-mmap" in entry["cmd"]
    assert entry["ttl"] == 300
    assert "long:" in project.models.read_text()


def test_flags_are_repeatable_and_keep_their_spaces(project: Project) -> None:
    """
    Several `--flag` values each become one line of the command.

    :param Project project: The temporary files.
    :returns: None; a pass means both flags are lines in `cmd`.
    :rtype: None
    """
    args = [*ADD_BASE, "--flag", "--n-cpu-moe 28", "--flag=--no-mmap"]
    result = RUNNER.invoke(app, args)
    assert result.exit_code == 0, result.output
    cmd = project.config_models()["qwen3-14b-q4_k_m"]["cmd"]
    assert "\n--n-cpu-moe 28\n--no-mmap\n" in cmd


def test_set_changes_a_base_and_regenerates(project: Project) -> None:
    """
    `set` rewrites the entry and the config reflects it.

    :param Project project: The temporary files.
    :returns: None; a pass means ctx changed in both files.
    :rtype: None
    """
    result = RUNNER.invoke(
        app, ["model", "set", BASE_ID, "--ctx-size", "4096", "--ttl", "60"]
    )
    assert result.exit_code == 0, result.output
    assert "updated qwen3-8b-q4_k_m" in result.output
    entry = project.config_models()[BASE_ID]
    assert "--ctx-size 4096" in entry["cmd"]
    assert entry["ttl"] == 60
    assert "context_length: 4096" in project.models.read_text()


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


def test_a_models_file_without_a_launch_macro_cannot_generate(
    project: Project,
) -> None:
    """
    No `shared.base` means no config; nothing is written and exit is 1.

    :param Project project: The temporary files.
    :returns: None; a pass means the message names `shared.base`.
    :rtype: None
    """
    project.models.write_text(
        MODELS.replace(
            "shared:\n  base: llama-server --port ${PORT}\n", ""
        ).replace("  ttl: 900\n", "")
    )
    before = project.snapshot()
    result = RUNNER.invoke(app, ADD_BASE)
    assert result.exit_code == 1
    assert "shared.base" in result.output
    assert project.snapshot() == before


def test_a_failed_docker_timeout_is_not_a_pass(
    project: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    A validate command that hangs is a failure, not "validated".

    :param Project project: The temporary files.
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None; a pass means exit 1 and unchanged files.
    :rtype: None
    """

    def hang(argv: Sequence[str], stdin: str) -> ExecResult:
        del stdin
        if "-validate" in argv:
            raise subprocess.TimeoutExpired(list(argv), 1)
        return ExecResult(0, "abc\n")

    monkeypatch.setattr(bootstrap, "run_captured", hang)
    before = project.snapshot()
    result = RUNNER.invoke(app, ADD_BASE)
    assert result.exit_code == 1
    assert "timed out" in result.output
    assert project.snapshot() == before
