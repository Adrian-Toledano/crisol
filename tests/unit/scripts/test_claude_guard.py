"""Tests for the Claude Code safeguards of this repository.

They cover `.claude/settings.json` and `scripts/claude_guard.py`. No test
starts Claude Code. The repositories are temporary and empty (an unborn
branch is enough for the guard), with the user's git configuration switched
off. The script is loaded by path because `scripts/` is not a package.

The file is ordered constants, helpers, then tests.
"""

import importlib.util
import io
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[3]
SETTINGS = ROOT / ".claude" / "settings.json"
SCRIPT = ROOT / "scripts" / "claude_guard.py"
HEREDOC_MESSAGE = (
    "git commit -m \"$(cat <<'EOF'\n"
    'docs: a "quoted" word, don\'t stop\n'
    'EOF\n)"'
)
DENY_RULES = (
    "Bash(git push --force*)",
    "Bash(git push * --force*)",
    "Bash(git push -f)",
    "Bash(git push -f *)",
    "Bash(git push * -f)",
    "Bash(git push * -f *)",
    "Bash(git push * +*)",
    "Bash(git push * main)",
    "Bash(git push * main *)",
    "Bash(git push *:main)",
    "Bash(git push *:main *)",
    "Bash(git push * refs/heads/main)",
    "Bash(git push * refs/heads/main *)",
    "Bash(sudo *)",
    "Read(**/.env*)",
    "Read(!**/.env.example)",
    "Read(**/secrets/**)",
    "Read(**/*.pem)",
    "Read(**/*.key)",
    "Read(**/id_rsa*)",
    "Read(**/id_ed25519*)",
    "Read(~/.ssh/**)",
    "Read(~/.cache/huggingface/token)",
    "Read(~/.cache/huggingface/stored_tokens)",
    "Read(~/.huggingface/token)",
)


def load_script() -> ModuleType:
    """
    Load `scripts/claude_guard.py` as a module.

    :returns: the loaded module.
    :rtype: ModuleType
    """
    spec = importlib.util.spec_from_file_location("claude_guard", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["claude_guard"] = module
    spec.loader.exec_module(module)
    return module


def make_repo(path: Path, branch: str) -> Path:
    """
    Create an empty repository on a branch.

    :param Path path: the folder to create.
    :param str branch: the checked-out branch.
    :returns: the folder.
    :rtype: Path
    """
    subprocess.run(
        ["git", "init", "-q", "-b", branch, str(path)],
        check=True,
        capture_output=True,
    )
    return path


def write_check(repo: Path, recipe: str) -> None:
    """
    Give a repository a Makefile with a ``check`` target.

    :param Path repo: the repository.
    :param str recipe: the one shell line of the target.
    :returns: nothing.
    :rtype: None
    """
    (repo / "Makefile").write_text(f"check:\n\t{recipe}\n")


def settings() -> Any:
    """
    Parse the project settings.

    :returns: the parsed JSON.
    :rtype: Any
    """
    return json.loads(SETTINGS.read_text())


@pytest.mark.parametrize("rule", DENY_RULES)
def test_the_settings_deny_the_dangerous_action(rule: str) -> None:
    """
    Each dangerous action has a deny rule.

    :param str rule: the permission rule.
    :returns: a pass means the rule is in ``permissions.deny``.
    :rtype: None
    """
    assert rule in settings()["permissions"]["deny"]


def test_the_env_example_carve_out_follows_the_env_rule() -> None:
    """
    A ``!`` rule only carves from the rules listed before it.

    :returns: a pass means the tracked ``.env.example`` stays readable.
    :rtype: None
    """
    deny = settings()["permissions"]["deny"]

    assert deny.index("Read(**/.env*)") < deny.index("Read(!**/.env.example)")


def test_the_settings_keep_the_read_only_allow_list() -> None:
    """
    The allow list that was there before stays.

    :returns: a pass means a known allow rule survives.
    :rtype: None
    """
    assert "Bash(git status:*)" in settings()["permissions"]["allow"]


@pytest.fixture(autouse=True)
def no_user_git_config(monkeypatch: pytest.MonkeyPatch) -> None:
    """
    Keep the user's git configuration out of the tests.

    :param pytest.MonkeyPatch monkeypatch: the environment patcher.
    :returns: nothing.
    :rtype: None
    """
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")


@pytest.fixture(autouse=True)
def no_checkout_as_cwd(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    Keep a broken guard from running the real ``make check`` of this project.

    :param Path tmp_path: the pytest temporary folder.
    :param pytest.MonkeyPatch monkeypatch: the directory patcher.
    :returns: nothing.
    :rtype: None
    """
    monkeypatch.chdir(tmp_path)


@pytest.fixture
def repos(tmp_path: Path) -> Path:
    """
    Make a repository on main and one on a work branch, side by side.

    :param Path tmp_path: the pytest temporary folder.
    :returns: the folder that holds ``main`` and ``work``.
    :rtype: Path
    """
    make_repo(tmp_path / "main", "main")
    make_repo(tmp_path / "work", "topic")
    return tmp_path


@pytest.mark.parametrize(
    "command",
    [
        "git commit -m t",
        "git commit --allow-empty -m t",
        "git add -A && git commit -m t",
        "git status; git commit -m t",
        "git status\ngit commit -m t",
        "# don't skip this\ngit commit -m t",
        "git \\\ncommit -m t",
        "true || git commit -m t",
        "echo x | git commit -F -",
        "GIT_AUTHOR_NAME=a git commit -m t",
        "nice -n 19 git commit -m t",
        "timeout 30 git commit -m t",
        "env A=1 git commit -m t",
        "/usr/bin/git commit -m t",
        "git -c user.name=a -c user.email=b commit -m t",
        "if true; then git commit -m t; fi",
        "echo $(git commit -m t)",
        "echo `git commit -m t`",
        "bash -c 'git commit -m t'",
        "(cd ../work) && git commit -m t",
        HEREDOC_MESSAGE,
        "eval 'git commit -m t'",
        "sh -c 'git commit -m t'",
        "zsh -c 'git commit -m t'",
        "bash -lc 'git commit -m t'",
        "command git commit -m t",
        "exec git commit -m t",
        "flock /tmp/lock git commit -m t",
        "ionice git commit -m t",
        "nohup git commit -m t",
        "for i in 1; do git commit -m t; done",
        "! git commit -m t",
        "{ git commit -m t; }",
        "git --work-tree . commit -m t",
        "git --namespace x commit -m t",
    ],
)
def test_a_commit_on_main_is_refused(repos: Path, command: str) -> None:
    """
    Every usual way to write a commit is refused on main.

    :param Path repos: the two repositories.
    :param str command: the shell command.
    :returns: a pass means the refusal names main.
    :rtype: None
    """
    script = load_script()

    reason = script.refusal(command, repos / "main")

    assert reason is not None
    assert "main" in reason


def add_branch(repo: Path, branch: str) -> None:
    """
    Give an empty repository a first commit and one more branch.

    :param Path repo: the repository.
    :param str branch: the branch to create, not checked out.
    :returns: nothing.
    :rtype: None
    """
    identity = ("-c", "user.name=t", "-c", "user.email=t@example.invalid")
    for command in (
        (*identity, "commit", "-q", "--allow-empty", "-m", "first"),
        ("branch", branch),
    ):
        subprocess.run(["git", "-C", str(repo), *command], check=True)


@pytest.mark.parametrize(
    "command",
    [
        "git switch main && git pull && git switch -c z && git commit -m x",
        "git checkout main && git checkout -b z && git commit -m x",
        "git switch main && git switch --create=z && git commit -m x",
        "git switch main; git switch other && git commit -m x",
        "git checkout main && git checkout other && git push",
        "git switch main && git switch -C other && git push origin HEAD",
        "git switch main && git pull && git checkout -qb y"
        " && git push -u origin HEAD",
        "git switch main && git pull && git switch -qc y"
        " && git push -u origin HEAD",
        "git switch main && git pull && git switch -cy"
        " && git push -u origin HEAD",
    ],
)
def test_a_switch_away_from_main_clears_it(repos: Path, command: str) -> None:
    """
    After leaving main the command is judged on the work branch again.

    :param Path repos: the two repositories.
    :param str command: the shell command.
    :returns: a pass means there is no refusal.
    :rtype: None
    """
    script = load_script()
    add_branch(repos / "work", "other")

    assert script.refusal(command, repos / "work") is None


@pytest.mark.parametrize(
    "command",
    [
        "git switch main; git switch -c other; git commit -m x",
        "git switch main; git switch no-such; git commit -m x",
        "git switch main && git checkout other -- f && git commit -m x",
        "git switch main && git checkout notes.txt && git commit -m x",
        "git switch main && git switch - && git commit -m x",
        "git switch main && git switch -c main && git commit -m x",
        "git switch main && git checkout -B main origin/main && git push",
        "git checkout -B main origin/main && git commit -m x",
        "git switch main && git checkout -q README && git commit -m x",
        "git switch main && git checkout -qB main origin/main && git push",
        "git switch main && git switch -Cmain && git commit -m x",
        "git switch main && git checkout -p other && git commit -m x",
        "git switch main && git checkout -qp other && git commit -m x",
        "git switch main && git checkout --patch other && git commit -m x",
    ],
)
def test_a_switch_that_may_stay_on_main_is_refused(
    repos: Path, command: str
) -> None:
    """
    Only a switch that clearly leaves main clears it.

    :param Path repos: the two repositories.
    :param str command: the shell command.
    :returns: a pass means the commit or push is still refused.
    :rtype: None
    """
    script = load_script()
    add_branch(repos / "work", "other")

    reason = script.refusal(command, repos / "work")

    assert reason is not None
    assert "main" in reason


@pytest.mark.parametrize(
    ("folder", "command"),
    [
        ("work", "cd ../main && git commit -m t"),
        ("work", "git -C ../main commit -m t"),
        ("work", "git --git-dir=../main/.git commit -m t"),
        ("work", "git checkout main && git commit -m t"),
        ("work", "git switch main; git commit -m t"),
        ("work", "pushd ../main && git commit -m t"),
        ("work", "GIT_DIR=../main/.git git commit -m t"),
    ],
)
def test_the_repository_and_branch_of_the_commit_are_followed(
    repos: Path, folder: str, command: str
) -> None:
    """
    The commit is judged where it happens, not where the session is.

    :param Path repos: the two repositories.
    :param str folder: the working directory of the command.
    :param str command: the shell command.
    :returns: a pass means the commit on main is refused.
    :rtype: None
    """
    script = load_script()

    assert script.refusal(command, repos / folder) is not None


@pytest.mark.parametrize(
    ("folder", "command"),
    [
        ("work", "git commit -m t"),
        ("main", "cd ../work && git commit -m t"),
        ("main", "git -C ../work commit -m t"),
        ("main", "git status"),
        ("main", "git log --grep 'git commit'"),
        ("main", "echo 'git commit -m t'"),
        ("main", 'echo "please; git commit"'),
        ("main", "echo git commit"),
        ("main", "ls # git commit -m t"),
        ("main", "cat <<'EOF' > f\ngit commit -m t\nEOF\nls"),
        ("main", "cat <<-EOF\n\tgit push -f\n\tEOF"),
        ("main", "ls -la"),
        ("main", "echo 'unbalanced"),
        ("work", HEREDOC_MESSAGE),
        ("work", "git push origin topic"),
        ("work", "git push -u origin topic 2>&1 | tail -3"),
        ("work", "git push"),
        ("main", "git push origin v1.0.0"),
        ("main", "git push --tags"),
        ("work", "git push -o ci.skip origin main-fix"),
        ("work", "git push --push-o ci.skip origin topic"),
        ("work", "git push -uo ci.skip origin topic"),
        ("main", "git push -uofoo origin topic"),
        ("work", "git checkout -b x main && git commit -m t"),
        ("work", "git checkout -- main && git commit -m t"),
    ],
)
def test_harmless_commands_pass(
    repos: Path, folder: str, command: str
) -> None:
    """
    Commands that neither commit on main nor push it or force are allowed.

    :param Path repos: the two repositories.
    :param str folder: the working directory of the command.
    :param str command: the shell command.
    :returns: a pass means there is no refusal.
    :rtype: None
    """
    script = load_script()

    assert script.refusal(command, repos / folder) is None


@pytest.mark.parametrize(
    "command",
    [
        "git push --force origin topic",
        "git push origin topic --force",
        "git push -f",
        "git push -uf origin topic",
        "git push --force-with-lease=topic origin topic",
        "git push origin +topic",
        "git push --mirror",
        "git -C . push --force",
        "git -c a.b=c push origin main",
        "git push origin main",
        "git push origin main>log",
        "git push origin main&>log",
        "git push origin HEAD:main",
        "git push origin topic:refs/heads/main",
        "git push origin :main",
        "git push origin :",
        "git push --delete origin main",
        "git push --all origin",
        "git push --al origin",
        "git push --b origin",
        "git push --branche origin",
        "git push --m origin",
        "git push --mirr origin",
        "git push origin 'refs/heads/*:refs/heads/*'",
        "git push -u origin main",
        "git push origin topic main",
        "git push origin topic:heads/main",
        "git push --repo origin origin main",
        "git push --rep=origin origin main",
        "git push -fo x origin topic",
        "git push -fu origin topic",
        "setsid git push --force origin topic",
        "stdbuf -oL git push --force origin topic",
        "sudo git push --force origin topic",
        "time git push --force origin topic",
        "xargs git push --force origin topic",
    ],
)
def test_a_forced_push_or_a_push_to_main_is_refused(
    repos: Path, command: str
) -> None:
    """
    The push forms the deny rules miss are refused too.

    :param Path repos: the two repositories.
    :param str command: the shell command.
    :returns: a pass means the push is refused from a work branch.
    :rtype: None
    """
    script = load_script()

    assert script.refusal(command, repos / "work") is not None


@pytest.mark.parametrize(
    "command",
    [
        "git push",
        "git push origin",
        "git push origin HEAD",
        "git push origin @",
        "git push -u",
        "git push -o ci.skip origin",
        "git push --pu ci.skip origin",
        "git push --push-o ci.skip origin",
        "git push --push-o=ci.skip origin",
        "git push --rece git-receive-pack origin",
        "git push --ex git-receive-pack origin",
        "git push --rep origin",
        "git push --recu no origin",
        "git push --recurse-submodules no origin",
        "git push -uo ci.skip origin",
        "git push -qo ci.skip origin",
        "git push -ofoo origin",
        "git push -uofoo origin",
    ],
)
def test_a_bare_push_on_main_is_refused(repos: Path, command: str) -> None:
    """
    A push that names no branch pushes the current one.

    :param Path repos: the two repositories.
    :param str command: the shell command.
    :returns: a pass means the push from main is refused.
    :rtype: None
    """
    script = load_script()

    assert script.refusal(command, repos / "main") is not None


@pytest.mark.parametrize(
    "command",
    [
        "git switch main && git pull && git push",
        "git switch main; git push origin HEAD",
        "git checkout main && git push origin",
        "git checkout main\ngit push -u origin @",
    ],
)
def test_a_bare_push_after_switching_to_main_is_refused(
    repos: Path, command: str
) -> None:
    """
    The push runs on the branch an earlier command switched to.

    :param Path repos: the two repositories.
    :param str command: the shell command.
    :returns: a pass means the push from the work repository is refused.
    :rtype: None
    """
    script = load_script()

    reason = script.refusal(command, repos / "work")

    assert reason is not None
    assert "main" in reason


def test_the_refusal_of_a_push_from_main_says_how_to_branch(
    repos: Path,
) -> None:
    """
    Branching in the same command as the push would be refused again.

    :param Path repos: the two repositories.
    :returns: a pass means the reason asks for a command of its own.
    :rtype: None
    """
    script = load_script()

    reason = script.refusal("git push", repos / "main")

    assert reason is not None
    assert "in a command of its own" in reason


@pytest.mark.parametrize("mode", ["upstream", "tracking"])
def test_a_bare_push_of_a_branch_that_tracks_main_is_refused(
    repos: Path, mode: str
) -> None:
    """
    With ``push.default=upstream`` a bare push can land on main.

    :param Path repos: the two repositories.
    :param str mode: the value of ``push.default``, old or new name.
    :returns: a pass means the push is refused.
    :rtype: None
    """
    script = load_script()
    for key, value in (
        ("push.default", mode),
        ("branch.topic.merge", "refs/heads/main"),
    ):
        subprocess.run(
            ["git", "-C", str(repos / "work"), "config", key, value],
            check=True,
        )

    assert script.refusal("git push", repos / "work") is not None


@pytest.mark.parametrize(
    "command",
    [
        "git commit -m 'unbalanced",
        "cd $NOWHERE_AT_ALL && git commit -m t",
        "cd /no/such/folder && git commit -m t",
    ],
)
def test_a_commit_the_guard_cannot_judge_is_refused(
    repos: Path, command: str
) -> None:
    """
    Not understanding a commit never allows it.

    :param Path repos: the two repositories.
    :param str command: the shell command.
    :returns: a pass means there is a reason.
    :rtype: None
    """
    script = load_script()

    assert script.refusal(command, repos / "work")


@pytest.mark.parametrize(
    "command",
    [
        "git push --force origin 'x",
        'git commit -m "x',
        "git commit -m $(date",
    ],
)
def test_an_unclosed_git_command_is_refused_with_a_reason(
    repos: Path, command: str
) -> None:
    """
    A quote or substitution left open never lets a commit or push through.

    :param Path repos: the two repositories.
    :param str command: the shell command.
    :returns: a pass means the reason says the command cannot be told.
    :rtype: None
    """
    script = load_script()

    reason = script.refusal(command, repos / "work")

    assert reason is not None
    assert "cannot tell" in reason


def test_a_commit_outside_a_repository_is_refused(repos: Path) -> None:
    """
    Without a repository the branch cannot be told.

    :param Path repos: the folder above both repositories, not one itself.
    :returns: a pass means the reason says the place cannot be told.
    :rtype: None
    """
    script = load_script()

    reason = script.refusal("git commit -m t", repos)

    assert reason is not None
    assert "cannot tell" in reason


@pytest.mark.parametrize(
    ("folder", "command"),
    [
        ("work", "echo $((1<<2))\ngit push origin main"),
        ("work", 'echo "$((1<<n))"\ngit push origin main'),
        ("main", "(( x = 1<<n ))\ngit commit -m x"),
        ("main", "for ((i = 1<<k; i; i--)); do :; done\ngit commit -m x"),
        ("main", "echo $(( $(git commit -m t) << 1 ))"),
    ],
)
def test_a_shift_in_arithmetic_is_not_a_heredoc(
    repos: Path, folder: str, command: str
) -> None:
    """
    The lines after an arithmetic ``<<`` are still judged.

    :param Path repos: the two repositories.
    :param str folder: the working directory of the command.
    :param str command: the shell command.
    :returns: a pass means the refusal names main.
    :rtype: None
    """
    script = load_script()

    reason = script.refusal(command, repos / folder)

    assert reason is not None
    assert "main" in reason


def test_a_stray_parenthesis_word_is_refused_with_a_reason(
    repos: Path,
) -> None:
    """
    An escaped ``)`` looks like the end of a subshell that never began.

    :param Path repos: the two repositories.
    :returns: a pass means there is a reason and no crash.
    :rtype: None
    """
    script = load_script()

    reason = script.refusal('echo ")"; \\) ; git commit', repos / "work")

    assert reason is not None
    assert "cannot tell" in reason


@pytest.mark.parametrize(
    ("command", "allowed"),
    [
        ("git push -- origin main", False),
        ("git push -- origin work", True),
        (
            "git switch main && git checkout other f.py && git commit -m x",
            False,
        ),
        ("git switch main && git checkout -- other && git commit -m x", False),
        (
            "git switch main && git switch --force-create=main"
            " && git commit -m x",
            False,
        ),
        (
            "git switch main && git switch --orphan fresh && git commit -m x",
            True,
        ),
        (
            "git switch main && git checkout --orphan fresh"
            " && git commit -m x",
            True,
        ),
        (
            "git switch main && git switch --force-create fresh"
            " && git commit -m x",
            True,
        ),
        ("((x=1)); cat <<E\ngit push origin main\nE", True),
        ("echo `(cat <<E\ngit push origin main\nE\n)`", True),
    ],
)
def test_rare_forms_are_judged_as_git_and_the_shell_read_them(
    repos: Path, command: str, allowed: bool
) -> None:
    """
    ``--``, path checkouts, new branches and heredocs are told apart.

    :param Path repos: the two repositories.
    :param str command: the shell command, run from the work branch.
    :param bool allowed: whether the guard must let it through.
    :returns: a pass means the guard answers as expected.
    :rtype: None
    """
    script = load_script()
    add_branch(repos / "work", "other")

    reason = script.refusal(command, repos / "work")

    assert (reason is None) is allowed, reason


def run_hook(payload: str) -> subprocess.CompletedProcess[str]:
    """
    Run the script as Claude Code does, with the JSON on stdin.

    :param str payload: the text given on stdin.
    :returns: the finished process.
    :rtype: subprocess.CompletedProcess[str]
    """
    return subprocess.run(
        [sys.executable, str(SCRIPT)],
        input=payload,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )


@pytest.mark.parametrize(
    ("folder", "status"),
    [("main", 2), ("work", 0)],
)
def test_the_hook_answers_with_its_exit_status(
    repos: Path, folder: str, status: int
) -> None:
    """
    Exit 2 blocks the tool call; exit 0 lets it through in silence.

    :param Path repos: the two repositories.
    :param str folder: the working directory of the command.
    :param int status: the expected exit status.
    :returns: a pass means the status matches and only a refusal writes.
    :rtype: None
    """
    payload = {
        "tool_input": {"command": "git commit -m t"},
        "cwd": str(repos / folder),
    }

    done = run_hook(json.dumps(payload))

    assert done.returncode == status
    assert bool(done.stderr) is (status == 2)
    assert done.stdout == ""


def test_a_payload_the_hook_cannot_read_blocks_a_commit() -> None:
    """
    A broken payload that speaks of a git commit is refused.

    :returns: a pass means exit status 2 with a reason.
    :rtype: None
    """
    done = run_hook("{ git commit")

    assert done.returncode == 2
    assert done.stderr


def test_an_unexpected_error_blocks_a_commit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    A bug in the guard does not let a commit through.

    :param pytest.MonkeyPatch monkeypatch: the attribute patcher.
    :returns: a pass means exit status 2.
    :rtype: None
    """
    script = load_script()

    def broken(command: str, cwd: Path) -> str | None:
        """
        Fail as a bug would.

        :param str command: unused.
        :param Path cwd: unused.
        :returns: never.
        :rtype: str | None
        :raises RuntimeError: always.
        """
        raise RuntimeError(f"bug {command} {cwd}")

    monkeypatch.setattr(script, "refusal", broken)
    payload = {"tool_input": {"command": "git commit"}, "cwd": "/"}
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(payload)))

    assert script.main() == 2


def test_the_settings_run_the_guard_before_every_bash_call() -> None:
    """
    The script is wired as a PreToolUse hook that blocks when it fails.

    :returns: a pass means the Bash matcher runs the guard script.
    :rtype: None
    """
    (entry,) = settings()["hooks"]["PreToolUse"]
    (hook,) = entry["hooks"]

    assert entry["matcher"] == "Bash"
    assert "scripts/claude_guard.py" in hook["command"]
    assert hook["onFailure"] == "block"


def run_settings_command(
    project: Path, payload: str
) -> subprocess.CompletedProcess[str]:
    """
    Run the hook command of the settings with ``sh``, as Claude Code does.

    :param Path project: the value of ``CLAUDE_PROJECT_DIR``.
    :param str payload: the text given on stdin.
    :returns: the finished process.
    :rtype: subprocess.CompletedProcess[str]
    """
    (entry,) = settings()["hooks"]["PreToolUse"]
    return subprocess.run(
        ["sh", "-c", entry["hooks"][0]["command"]],
        input=payload,
        env={**os.environ, "CLAUDE_PROJECT_DIR": str(project)},
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )


def test_a_checkout_without_the_guard_does_not_block(repos: Path) -> None:
    """
    An older checkout must not refuse the command that leaves it.

    :param Path repos: the two repositories, without the script.
    :returns: a pass means exit status 0 and no output.
    :rtype: None
    """
    payload = {"tool_input": {"command": "git switch topic"}}

    done = run_settings_command(repos / "main", json.dumps(payload))

    assert (done.returncode, done.stdout, done.stderr) == (0, "", "")


@pytest.mark.parametrize(
    ("folder", "status"),
    [("main", 2), ("work", 0)],
)
def test_the_settings_command_passes_stdin_and_status_on(
    repos: Path, folder: str, status: int
) -> None:
    """
    With the script present the command answers as the script does.

    :param Path repos: the two repositories.
    :param str folder: the working directory of the command.
    :param int status: the expected exit status.
    :returns: a pass means the payload was read and the status kept.
    :rtype: None
    """
    payload = {
        "tool_input": {"command": "git commit -m t"},
        "cwd": str(repos / folder),
    }

    done = run_settings_command(ROOT, json.dumps(payload))

    assert done.returncode == status


def test_the_hook_outlasts_the_time_given_to_make_check() -> None:
    """
    The script gives up, and refuses, before Claude Code cancels the hook.

    :returns: a pass means the hook timeout is the longer one.
    :rtype: None
    """
    script = load_script()
    (entry,) = settings()["hooks"]["PreToolUse"]

    assert entry["hooks"][0]["timeout"] > script.CHECK_TIMEOUT_S


@pytest.mark.parametrize(
    "command", ["git commit -m t", "cd . && git commit -m t"]
)
def test_a_commit_with_a_failing_check_is_refused(
    repos: Path, command: str
) -> None:
    """
    The refusal carries the end of the output of ``make check``.

    :param Path repos: the two repositories.
    :param str command: the shell command.
    :returns: a pass means the reason quotes the failure.
    :rtype: None
    """
    script = load_script()
    write_check(repos / "work", "@echo boom-detail; exit 1")

    reason = script.refusal(command, repos / "work")

    assert reason is not None
    assert "make check" in reason
    assert "boom-detail" in reason


def test_a_commit_with_a_passing_check_is_allowed_once_checked(
    repos: Path,
) -> None:
    """
    The check runs before the commit, once per repository, from its top.

    :param Path repos: the two repositories.
    :returns: a pass means the recipe ran exactly once at the top.
    :rtype: None
    """
    script = load_script()
    write_check(repos / "work", "@echo ran >> runs")
    (repos / "work" / "sub").mkdir()

    reason = script.refusal(
        "git commit -m a && git commit -m b", repos / "work" / "sub"
    )

    assert reason is None
    assert (repos / "work" / "runs").read_text() == "ran\n"


def test_every_repository_to_get_a_commit_is_checked(repos: Path) -> None:
    """
    A green first repository does not cover the second one.

    :param Path repos: the two repositories.
    :returns: a pass means the failure of the second one refuses.
    :rtype: None
    """
    script = load_script()
    other = make_repo(repos / "other", "topic")
    write_check(repos / "work", "@exit 0")
    write_check(other, "@echo boom-other; exit 1")

    reason = script.refusal(
        "git commit -m a && git -C ../other commit -m b", repos / "work"
    )

    assert reason is not None
    assert "boom-other" in reason


def test_a_check_target_with_prerequisites_is_run(repos: Path) -> None:
    """
    ``check: deps`` is a check target too.

    :param Path repos: the two repositories.
    :returns: a pass means the failing prerequisite refuses the commit.
    :rtype: None
    """
    script = load_script()
    makefile = "check: deps\ndeps:\n\t@exit 1\n"
    (repos / "work" / "Makefile").write_text(makefile)

    reason = script.refusal("git commit -m t", repos / "work")

    assert reason is not None
    assert "make check" in reason


@pytest.mark.parametrize(
    ("shell_line", "status"),
    [("exit 1", 1), ("kill -9 $$", -9)],
)
def test_a_check_that_does_not_exit_zero_is_refused(
    repos: Path,
    monkeypatch: pytest.MonkeyPatch,
    shell_line: str,
    status: int,
) -> None:
    """
    Status 1 and death by a signal are both failures.

    :param Path repos: the two repositories.
    :param pytest.MonkeyPatch monkeypatch: the attribute patcher.
    :param str shell_line: what stands in for ``make check``.
    :param int status: the return code it ends with.
    :returns: a pass means the reason names that return code.
    :rtype: None
    """
    script = load_script()
    write_check(repos / "work", "@exit 0")
    monkeypatch.setattr(script, "CHECK_COMMAND", ("sh", "-c", shell_line))

    reason = script.refusal("git commit -m t", repos / "work")

    assert reason is not None
    assert f"(exit {status})" in reason


@pytest.mark.parametrize("command", ["git status", "git push origin topic"])
def test_only_a_commit_runs_the_check(repos: Path, command: str) -> None:
    """
    Other git commands do not pay for the check.

    :param Path repos: the two repositories.
    :param str command: the shell command.
    :returns: a pass means a failing check is never reached.
    :rtype: None
    """
    script = load_script()
    write_check(repos / "work", "@exit 1")

    assert script.refusal(command, repos / "work") is None


def test_a_refused_commit_on_main_does_not_run_the_check(
    repos: Path,
) -> None:
    """
    There is no point in checking a commit that is refused anyway.

    :param Path repos: the two repositories.
    :returns: a pass means the recipe never ran.
    :rtype: None
    """
    script = load_script()
    write_check(repos / "main", "@echo ran >> runs")

    assert script.refusal("git commit -m t", repos / "main") is not None
    assert not (repos / "main" / "runs").exists()


def test_a_makefile_without_check_does_not_block(repos: Path) -> None:
    """
    Only a project with a ``check`` target is gated.

    :param Path repos: the two repositories.
    :returns: a pass means the commit is allowed.
    :rtype: None
    """
    script = load_script()
    (repos / "work" / "Makefile").write_text("lint:\n\t@exit 1\n")

    assert script.refusal("git commit -m t", repos / "work") is None


def test_the_check_runs_without_the_session_environment(
    repos: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    Variables of the session would change what the tests see.

    :param Path repos: the two repositories.
    :param pytest.MonkeyPatch monkeypatch: the environment patcher.
    :returns: a pass means none of the variables reaches the recipe.
    :rtype: None
    """
    script = load_script()
    names = (
        "VIRTUAL_ENV",
        "CRISOL_PROVIDER",
        "CRISOL_RUNTIME",
        "CRISOL_REGISTRY",
        "CRISOL_HARDWARE",
    )
    for name in names:
        monkeypatch.setenv(name, "set")
    values = "".join(f"$${name}" for name in names)
    write_check(repos / "work", f'@test -z "{values}"')

    assert script.refusal("git commit -m t", repos / "work") is None


def test_a_check_that_takes_too_long_is_refused(
    repos: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    A timeout refuses the commit and stops the whole process group.

    A surviving ``sleep`` would hold the output pipe open for its 30 s.

    :param Path repos: the two repositories.
    :param pytest.MonkeyPatch monkeypatch: the attribute patcher.
    :returns: a pass means the reason speaks of the time limit and comes
        long before the recipe would end.
    :rtype: None
    """
    script = load_script()
    monkeypatch.setattr(script, "CHECK_TIMEOUT_S", 0.3)
    write_check(repos / "work", "@sleep 30")
    start = time.monotonic()

    reason = script.refusal("git commit -m t", repos / "work")

    assert time.monotonic() - start < 10
    assert reason is not None
    assert "longer than" in reason


def test_a_check_that_cannot_run_is_refused(
    repos: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    No ``make`` on the machine does not mean a green check.

    :param Path repos: the two repositories.
    :param pytest.MonkeyPatch monkeypatch: the attribute patcher.
    :returns: a pass means the reason says the check could not run.
    :rtype: None
    """
    script = load_script()
    write_check(repos / "work", "@exit 0")
    monkeypatch.setattr(script, "CHECK_COMMAND", ("no-such-make", "check"))

    reason = script.refusal("git commit -m t", repos / "work")

    assert reason is not None
    assert "could not run" in reason
