"""System adapters for `crisol perf`: child processes, git, cpu, files.

Everything here touches the machine, so the application layer receives
these as plain functions and a small class from `bootstrap.py`.

The file is ordered constants, classes, then functions.
"""

import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

DEFAULT_TIMEOUT_S = 900.0
TIMEOUT_CODE = 124
NOT_FOUND_CODE = 127
GIT_TIMEOUT_S = 10.0
CPUINFO = Path("/proc/cpuinfo")
CPU_KEY = "model name"
PEAK_HELPER = (
    "import resource, subprocess, sys\n"
    "subprocess.run(sys.argv[1:], stdout=subprocess.DEVNULL,"
    " stderr=subprocess.DEVNULL)\n"
    "print(resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss)\n"
)


class FileStateGuard:
    """
    Keeps the bytes of some files and puts them back.

    A file that did not exist when `save` ran is removed by `restore`.
    """

    def __init__(self, paths: Sequence[Path]) -> None:
        """
        Build the guard.

        :param Sequence[Path] paths: The files to keep.
        :returns: Nothing.
        :rtype: None
        """
        self._paths = tuple(paths)
        self._saved: dict[Path, bytes | None] = {}

    def save(self) -> None:
        """
        Keep a copy of the files.

        :returns: Nothing.
        :rtype: None
        :raises OSError: If a file exists and cannot be read.
        """
        self._saved = {path: read_or_none(path) for path in self._paths}

    def restore(self) -> None:
        """
        Put the saved files back; do nothing before `save`.

        A file whose bytes did not change is not written, so a program
        that watches it (the llama-swap config reload) sees nothing.

        :returns: Nothing.
        :rtype: None
        :raises OSError: If a file cannot be written or removed.
        """
        for path, data in self._saved.items():
            if data is None:
                path.unlink(missing_ok=True)
            elif read_or_none(path) != data:
                replace_bytes(path, data)


def read_or_none(path: Path) -> bytes | None:
    """
    Read a file, or None when it does not exist.

    :param Path path: The file.
    :returns: Its bytes, or None.
    :rtype: bytes | None
    :raises OSError: If it exists and cannot be read.
    """
    if not path.exists():
        return None
    return path.read_bytes()


def replace_bytes(path: Path, data: bytes) -> None:
    """
    Replace a file atomically, through a sibling temporary file.

    :param Path path: The file.
    :param bytes data: The new content.
    :returns: Nothing.
    :rtype: None
    :raises OSError: If the write or the replace fails.
    """
    temporary = path.with_name(f".{path.name}.perf-restore")
    temporary.write_bytes(data)
    temporary.replace(path)


def run_exec(
    args: Sequence[str], timeout_s: float = DEFAULT_TIMEOUT_S
) -> tuple[int, str, str]:
    """
    Run a program to its end and capture its output.

    :param Sequence[str] args: The program and its arguments.
    :param float timeout_s: The longest it may run, in seconds.
    :returns: The exit code, standard output and standard error. A program
        that is not installed gives code 127, and one that runs over the
        limit is killed and gives code 124, each with a message.
    :rtype: tuple[int, str, str]
    """
    try:
        done = subprocess.run(
            list(args),
            capture_output=True,
            text=True,
            check=False,
            timeout=timeout_s,
        )
    except FileNotFoundError:
        return (NOT_FOUND_CODE, "", f"{args[0]}: command not found")
    except subprocess.TimeoutExpired:
        return (
            TIMEOUT_CODE,
            "",
            f"{args[0]}: timed out after {timeout_s:g} s",
        )
    return (done.returncode, done.stdout, done.stderr)


def run_peak_kb(args: Sequence[str]) -> int:
    """
    Run a command in a fresh helper process and read its peak memory.

    The kernel keeps one peak for all waited children of a process, so a
    helper that runs only this command makes the figure belong to it.

    :param Sequence[str] args: The command and its arguments.
    :returns: The peak resident memory in KiB, 0 when it could not be read.
    :rtype: int
    """
    helper = (sys.executable, "-c", PEAK_HELPER, *args)
    code, output, _ = run_exec(helper)
    digits = output.strip()
    if code != 0 or not digits.isdigit():
        return 0
    return int(digits)


def read_git_sha(folder: Path) -> str:
    """
    Read the commit the folder's repository is on.

    :param Path folder: A folder of the repository.
    :returns: The full sha, or an empty text when git is missing or the
        folder is not a repository.
    :rtype: str
    """
    command = ("git", "-C", str(folder), "rev-parse", "HEAD")
    code, output, _ = run_exec(command, GIT_TIMEOUT_S)
    return output.strip() if code == 0 else ""


def read_git_dirty(folder: Path) -> bool:
    """
    Say whether the folder's repository has uncommitted changes.

    :param Path folder: A folder of the repository.
    :returns: True when `git status` lists a change or an untracked file;
        False for a clean tree, a missing git or a folder that is not a
        repository.
    :rtype: bool
    """
    command = ("git", "-C", str(folder), "status", "--porcelain")
    code, output, _ = run_exec(command, GIT_TIMEOUT_S)
    return code == 0 and bool(output.strip())


def read_cpu_name() -> str:
    """
    Read the processor name of this machine.

    :returns: The name, or an empty text when it cannot be read.
    :rtype: str
    """
    try:
        return parse_cpu_name(CPUINFO.read_text(encoding="utf-8"))
    except OSError:
        return ""


def parse_cpu_name(text: str) -> str:
    """
    Find the first `model name` line of a `/proc/cpuinfo` text.

    :param str text: The text.
    :returns: The name, or an empty text when there is none.
    :rtype: str
    """
    for line in text.splitlines():
        key, _, value = line.partition(":")
        if key.strip() == CPU_KEY:
            return value.strip()
    return ""
