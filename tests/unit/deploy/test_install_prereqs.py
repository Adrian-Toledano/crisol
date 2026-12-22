"""Tests for `deploy/runtime/install-prereqs.sh`.

The script installs Docker and the NVIDIA container toolkit with sudo. These
tests never run an install: they only check the syntax, `--help`, and
`--dry-run`, which changes nothing. A stub `nvidia-smi` and a fake
`os-release` file stand in for the machine, so no GPU, Docker or sudo
password is needed.

The file is ordered constants, functions, then tests.
"""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = (
    Path(__file__).resolve().parents[3]
    / "deploy"
    / "runtime"
    / "install-prereqs.sh"
)
MINT_OS_RELEASE = (
    'NAME="Linux Mint"\n'
    "ID=linuxmint\n"
    'ID_LIKE="ubuntu debian"\n'
    "VERSION_CODENAME=wilma\n"
    "UBUNTU_CODENAME=noble\n"
)
DEBIAN_OS_RELEASE = "ID=debian\nVERSION_CODENAME=bookworm\n"
NEEDED_TOOLS = ("apt-get", "dpkg-query", "sudo")

needs_normal_apt_user = pytest.mark.skipif(
    os.geteuid() == 0 or not all(shutil.which(t) for t in NEEDED_TOOLS),
    reason="needs a non-root user on an apt system with sudo installed",
)


def run_script(
    tmp_path: Path, os_release: str, *args: str
) -> subprocess.CompletedProcess[str]:
    """
    Run the script with a stub `nvidia-smi` and a fake `os-release`.

    :param Path tmp_path: A scratch directory for the stub and the file.
    :param str os_release: The content of the fake `os-release`.
    :param str args: Arguments for the script.
    :returns: The finished process, with text output.
    :rtype: subprocess.CompletedProcess[str]
    """
    stub_dir = tmp_path / "bin"
    stub_dir.mkdir()
    stub = stub_dir / "nvidia-smi"
    stub.write_text("#!/bin/sh\nexit 0\n")
    stub.chmod(0o755)
    release = tmp_path / "os-release"
    release.write_text(os_release)
    env = {
        **os.environ,
        "PATH": f"{stub_dir}{os.pathsep}{os.environ['PATH']}",
        "OS_RELEASE_FILE": str(release),
    }
    return subprocess.run(
        [str(SCRIPT), *args],
        capture_output=True,
        text=True,
        env=env,
        check=False,
        timeout=60,
    )


def test_script_is_executable() -> None:
    """
    Check that the script exists and has the executable bit.

    :returns: None. A pass means the file can be started directly.
    :rtype: None
    """
    assert SCRIPT.is_file()
    assert os.access(SCRIPT, os.X_OK)


def test_script_syntax_is_valid() -> None:
    """
    Check that bash accepts the script without running it.

    :returns: None. A pass means `bash -n` exits with 0.
    :rtype: None
    """
    result = subprocess.run(
        ["bash", "-n", str(SCRIPT)],
        capture_output=True,
        check=False,
        timeout=60,
    )
    assert result.returncode == 0


def test_help_exits_zero_and_lists_the_flags() -> None:
    """
    Check that `--help` documents every flag and exits with 0.

    :returns: None. A pass means each flag appears in the help text.
    :rtype: None
    """
    result = subprocess.run(
        [str(SCRIPT), "--help"],
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    assert result.returncode == 0
    for flag in ("--dry-run", "--yes", "--verify", "--help"):
        assert flag in result.stdout


def test_unknown_option_is_refused() -> None:
    """
    Check that an unknown option stops the script with an error.

    :returns: None. A pass means exit code 1 and the option in the message.
    :rtype: None
    """
    result = subprocess.run(
        [str(SCRIPT), "--nope"],
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    assert result.returncode == 1
    assert "--nope" in result.stderr


@needs_normal_apt_user
def test_dry_run_uses_the_ubuntu_codename(tmp_path: Path) -> None:
    """
    Check that a Mint-like system gets Ubuntu's codename in the repository.

    :param Path tmp_path: A scratch directory.
    :returns: None. A pass means the Docker repository line uses "noble",
        never "wilma", and the run says it changed nothing.
    :rtype: None
    """
    result = run_script(tmp_path, MINT_OS_RELEASE, "--dry-run")
    assert result.returncode == 0, result.stderr
    assert "noble" in result.stdout
    assert "wilma" not in result.stdout
    assert "Dry run: nothing was changed." in result.stdout


@needs_normal_apt_user
def test_non_ubuntu_system_is_refused(tmp_path: Path) -> None:
    """
    Check that a plain Debian system stops the script.

    :param Path tmp_path: A scratch directory.
    :returns: None. A pass means exit code 1 and a message about Ubuntu.
    :rtype: None
    """
    result = run_script(tmp_path, DEBIAN_OS_RELEASE, "--dry-run")
    assert result.returncode == 1
    assert "Ubuntu" in result.stderr


def test_help_mentions_upgrade() -> None:
    """
    Check that `--help` documents the `--upgrade` flag.

    :returns: None. A pass means the flag appears in the help text.
    :rtype: None
    """
    result = subprocess.run(
        [str(SCRIPT), "--help"],
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    assert result.returncode == 0
    assert "--upgrade" in result.stdout


@needs_normal_apt_user
def test_dry_run_upgrade_prints_only_the_upgrade_plan(
    tmp_path: Path,
) -> None:
    """
    Check that `--dry-run --upgrade` plans an update and nothing else.

    :param Path tmp_path: A scratch directory.
    :returns: None. A pass means the plan runs `apt-get update`, has no
        repository-adding or `apt-get remove` step, and says nothing was
        changed.
    :rtype: None
    """
    result = run_script(tmp_path, MINT_OS_RELEASE, "--dry-run", "--upgrade")
    assert result.returncode == 0, result.stderr
    assert "==> " in result.stdout
    assert "apt-get update" in result.stdout
    assert "apt-get remove" not in result.stdout
    assert "download.docker.com" not in result.stdout
    assert "tee" not in result.stdout
    assert "usermod" not in result.stdout
    assert "Dry run: nothing was changed." in result.stdout
