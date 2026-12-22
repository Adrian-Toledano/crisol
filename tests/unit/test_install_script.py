"""Tests for install.sh, run in a sandbox (no real HOME, GPU or Docker).

The file is ordered constants, tests.
"""

from pathlib import Path

from tests.unit.script_support import (
    PULL_ERROR,
    make_sandbox,
    run_script,
)

REAL_SETTINGS = (
    "provider: openai_compat",
    "runtime: llamaswap",
    "hardware: nvidia-smi",
    "registry: yaml",
)


def test_install_writes_real_server_config_with_gpu_and_docker(
    tmp_path: Path,
) -> None:
    """
    Check the real server settings are written when GPU and Docker work.

    :param Path tmp_path: the pytest temporary folder.
    :returns: None; a pass means all four settings are in the new file.
    :rtype: None
    """
    box = make_sandbox(tmp_path, gpu=True, docker=True)
    done = run_script(box, "install.sh")
    config = (box.home / ".config/crisol/config.yaml").read_text()
    lines = config.splitlines()
    assert done.returncode == 0, done.stderr
    assert all(setting in lines for setting in REAL_SETTINGS)


def test_install_keeps_fake_provider_without_gpu(tmp_path: Path) -> None:
    """
    Check the fake provider stays when no GPU is found, and it says so.

    :param Path tmp_path: the pytest temporary folder.
    :returns: None; a pass means fake settings and the docker-setup hint.
    :rtype: None
    """
    box = make_sandbox(tmp_path, gpu=False, docker=True)
    done = run_script(box, "install.sh")
    config = (box.home / ".config/crisol/config.yaml").read_text()
    assert "provider: fake" in config.splitlines()
    assert "make docker-setup ARGS=--yes" in done.stdout


def test_install_never_overwrites_existing_files(tmp_path: Path) -> None:
    """
    Check an existing config and .env are left exactly as they are.

    :param Path tmp_path: the pytest temporary folder.
    :returns: None; a pass means both files keep their content.
    :rtype: None
    """
    box = make_sandbox(tmp_path, gpu=True, docker=True)
    config = box.home / ".config/crisol/config.yaml"
    config.parent.mkdir(parents=True)
    config.write_text("mine: 1\n")
    env_file = box.root / "deploy/runtime/.env"
    env_file.write_text("MODELS_DIR=/mine\n")
    run_script(box, "install.sh")
    assert config.read_text() == "mine: 1\n"
    assert env_file.read_text() == "MODELS_DIR=/mine\n"


def test_install_creates_models_dir_and_env(tmp_path: Path) -> None:
    """
    Check ~/models and the .env with MODELS_DIR are created.

    :param Path tmp_path: the pytest temporary folder.
    :returns: None; a pass means the folder exists and .env points to it.
    :rtype: None
    """
    box = make_sandbox(tmp_path, gpu=True, docker=True)
    run_script(box, "install.sh")
    env_text = (box.root / "deploy/runtime/.env").read_text()
    assert (box.home / "models").is_dir()
    assert f"MODELS_DIR={box.home / 'models'}" in env_text.splitlines()


def test_install_env_line_survives_special_characters_in_home(
    tmp_path: Path,
) -> None:
    """
    Check a HOME with sed-special characters is written to .env as is.

    :param Path tmp_path: the pytest temporary folder.
    :returns: None; a pass means the MODELS_DIR line holds the exact path.
    :rtype: None
    """
    box = make_sandbox(tmp_path, gpu=True, docker=True, home_name="a|b&c\\d e")
    done = run_script(box, "install.sh")
    env_text = (box.root / "deploy/runtime/.env").read_text()
    assert done.returncode == 0, done.stderr
    assert f"MODELS_DIR={box.home}/models" in env_text.splitlines()


def test_install_pulls_and_syncs_in_a_clean_checkout(tmp_path: Path) -> None:
    """
    Check a clean checkout with a remote runs the pull and the locked sync.

    :param Path tmp_path: the pytest temporary folder.
    :returns: None; a pass means both commands were called.
    :rtype: None
    """
    box = make_sandbox(tmp_path, gpu=True, docker=True)
    run_script(box, "install.sh")
    calls = box.calls()
    assert any(call.endswith("pull --ff-only") for call in calls)
    assert "uv sync --locked" in calls


def test_install_lists_the_sync_as_done_when_out_of_date(
    tmp_path: Path,
) -> None:
    """
    Check an environment that is not in sync is synced and listed as done.

    :param Path tmp_path: the pytest temporary folder.
    :returns: None; a pass means the sync ran and is under "Done".
    :rtype: None
    """
    box = make_sandbox(tmp_path, gpu=True, docker=True, uv_in_sync=False)
    done = run_script(box, "install.sh")
    done_part = done.stdout.split("Skipped:")[0]
    assert "uv sync --locked" in box.calls()
    assert "  - uv sync --locked" in done_part


def test_install_skips_the_sync_when_already_in_sync(
    tmp_path: Path,
) -> None:
    """
    Check an environment already in sync is not synced and is listed as
    skipped, not as done.

    :param Path tmp_path: the pytest temporary folder.
    :returns: None; a pass means no sync call and the line is under
        "Skipped".
    :rtype: None
    """
    box = make_sandbox(tmp_path, gpu=True, docker=True, uv_in_sync=True)
    done = run_script(box, "install.sh")
    done_part, skipped_part = done.stdout.split("Skipped:")
    assert "uv sync --locked" not in box.calls()
    assert "uv sync --locked (already in sync)" in skipped_part
    assert "uv sync --locked" not in done_part


def test_install_continues_when_the_pull_fails(tmp_path: Path) -> None:
    """
    Check a failed git pull warns and the sync and settings still run.

    :param Path tmp_path: the pytest temporary folder.
    :returns: None; a pass means exit 0, a warning, the sync and the config.
    :rtype: None
    """
    box = make_sandbox(tmp_path, gpu=True, docker=True, pull_ok=False)
    done = run_script(box, "install.sh")
    assert done.returncode == 0, done.stderr
    assert "git pull failed" in done.stderr
    assert "uv sync --locked" in box.calls()
    assert (box.home / ".config/crisol/config.yaml").exists()


def test_install_says_why_the_pull_failed(tmp_path: Path) -> None:
    """
    Check the skipped line carries the first line of git's error.

    :param Path tmp_path: the pytest temporary folder.
    :returns: None; a pass means the reason is shown, one line only.
    :rtype: None
    """
    box = make_sandbox(tmp_path, gpu=True, docker=True, pull_ok=False)
    done = run_script(box, "install.sh")
    skipped_part = done.stdout.split("Skipped:")[1]
    assert PULL_ERROR in skipped_part
    assert "second line" not in skipped_part


def test_install_skips_git_from_line_to_show_the_error(
    tmp_path: Path,
) -> None:
    """
    Check a ``From <url>`` line before the error is not the reason shown.

    :param Path tmp_path: the pytest temporary folder.
    :returns: None; a pass means the error line is shown, not the From line.
    :rtype: None
    """
    box = make_sandbox(tmp_path, gpu=True, docker=True, pull_ok=False)
    output = f"From https://example.test/crisol.git\n{PULL_ERROR}\n"
    done = run_script(box, "install.sh", extra_env={"STUB_PULL_OUT": output})
    skipped_part = done.stdout.split("Skipped:")[1]
    assert PULL_ERROR in skipped_part
    assert "From https" not in skipped_part


def test_install_says_no_message_when_the_pull_is_silent(
    tmp_path: Path,
) -> None:
    """
    Check a failed pull with no output shows the text ``no message``.

    :param Path tmp_path: the pytest temporary folder.
    :returns: None; a pass means the Skipped line says ``no message``.
    :rtype: None
    """
    box = make_sandbox(tmp_path, gpu=True, docker=True, pull_ok=False)
    done = run_script(box, "install.sh", extra_env={"STUB_PULL_OUT": ""})
    skipped_part = done.stdout.split("Skipped:")[1]
    assert "failed: no message" in skipped_part


def test_install_leaves_only_the_config_file(tmp_path: Path) -> None:
    """
    Check the config is moved into place and no temp file stays behind.

    :param Path tmp_path: the pytest temporary folder.
    :returns: None; a pass means the config folder holds one file.
    :rtype: None
    """
    box = make_sandbox(tmp_path, gpu=True, docker=True)
    run_script(box, "install.sh")
    names = [p.name for p in (box.home / ".config/crisol").iterdir()]
    assert names == ["config.yaml"]


def test_install_skips_pull_when_tree_is_dirty(tmp_path: Path) -> None:
    """
    Check a dirty tree is not pulled and the skip is reported.

    :param Path tmp_path: the pytest temporary folder.
    :returns: None; a pass means no pull call and a message.
    :rtype: None
    """
    box = make_sandbox(tmp_path, gpu=True, docker=True, git_clean=False)
    done = run_script(box, "install.sh")
    assert not any(call.endswith("--ff-only") for call in box.calls())
    assert "the working tree has changes" in done.stdout


def test_install_dry_run_changes_nothing(tmp_path: Path) -> None:
    """
    Check --dry-run prints the actions and creates and runs nothing.

    :param Path tmp_path: the pytest temporary folder.
    :returns: None; a pass means no files, no uv call except the read-only
        ``--check``, and dry-run lines.
    :rtype: None
    """
    box = make_sandbox(tmp_path, gpu=True, docker=True)
    done = run_script(box, "install.sh", "--dry-run")
    assert list(box.home.rglob("*")) == []
    assert not (box.root / "deploy/runtime/.env").exists()
    assert "[dry-run] uv sync --locked" in done.stdout
    assert "Would do" in done.stdout
    assert "Done:" not in done.stdout
    uv_calls = [call for call in box.calls() if call.startswith("uv ")]
    assert uv_calls == ["uv sync --locked --check"]


def test_install_never_calls_sudo_with_gpu_and_docker(
    tmp_path: Path,
) -> None:
    """
    Check sudo is never invoked when GPU and Docker work.

    :param Path tmp_path: the pytest temporary folder.
    :returns: None; a pass means no sudo line in the stub log.
    :rtype: None
    """
    box = make_sandbox(tmp_path, gpu=True, docker=True)
    run_script(box, "install.sh")
    assert not any(call.startswith("sudo") for call in box.calls())


def test_install_never_calls_sudo_without_gpu_and_docker(
    tmp_path: Path,
) -> None:
    """
    Check sudo is never invoked when GPU and Docker are missing.

    :param Path tmp_path: the pytest temporary folder.
    :returns: None; a pass means no sudo line in the stub log.
    :rtype: None
    """
    box = make_sandbox(tmp_path, gpu=False, docker=False)
    run_script(box, "install.sh")
    assert not any(call.startswith("sudo") for call in box.calls())


def test_install_help_prints_usage_and_runs_nothing(tmp_path: Path) -> None:
    """
    Check --help prints the usage lines and exits 0 without any call.

    :param Path tmp_path: the pytest temporary folder.
    :returns: None; a pass means exit 0, a Usage block, no stub calls.
    :rtype: None
    """
    box = make_sandbox(tmp_path, gpu=True, docker=True)
    done = run_script(box, "install.sh", "--help")
    assert done.returncode == 0
    assert "Usage:" in done.stdout
    assert "--dry-run" in done.stdout
    assert box.calls() == []
