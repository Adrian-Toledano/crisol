"""Test helper: run the install scripts in a sandbox.

The sandbox is a copy of the scripts and their config files in a temporary
folder, a temporary HOME, and a PATH that holds only symlinks to basic tools
and stubs. The stubs append their command line to a log. The real HOME, GPU,
Docker and network are never reached.

The file is ordered constants, classes, functions.
"""

import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

STUB_BYTES = "stub-model-bytes"
REPO_ROOT = Path(__file__).resolve().parents[2]
COPIED_FILES = (
    "install.sh",
    "quickstart.sh",
    "config/crisol.example.yaml",
    "deploy/runtime/.env.example",
    "deploy/runtime/compose.yaml",
)
BASIC_TOOLS = (
    "bash",
    "env",
    "dirname",
    "sed",
    "cp",
    "mkdir",
    "cat",
    "grep",
    "tail",
    "sha256sum",
    "mv",
    "rm",
    "mktemp",
    "printf",
    "sleep",
)
CURL_BODY = (
    'out=""\n'
    'while [ "$#" -gt 0 ]; do\n'
    '  if [ "$1" = "-o" ]; then out="$2"; fi\n'
    "  shift\n"
    "done\n"
    f'[ -n "$out" ] && printf %s "{STUB_BYTES}" > "$out"'
)
PULL_ERROR = "fatal: not possible to fast-forward, aborting."
PULL_ERROR_COMMAND = (
    'if [ -n "${STUB_PULL_OUT+x}" ]; then printf %s "$STUB_PULL_OUT" >&2; '
    f"else echo '{PULL_ERROR}' >&2; echo 'second line' >&2; fi; "
)
STUB_NAMES = ("uv", "git", "nvidia-smi", "docker", "curl", "sudo")


@dataclass(frozen=True, slots=True)
class Sandbox:
    """
    A temporary repository copy, HOME and stub PATH.

    :ivar Path root: the copied repository.
    :ivar Path home: the temporary HOME.
    :ivar Path bin: the stub folder, the only PATH entry.
    :ivar Path log: the file where stubs record their command lines.
    """

    root: Path
    home: Path
    bin: Path
    log: Path

    def calls(self) -> list[str]:
        """
        Read the recorded stub calls.

        :returns: one line per call, ``name args``.
        :rtype: list[str]
        """
        if not self.log.exists():
            return []
        return self.log.read_text().splitlines()


def make_sandbox(
    tmp_path: Path,
    *,
    gpu: bool,
    docker: bool,
    git_clean: bool = True,
    curl_ok: bool = True,
    home_name: str = "home",
    pull_ok: bool = True,
    images_present: bool = True,
    uv_in_sync: bool = False,
) -> Sandbox:
    """
    Build a sandbox.

    :param Path tmp_path: the pytest temporary folder.
    :param bool gpu: whether the nvidia-smi stub works.
    :param bool docker: whether the docker stub works.
    :param bool git_clean: whether the git stub reports a clean tree.
    :param bool curl_ok: whether the curl stub succeeds.
    :param str home_name: the name of the HOME folder.
    :param bool pull_ok: whether ``git pull`` succeeds in the git stub.
    :param bool images_present: whether ``docker image inspect`` succeeds.
    :param bool uv_in_sync: whether ``uv sync --check`` reports in sync.
    :returns: the sandbox.
    :rtype: Sandbox
    """
    root = tmp_path / "repo"
    for name in COPIED_FILES:
        target = root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(REPO_ROOT / name, target)
    home = tmp_path / home_name
    home.mkdir()
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    log = tmp_path / "calls.log"
    link_basic_tools(bin_dir)
    working = {"nvidia-smi": gpu, "docker": docker, "curl": curl_ok}
    for name in STUB_NAMES:
        write_stub(
            bin_dir,
            name,
            working.get(name, True),
            git_clean,
            pull_ok,
            images_present,
            uv_in_sync,
        )
    return Sandbox(root=root, home=home, bin=bin_dir, log=log)


def link_basic_tools(bin_dir: Path) -> None:
    """
    Symlink the basic tools into the stub folder.

    :param Path bin_dir: the stub folder.
    :returns: nothing.
    :rtype: None
    """
    for tool in BASIC_TOOLS:
        found = shutil.which(tool)
        assert found is not None, tool
        (bin_dir / tool).symlink_to(found)


def write_stub(
    bin_dir: Path,
    name: str,
    works: bool,
    git_clean: bool,
    pull_ok: bool = True,
    images_present: bool = True,
    uv_in_sync: bool = False,
) -> None:
    """
    Write one executable stub that logs its call.

    :param Path bin_dir: the stub folder.
    :param str name: the command name.
    :param bool works: whether the stub exits 0.
    :param bool git_clean: whether a ``git status --porcelain`` is empty.
    :param bool pull_ok: whether ``git pull`` succeeds.
    :param bool images_present: whether ``docker image inspect`` succeeds.
    :param bool uv_in_sync: whether ``uv sync --check`` exits 0.
    :returns: nothing.
    :rtype: None
    """
    status = 0 if works else 1
    lines = ["#!/bin/sh", f'echo "{name} $*" >> "$STUB_LOG"']
    if name == "git":
        lines.append(git_body(git_clean, pull_ok))
    if name == "uv":
        lines.append(uv_body(uv_in_sync))
    if name == "curl":
        lines.append(CURL_BODY)
    if name == "docker" and works:
        lines.append(docker_body(images_present))
    lines.append(f"exit {status}")
    path = bin_dir / name
    path.write_text("\n".join(lines) + "\n")
    path.chmod(0o755)


def uv_body(in_sync: bool) -> str:
    """
    Shell lines that make the uv stub answer ``sync --check``.

    :param bool in_sync: whether the environment counts as in sync.
    :returns: the shell text.
    :rtype: str
    """
    status = 0 if in_sync else 1
    return f'case "$*" in\n  *"--check"*) exit {status} ;;\nesac'


def docker_body(images_present: bool) -> str:
    """
    Shell lines that make the docker stub answer ``image inspect``.

    :param bool images_present: whether the images exist locally.
    :returns: the shell text.
    :rtype: str
    """
    status = 0 if images_present else 1
    return f'case "$*" in\n  *"image inspect"*) exit {status} ;;\nesac'


def git_body(git_clean: bool, pull_ok: bool) -> str:
    """
    Shell lines that make the git stub answer the script's queries.

    :param bool git_clean: whether the tree has no changes.
    :param bool pull_ok: whether ``git pull`` succeeds.
    :returns: the shell text.
    :rtype: str
    """
    changes = "" if git_clean else "M file"
    pull_status = 0 if pull_ok else 1
    pull_message = "" if pull_ok else PULL_ERROR_COMMAND
    return (
        'case "$*" in\n'
        f'  *" pull "*) {pull_message}exit {pull_status} ;;\n'
        "  *rev-parse*) exit 0 ;;\n"
        "  *remote*) echo origin; exit 0 ;;\n"
        f"  *status*) echo '{changes}'; exit 0 ;;\n"
        "esac"
    )


def run_script(
    box: Sandbox,
    script: str,
    *args: str,
    stdin: int | None = subprocess.DEVNULL,
    extra_env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    """
    Run a script of the sandbox with the stub PATH.

    :param Sandbox box: the sandbox.
    :param str script: ``install.sh`` or ``quickstart.sh``.
    :param str args: the script arguments.
    :param int | None stdin: the stdin of the process (never a tty).
    :param dict[str, str] | None extra_env: more environment variables.
    :returns: the finished process, text mode.
    :rtype: subprocess.CompletedProcess[str]
    """
    env = {
        "PATH": str(box.bin),
        "HOME": str(box.home),
        "STUB_LOG": str(box.log),
        **(extra_env or {}),
    }
    return subprocess.run(
        [str(box.root / script), *args],
        env=env,
        stdin=stdin,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
