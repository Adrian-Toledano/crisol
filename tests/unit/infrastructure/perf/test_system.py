"""Tests for the perf system adapters.

They start only tiny Python child processes and use `tmp_path`; nothing of
the user's is read or written. The file is ordered constants, functions,
then tests.
"""

import re
import subprocess
import sys
from pathlib import Path

import pytest

from crisol.infrastructure.perf import system
from crisol.infrastructure.perf.system import (
    DEFAULT_TIMEOUT_S,
    GIT_TIMEOUT_S,
    TIMEOUT_CODE,
    FileStateGuard,
    parse_cpu_name,
    read_cpu_name,
    read_git_dirty,
    read_git_sha,
    run_exec,
    run_peak_kb,
)

REPO = Path(__file__).parents[4]
CPUINFO = """\
processor\t: 0
vendor_id\t: GenuineIntel
model name\t: Test CPU @ 3.20GHz
cpu MHz\t\t: 800.0

processor\t: 1
model name\t: Test CPU @ 3.20GHz
"""


def test_run_exec_returns_the_code_and_both_streams() -> None:
    """
    :returns: None. A pass means exit code, standard output and standard
        error come back apart.
    :rtype: None
    """
    code = (
        "import sys; print('out'); print('err', file=sys.stderr); sys.exit(3)"
    )
    result = run_exec([sys.executable, "-c", code])
    assert result == (3, "out\n", "err\n")


def test_run_exec_turns_a_missing_program_into_a_failure() -> None:
    """
    :returns: None. A pass means a program that is not installed gives
        code 127 and a message, not an exception.
    :rtype: None
    """
    code, _, error = run_exec(["no-such-program-crisol"])
    assert code == 127
    assert "no-such-program-crisol" in error


def test_run_exec_stops_a_child_that_runs_too_long() -> None:
    """
    :returns: None. A pass means a child over the limit is killed and
        reported with the timeout code.
    :rtype: None
    """
    sleeper = ["sleep", "30"]
    code, _, error = run_exec(sleeper, timeout_s=0.05)
    assert code == TIMEOUT_CODE
    assert "timed out" in error


def test_run_peak_kb_reads_the_peak_memory_of_the_child_alone() -> None:
    """
    :returns: None. A pass means a child that holds about 50 MiB reports
        a peak above 50 MiB, and a trivial child a smaller one.
    :rtype: None
    """
    big = [sys.executable, "-c", "x = bytearray(50 * 1024 * 1024); x[::4096]"]
    small = [sys.executable, "-c", "pass"]
    assert run_peak_kb(big) > 50 * 1024
    assert run_peak_kb(small) < run_peak_kb(big)


def test_run_peak_kb_is_zero_when_the_helper_fails() -> None:
    """
    :returns: None. A pass means a program that cannot start gives 0.
    :rtype: None
    """
    assert run_peak_kb(["no-such-program-crisol"]) == 0


def test_read_git_sha_is_a_full_hash_in_a_repository() -> None:
    """
    :returns: None. A pass means the repository gives 40 hex digits.
    :rtype: None
    """
    assert re.fullmatch(r"[0-9a-f]{40}", read_git_sha(REPO))


def test_read_git_sha_is_empty_outside_a_repository(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A folder that is not a repository.
    :returns: None. A pass means no repository gives an empty text.
    :rtype: None
    """
    assert read_git_sha(tmp_path) == ""


def test_the_default_timeout_is_the_ten_minute_cap() -> None:
    """
    :returns: None. A pass means a program may run for 600 s at most, the
        cap of a perf run, not 900 s.
    :rtype: None
    """
    assert DEFAULT_TIMEOUT_S == 600.0


def test_read_git_dirty_is_false_outside_a_repository(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A folder that is not a repository.
    :returns: None. A pass means no repository is not a dirty tree.
    :rtype: None
    """
    assert read_git_dirty(tmp_path) is False


def test_read_git_dirty_sees_uncommitted_changes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    :param Path tmp_path: A scratch folder made a repository here.
    :param pytest.MonkeyPatch monkeypatch: Hides the system git config.
    :returns: None. A pass means a new file makes the tree dirty and a
        commit makes it clean again.
    :rtype: None
    """
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    identity = (
        "-c",
        "user.name=t",
        "-c",
        "user.email=t@example.invalid",
        "-c",
        "commit.gpgsign=false",
    )
    subprocess.run(
        ["git", "-C", str(tmp_path), "init", "-q"], check=True, timeout=60
    )
    (tmp_path / "file.txt").write_text("one")
    assert read_git_dirty(tmp_path) is True
    subprocess.run(
        ["git", "-C", str(tmp_path), "add", "."], check=True, timeout=60
    )
    commit = ["git", "-C", str(tmp_path), *identity, "commit", "-qm", "x"]
    subprocess.run(commit, check=True, timeout=60)
    assert read_git_dirty(tmp_path) is False


def test_parse_cpu_name_takes_the_first_model_name() -> None:
    """
    :returns: None. A pass means the first `model name` line is used and
        text without one gives an empty name.
    :rtype: None
    """
    assert parse_cpu_name(CPUINFO) == "Test CPU @ 3.20GHz"
    assert parse_cpu_name("processor : 0\n") == ""


def test_state_guard_puts_changed_files_back(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A scratch folder.
    :returns: None. A pass means a file changed after `save` has its old
        bytes again after `restore`.
    :rtype: None
    """
    target = tmp_path / "models.yaml"
    target.write_bytes(b"one\n")
    guard = FileStateGuard((target,))
    guard.save()
    target.write_bytes(b"two\n")
    guard.restore()
    assert target.read_bytes() == b"one\n"


def test_state_guard_does_not_write_a_file_that_did_not_change(
    tmp_path: Path,
) -> None:
    """
    :param Path tmp_path: A scratch folder.
    :returns: None. A pass means an unchanged file keeps its inode and
        its modification time, so a program watching the file (the
        llama-swap config reload) sees nothing.
    :rtype: None
    """
    target = tmp_path / "config.yaml"
    target.write_bytes(b"same\n")
    before = target.stat()
    guard = FileStateGuard((target,))
    guard.save()
    guard.restore()
    after = target.stat()
    assert (after.st_ino, after.st_mtime_ns) == (
        before.st_ino,
        before.st_mtime_ns,
    )


def test_state_guard_removes_a_file_that_did_not_exist(
    tmp_path: Path,
) -> None:
    """
    :param Path tmp_path: A scratch folder.
    :returns: None. A pass means a file created after `save` is removed.
    :rtype: None
    """
    target = tmp_path / "generated.yaml"
    guard = FileStateGuard((target,))
    guard.save()
    target.write_text("new")
    guard.restore()
    assert not target.exists()


def test_state_guard_restore_without_save_changes_nothing(
    tmp_path: Path,
) -> None:
    """
    :param Path tmp_path: A scratch folder.
    :returns: None. A pass means `restore` before `save` leaves files be.
    :rtype: None
    """
    target = tmp_path / "keep.yaml"
    target.write_text("keep")
    FileStateGuard((target,)).restore()
    assert target.read_text() == "keep"


def test_run_exec_failures_have_empty_output_and_name_the_program() -> None:
    """
    :returns: None. A pass means a missing program and a timeout both give
        empty standard output and a message that starts with the program,
        not with its first argument.
    :rtype: None
    """
    _, out, err = run_exec(["no-such-program-crisol", "arg"])
    assert (out, err) == ("", "no-such-program-crisol: command not found")
    sleeper = ["sleep", "30"]
    _, out, err = run_exec(sleeper, timeout_s=0.05)
    assert out == ""
    assert err.startswith("sleep: timed out after 0.05 s")


def test_run_peak_kb_is_zero_unless_the_helper_gives_a_number(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    :param pytest.MonkeyPatch monkeypatch: Replaces the child runner.
    :returns: None. A pass means a clean exit with text that is not a
        number, and a failed exit with a number, each give 0.
    :rtype: None
    """
    monkeypatch.setattr(system, "run_exec", lambda *_: (0, "abc\n", ""))
    assert run_peak_kb(["x"]) == 0
    monkeypatch.setattr(system, "run_exec", lambda *_: (1, "123\n", ""))
    assert run_peak_kb(["x"]) == 0


def test_git_readers_use_the_git_timeout_and_the_exit_code(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """
    :param pytest.MonkeyPatch monkeypatch: Replaces the child runner.
    :param Path tmp_path: A folder to ask about.
    :returns: None. A pass means both git readers pass the short git
        timeout, and a failed git gives an empty sha and a clean tree.
    :rtype: None
    """
    seen: list[object] = []

    def fake(_args: object, timeout_s: object = None) -> tuple[int, str, str]:
        seen.append(timeout_s)
        return (1, "abc\n", "")

    monkeypatch.setattr(system, "run_exec", fake)
    assert read_git_sha(tmp_path) == ""
    assert read_git_dirty(tmp_path) is False
    assert seen == [GIT_TIMEOUT_S, GIT_TIMEOUT_S]


def test_read_cpu_name_is_empty_when_the_file_is_missing(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """
    :param pytest.MonkeyPatch monkeypatch: Points the reader elsewhere.
    :param Path tmp_path: A folder with no cpuinfo.
    :returns: None. A pass means an unreadable file gives an empty name
        and a readable one gives the parsed name.
    :rtype: None
    """
    monkeypatch.setattr(system, "CPUINFO", tmp_path / "missing")
    assert read_cpu_name() == ""
    present = tmp_path / "cpuinfo"
    present.write_text(CPUINFO, encoding="utf-8")
    monkeypatch.setattr(system, "CPUINFO", present)
    assert read_cpu_name() == "Test CPU @ 3.20GHz"


def test_parse_cpu_name_keeps_colons_inside_the_value() -> None:
    """
    :returns: None. A pass means only the first colon splits the line.
    :rtype: None
    """
    assert parse_cpu_name("model name\t: A: B 3:20\n") == "A: B 3:20"
