#!/usr/bin/env python3
"""
PreToolUse hook of Claude Code for Bash commands (`.claude/settings.json`).

It reads the hook JSON on stdin and exits 2, with the reason on stderr, to
refuse a command that commits on ``main``, pushes to ``main`` or forces a
push. It covers the forms the deny rules cannot match (``git -C``, ``git -c``,
a bare ``git push``). Before any other ``git commit`` it runs ``make check`` in
the repository, when its Makefile has that target, and refuses the commit when
the check fails, takes too long or cannot run. It is a guard against mistakes,
not a security boundary: git aliases, scripts and other programs that run git
are not seen.

Known limits:

- The check and the branch are read from the state BEFORE the command runs.
  Edits chained with a commit (``sed ... && git commit``) are not checked,
  and ``git switch -c y && git commit`` from main is refused.
- Scripts given to a shell on stdin (``bash <<EOF``,
  ``echo "git commit" | bash``) and ``find -exec`` are not seen.

Standard library only. The command is split by a small lexer of its own, as
``shlex`` does not know heredocs or command substitutions.

The file is ordered constants, classes, functions.
"""

import json
import os
import re
import signal
import subprocess
import sys
from dataclasses import dataclass, field, replace
from pathlib import Path

MAIN = "main"
MAIN_REFS = (MAIN, "heads/main", "refs/heads/main")
BLANKS = " \t\r"
SEPARATORS = ";&|"
HEREDOC = re.compile(r"-?[ \t]*\\?(['\"]?)([^\s;&|<>()'\"\\]+)\1")
REDIRECTION = re.compile(r"[<>&|]+")
ASSIGNMENT = re.compile(r"[A-Za-z_]\w*\+?=")
SHELLS = ("bash", "sh", "zsh")
CHECK_COMMAND = ("nice", "-n", "19", "make", "check")
# Below the hook timeout in .claude/settings.json, so the refusal is ours.
CHECK_TIMEOUT_S: float = 840


class Unreadable(Exception):
    """
    The command or its repository cannot be told for sure.
    """


@dataclass(slots=True)
class Lexer:
    """
    Split shell text into simple commands.

    A subshell or substitution is wrapped in ``["("]`` and ``[")"]``, so a
    ``cd`` inside it can be undone.

    :ivar str text: the shell text.
    :ivar int pos: the next character to read.
    :ivar list[list[str]] commands: the finished commands.
    :ivar list[str] words: the words of the current command.
    :ivar str | None word: the current word, ``None`` between words.
    :ivar bool skip: whether the next word is a redirection target.
    :ivar list[str] heredocs: delimiters whose bodies are still to skip.
    :ivar int arithmetic: how many open ``((`` surround the position;
        inside, ``<<`` is a shift.
    """

    text: str
    pos: int = 0
    commands: list[list[str]] = field(default_factory=list)
    words: list[str] = field(default_factory=list)
    word: str | None = None
    skip: bool = False
    heredocs: list[str] = field(default_factory=list)
    arithmetic: int = 0

    def read(self, closer: str = "") -> None:
        """
        Read commands up to the closing character or the end.

        :param str closer: ``)`` or a backtick, empty for the whole text.
        :returns: nothing.
        :rtype: None
        :raises Unreadable: when a quote or group is not closed.
        """
        while self.pos < len(self.text):
            char = self.text[self.pos]
            self.pos += 1
            if char == closer:
                self.end_command()
                return
            self.step(char)
        if closer:
            raise Unreadable(f"missing {closer}")
        self.end_command()

    def step(self, char: str) -> None:
        """
        Handle one unquoted character.

        :param str char: the character just read.
        :returns: nothing.
        :rtype: None
        :raises Unreadable: when a quote or group is not closed.
        """
        if char in BLANKS:
            self.end_word()
        elif char == "\n":
            self.end_command()
            self.skip_heredocs()
        elif char == "#" and self.word is None:
            self.skip_comment()
        elif char == "(":
            self.group(")")
        elif char in "<>" or (
            char == "&" and self.text.startswith(">", self.pos)
        ):
            self.redirect(char)
        elif char in SEPARATORS or char == ")":
            self.end_command()
        else:
            self.literal(char)

    def literal(self, char: str) -> None:
        """
        Handle a character that is part of a word.

        :param str char: the character just read.
        :returns: nothing.
        :rtype: None
        :raises Unreadable: when a quote or substitution is not closed.
        """
        if char == "\\":
            self.escape()
        elif char == "'":
            self.single_quoted()
        elif char == '"':
            self.double_quoted()
        elif char == "`":
            self.substitution("`")
        elif char == "$" and self.text.startswith("(", self.pos):
            self.pos += 1
            self.substitution(")")
        else:
            self.add(char)

    def add(self, text: str) -> None:
        """
        Add text to the current word.

        :param str text: the text.
        :returns: nothing.
        :rtype: None
        """
        self.word = (self.word or "") + text

    def escape(self) -> None:
        """
        Read the character after a backslash; a newline joins two lines.

        :returns: nothing.
        :rtype: None
        """
        start = self.pos
        end = start + 1
        char = self.text[start:end]
        self.pos = end
        if char != "\n":
            self.add(char)

    def single_quoted(self) -> None:
        """
        Read up to the closing single quote.

        :returns: nothing.
        :rtype: None
        :raises Unreadable: when there is none.
        """
        end = self.text.find("'", self.pos)
        if end < 0:
            raise Unreadable("missing '")
        start = self.pos
        self.add(self.text[start:end])
        self.pos = end + 1

    def double_quoted(self) -> None:
        """
        Read up to the closing double quote, following substitutions.

        :returns: nothing.
        :rtype: None
        :raises Unreadable: when there is none.
        """
        self.add("")
        while self.pos < len(self.text):
            char = self.text[self.pos]
            self.pos += 1
            if char == '"':
                return
            if char in "\\`$":
                self.literal(char)
            else:
                self.add(char)
        raise Unreadable('missing "')

    def substitution(self, closer: str) -> None:
        """
        Read the commands of ``$( )`` or backticks inside a word.

        :param str closer: the closing character.
        :returns: nothing.
        :rtype: None
        :raises Unreadable: when it is not closed.
        """
        outer = (self.words, (self.word or "") + "$", self.skip)
        self.words, self.word, self.skip = [], None, False
        self.group(closer)
        self.words, self.word, self.skip = outer

    def group(self, closer: str) -> None:
        """
        Read a subshell between its two markers.

        :param str closer: the closing character.
        :returns: nothing.
        :rtype: None
        :raises Unreadable: when it is not closed.
        """
        self.end_command()
        self.commands.append(["("])
        doubled = closer == ")" and self.text.startswith("(", self.pos)
        self.arithmetic += doubled
        self.read(closer)
        self.arithmetic -= doubled
        self.commands.append([")"])

    def redirect(self, char: str) -> None:
        """
        Drop a redirection and remember a heredoc.

        :param str char: the first character of the operator.
        :returns: nothing.
        :rtype: None
        """
        if self.word is not None and self.word.isdigit():
            self.word = None
        self.end_word()
        shift = self.arithmetic > 0
        if char == "<" and self.text.startswith("<", self.pos) and not shift:
            found = HEREDOC.match(self.text, self.pos + 1)
            if found:
                self.heredocs.append(found[2])
                self.pos = found.end()
                return
        rest = REDIRECTION.match(self.text, self.pos)
        if rest:
            self.pos = rest.end()
        self.skip = True

    def skip_heredocs(self) -> None:
        """
        Jump over the bodies of the pending heredocs.

        :returns: nothing.
        :rtype: None
        """
        while self.heredocs and self.pos < len(self.text):
            end = self.text.find("\n", self.pos)
            end = len(self.text) if end < 0 else end
            start = self.pos
            line = self.text[start:end]
            self.pos = end + 1
            if line.lstrip("\t") == self.heredocs[0]:
                self.heredocs.pop(0)

    def skip_comment(self) -> None:
        """
        Jump to the end of the line.

        :returns: nothing.
        :rtype: None
        """
        end = self.text.find("\n", self.pos)
        self.pos = len(self.text) if end < 0 else end

    def end_word(self) -> None:
        """
        Close the current word.

        :returns: nothing.
        :rtype: None
        """
        if self.word is None:
            return
        if not self.skip:
            self.words.append(self.word)
        self.word, self.skip = None, False

    def end_command(self) -> None:
        """
        Close the current command.

        :returns: nothing.
        :rtype: None
        """
        self.end_word()
        if self.words:
            self.commands.append(self.words)
        self.words, self.skip = [], False


@dataclass(frozen=True, slots=True)
class Git:
    """
    One git invocation.

    :ivar Path | None cwd: the folder it runs in, ``None`` when unknown.
    :ivar tuple[str, ...] location: the options that choose the repository.
    :ivar str subcommand: the subcommand.
    :ivar tuple[str, ...] args: the arguments of the subcommand.
    :ivar bool switched_to_main: whether an earlier command of the same
        text switched to main.
    """

    cwd: Path | None
    location: tuple[str, ...]
    subcommand: str
    args: tuple[str, ...]
    switched_to_main: bool = False

    def ask(self, *query: str) -> str:
        """
        Query the repository of this invocation.

        :param str query: a read-only git command.
        :returns: its output, empty when git answers "no" (status 1).
        :rtype: str
        :raises Unreadable: when the repository cannot be told.
        """
        if self.cwd is None:
            raise Unreadable("unknown working directory")
        done = subprocess.run(
            ["git", *self.location, *query],
            cwd=self.cwd,
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        if done.returncode > 1:
            raise Unreadable(done.stderr.strip())
        return done.stdout.strip()

    def branch(self) -> str:
        """
        Name the branch this invocation runs on.

        :returns: the branch, empty on a detached HEAD.
        :rtype: str
        :raises Unreadable: when the repository cannot be told.
        """
        if self.switched_to_main:
            return MAIN
        return self.ask("symbolic-ref", "-q", "--short", "HEAD")

    def has_branch(self, name: str) -> bool:
        """
        Say whether the repository has a local branch.

        :param str name: the branch.
        :returns: whether it exists now, before the text runs.
        :rtype: bool
        :raises Unreadable: when the repository cannot be told.
        """
        ref = f"refs/heads/{name}"
        return self.ask("rev-parse", "--verify", "-q", ref) != ""


@dataclass(slots=True)
class Judge:
    """
    Walk the commands in order, following the folder and the branch.

    :ivar Path | None cwd: the current folder, ``None`` when unknown.
    :ivar list[Path | None] outer: the folders around open subshells.
    :ivar bool on_main: whether an earlier command left the text on main.
    :ivar list[Git] commits: the commits that may go ahead.
    """

    cwd: Path | None
    outer: list[Path | None] = field(default_factory=list)
    on_main: bool = False
    commits: list[Git] = field(default_factory=list)

    def script(self, text: str) -> str | None:
        """
        Judge shell text.

        :param str text: the shell text.
        :returns: the reason to refuse it, or ``None``.
        :rtype: str | None
        :raises Unreadable: when it cannot be judged.
        """
        lexer = Lexer(text)
        lexer.read()
        for words in lexer.commands:
            reason = self.command(words)
            if reason:
                return reason
        return None

    def command(self, words: list[str]) -> str | None:
        """
        Judge one simple command.

        :param list[str] words: its words.
        :returns: the reason to refuse it, or ``None``.
        :rtype: str | None
        :raises Unreadable: when it cannot be judged.
        """
        if words == ["("]:
            self.outer.append(self.cwd)
            return None
        if words == [")"]:
            if not self.outer:
                raise Unreadable("unbalanced )")
            self.cwd = self.outer.pop()
            return None
        git_dir, words = strip_prefix(words)
        if not words:
            return None
        name = Path(words[0]).name
        if name in ("cd", "pushd"):
            self.cwd = changed_directory(self.cwd, words[1:])
        elif name == "git":
            return self.git(parse_git(self.cwd, git_dir + words[1:]))
        elif name in SHELLS or name == "eval":
            return self.script(inline_script(words))
        return None

    def git(self, git: Git) -> str | None:
        """
        Judge one git invocation.

        :param Git git: the invocation.
        :returns: the reason to refuse it, or ``None``.
        :rtype: str | None
        :raises Unreadable: when the repository cannot be told.
        """
        if git.subcommand in ("checkout", "switch"):
            self.on_main = on_main_after(git, self.on_main)
        git = replace(git, switched_to_main=self.on_main)
        if git.subcommand == "commit":
            return self.commit(git)
        if git.subcommand == "push":
            return push_refusal(git)
        return None

    def commit(self, git: Git) -> str | None:
        """
        Judge a commit.

        :param Git git: the invocation.
        :returns: the reason to refuse it, or ``None``.
        :rtype: str | None
        :raises Unreadable: when the repository cannot be told.
        """
        if git.branch() == MAIN:
            return (
                "commit on main is not allowed; create a work branch first, "
                "in a command of its own (CLAUDE.md, Workflow)"
            )
        self.commits.append(git)
        return None


def main() -> int:
    """
    Run the hook.

    :returns: 0 to let the command through, 2 to refuse it.
    :rtype: int
    """
    raw = sys.stdin.read()
    try:
        payload = json.loads(raw)
        command = payload["tool_input"]["command"]
        reason = refusal(command, Path(payload.get("cwd") or Path.cwd()))
    except Exception as error:
        if not mentions_commit_or_push(raw):
            return 0
        reason = f"the guard could not judge this git command: {error!r}"
    if reason is None:
        return 0
    print(f"claude_guard: {reason}", file=sys.stderr)
    return 2


def refusal(command: str, cwd: Path) -> str | None:
    """
    Say why a Bash command must not run.

    :param str command: the command.
    :param Path cwd: the folder it starts in.
    :returns: the reason, or ``None`` when it may run.
    :rtype: str | None
    """
    if "git" not in command:
        return None
    try:
        judge = Judge(cwd)
        return judge.script(command) or check_refusal(judge.commits)
    except Unreadable as error:
        if not mentions_commit_or_push(command):
            return None
        return (
            f"cannot tell what this command does or where ({error}); "
            "run the git command on its own, with plain paths"
        )


def mentions_commit_or_push(text: str) -> bool:
    """
    Say whether unreadable text may be a commit or a push.

    :param str text: the text.
    :returns: whether it names git and one of the two.
    :rtype: bool
    """
    return "git" in text and ("commit" in text or "push" in text)


def check_refusal(commits: list[Git]) -> str | None:
    """
    Run ``make check`` in each repository about to get a commit.

    :param list[Git] commits: the commit invocations.
    :returns: the reason to refuse, or ``None``.
    :rtype: str | None
    :raises Unreadable: when a repository cannot be told.
    """
    tops = (git.ask("rev-parse", "--show-toplevel") for git in commits)
    for top in dict.fromkeys(tops):
        if has_check(Path(top)):
            failure = run_check(Path(top))
            if failure:
                return f"commit refused in {top}: {failure}"
    return None


def has_check(top: Path) -> bool:
    """
    Say whether a repository has a ``make check``.

    :param Path top: the top folder of the repository.
    :returns: whether its Makefile defines the target.
    :rtype: bool
    """
    makefile = top / "Makefile"
    if not makefile.is_file():
        return False
    target = re.compile(r"^check\s*:(?!=)", re.MULTILINE)
    return target.search(makefile.read_text(errors="replace")) is not None


def run_check(top: Path) -> str | None:
    """
    Run the check without the variables of the session.

    :param Path top: the top folder of the repository.
    :returns: what went wrong, or ``None`` when it passed.
    :rtype: str | None
    """
    session = (
        "VIRTUAL_ENV", "CRISOL_PROVIDER", "CRISOL_RUNTIME",
        "CRISOL_REGISTRY", "CRISOL_HARDWARE",
    )  # fmt: skip
    env = {
        name: value
        for name, value in os.environ.items()
        if name not in session
    }  # fmt: skip
    try:
        check = subprocess.Popen(
            CHECK_COMMAND,
            cwd=top,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            errors="replace",
            start_new_session=True,
        )
    except OSError as error:
        return f"make check could not run: {error}"
    return check_outcome(check)


def check_outcome(check: subprocess.Popen[str]) -> str | None:
    """
    Wait for the check and describe a failure.

    :param subprocess.Popen[str] check: the running check, its own group.
    :returns: what went wrong, or ``None`` when it passed.
    :rtype: str | None
    """
    try:
        output = check.communicate(timeout=CHECK_TIMEOUT_S)[0]
    except subprocess.TimeoutExpired:
        os.killpg(check.pid, signal.SIGKILL)
        check.communicate()
        return f"make check took longer than {CHECK_TIMEOUT_S} s"
    if check.returncode == 0:
        return None
    tail = "\n".join(output.splitlines()[-40:])
    return f"make check failed (exit {check.returncode}):\n{tail}"


def strip_prefix(words: list[str]) -> tuple[list[str], list[str]]:
    """
    Drop keywords, assignments and wrappers before the program.

    :param list[str] words: the words of a command.
    :returns: the git options a ``GIT_DIR`` assignment stands for, and the
        words from the program on.
    :rtype: tuple[list[str], list[str]]
    """
    keywords = ("if", "then", "else", "elif", "do", "while", "until", "!")
    skipped = (*keywords, "{")
    git_dir: list[str] = []
    start = 0
    while start < len(words):
        word = words[start]
        if word.startswith("GIT_DIR="):
            git_dir = ["--git-dir", word.removeprefix("GIT_DIR=")]
        elif word not in skipped and not ASSIGNMENT.match(word):
            break
        start += 1
    return git_dir, unwrap(words[start:])


def unwrap(words: list[str]) -> list[str]:
    """
    Skip a wrapper such as ``nice -n 19`` or ``timeout 30``.

    :param list[str] words: the words from the program on.
    :returns: the words from the wrapped git or shell on, or the input.
    :rtype: list[str]
    """
    wrappers = (
        "command", "env", "exec", "flock", "ionice", "nice", "nohup",
        "setsid", "stdbuf", "sudo", "time", "timeout", "xargs",
    )  # fmt: skip
    if not words or Path(words[0]).name not in wrappers:
        return words
    wrapped = ("git", "eval", *SHELLS)
    for index, word in enumerate(words):
        if Path(word).name in wrapped:
            return words[index:]
    return words


def changed_directory(cwd: Path | None, args: list[str]) -> Path | None:
    """
    Follow a ``cd``.

    :param Path | None cwd: the folder before.
    :param list[str] args: the arguments of ``cd``.
    :returns: the folder after, ``None`` when it cannot be told.
    :rtype: Path | None
    """
    targets = [
        arg
        for arg in args
        if arg == "-" or not arg.startswith("-")
    ]  # fmt: skip
    target = os.path.expandvars(targets[0]) if targets else "~"
    if cwd is None or target == "-" or "$" in target:
        return None
    moved = cwd / Path(target).expanduser()
    return moved if moved.is_dir() else None


def parse_git(cwd: Path | None, args: list[str]) -> Git:
    """
    Separate the global options of git from the subcommand.

    :param Path | None cwd: the current folder.
    :param list[str] args: the words after ``git``.
    :returns: the invocation.
    :rtype: Git
    """
    locating = ("-C", "--git-dir", "--work-tree")
    with_value = (*locating, "-c", "--namespace", "--config-env")
    location: list[str] = []
    rest = iter(args)
    for arg in rest:
        if not arg.startswith("-"):
            return Git(cwd, tuple(location), arg, tuple(rest))
        value = next(rest, "") if arg in with_value else ""
        if arg in locating:
            folder = Path(os.path.expandvars(value)).expanduser()
            location += [arg, str(folder)]
        elif arg.startswith(("--git-dir=", "--work-tree=")):
            location.append(arg)
    return Git(cwd, tuple(location), "", ())


def inline_script(words: list[str]) -> str:
    """
    The shell text given to ``eval`` or to a shell with ``-c``.

    :param list[str] words: the command.
    :returns: the text, empty when there is none.
    :rtype: str
    """
    if Path(words[0]).name == "eval":
        return " ".join(words[1:])
    for index, word in enumerate(words[1:], start=1):
        if re.fullmatch(r"-[a-z]*c", word):
            following = index + 1
            return "".join(words[following:][:1])
    return ""


def on_main_after(git: Git, before: bool) -> bool:
    """
    Follow a ``checkout`` or ``switch``.

    Main is left only when the command clearly lands on another branch;
    a command that may fail or only restore files, ``--patch`` included,
    leaves things as before.

    :param Git git: the invocation.
    :param bool before: whether the text was on main before it.
    :returns: whether the text is on main after it.
    :rtype: bool
    :raises Unreadable: when the repository is needed and cannot be told.
    """
    if restores_hunks(git.args):
        return before
    created = created_branch(git)
    if created is None:
        if switches_to_main(git.args):
            return True
        return before and not switches_to_a_branch(git)
    name, forced = created
    if name == MAIN:
        return True
    return before and not (forced or not git.has_branch(name))


def restores_hunks(args: tuple[str, ...]) -> bool:
    """
    Say whether a ``checkout`` restores hunks picked by hand.

    :param tuple[str, ...] args: its arguments.
    :returns: whether one of them is ``--patch`` or ``-p``, also clustered.
    :rtype: bool
    """
    patch = re.compile(r"--patch?$|-[qfm]*p")
    return any(patch.match(arg) for arg in args)


def created_branch(git: Git) -> tuple[str, bool] | None:
    """
    Find the branch a ``checkout`` or ``switch`` creates.

    :param Git git: the invocation.
    :returns: its name and whether an existing one is overwritten, or
        ``None`` when the command creates none.
    :rtype: tuple[str, bool] | None
    """
    plain, forced = ("-c", "--create", "--orphan"), ("-C", "--force-create")
    if git.subcommand == "checkout":
        plain, forced = ("-b", "--orphan"), ("-B",)
    for index, arg in enumerate(git.args):
        option, value = split_option(arg)
        if option in plain or option in forced:
            following = index + 1
            if value is None:
                value = "".join(git.args[following:][:1])
            return value, option in forced
    return None


def split_option(arg: str) -> tuple[str, str | None]:
    """
    Separate a branch-creating option from the value in the same word.

    A cluster of short options (``-qb``) ends at the creating letter; what
    follows it is the branch (``-cy``).

    :param str arg: one argument of ``checkout`` or ``switch``.
    :returns: the option and its value, ``None`` when the word has none.
    :rtype: tuple[str, str | None]
    """
    cluster = re.fullmatch(r"-[qfmld]*([bBcC])(.*)", arg)
    if cluster:
        return f"-{cluster[1]}", cluster[2] or None
    option, equals, value = arg.partition("=")
    return option, value if equals else None


def switches_to_a_branch(git: Git) -> bool:
    """
    Say whether the one thing named is an existing branch.

    :param Git git: a ``checkout`` or ``switch`` that creates no branch.
    :returns: whether it moves to that branch.
    :rtype: bool
    :raises Unreadable: when the repository cannot be told.
    """
    named = [arg for arg in git.args if not arg.startswith("-")]
    if len(named) != 1 or "--" in git.args:
        return False
    return git.has_branch(named[0])


def switches_to_main(args: tuple[str, ...]) -> bool:
    """
    Say whether a ``checkout`` or ``switch`` lands on main.

    :param tuple[str, ...] args: its arguments.
    :returns: whether main is the one thing named.
    :rtype: bool
    """
    named = [arg for arg in args if not arg.startswith("-")]
    return named == [MAIN] and "--" not in args


def push_refusal(git: Git) -> str | None:
    """
    Judge a push.

    :param Git git: the invocation.
    :returns: the reason to refuse it, or ``None``.
    :rtype: str | None
    :raises Unreadable: when the repository is needed and cannot be told.
    """
    options, positional = split_push_args(git.args)
    refspecs = positional[1:]
    if is_forced(options) or any(ref.startswith("+") for ref in refspecs):
        return "force push is not allowed"
    if pushes_every_branch(options):
        return "a push of every branch includes main; name the branch"
    if refspecs:
        reaches_main = any(targets_main(git, ref) for ref in refspecs)
    else:
        reaches_main = "--tags" not in options and pushes_main_bare(git)
    if reaches_main:
        return (
            "push to main is not allowed; open a pull request from a work "
            "branch, created in a command of its own"
        )
    return None


def split_push_args(args: tuple[str, ...]) -> tuple[list[str], list[str]]:
    """
    Separate the options of ``git push`` from the remote and refspecs.

    :param tuple[str, ...] args: the arguments.
    :returns: the options and the positional arguments.
    :rtype: tuple[list[str], list[str]]
    """
    options: list[str] = []
    positional: list[str] = []
    rest = iter(args)
    for arg in rest:
        if not arg.startswith("-"):
            positional.append(arg)
            continue
        options.append(arg)
        if takes_next_word(arg):
            next(rest, "")
    return options, positional


def takes_next_word(option: str) -> bool:
    """
    Say whether the value of a push option is the word after it.

    Git takes any unambiguous start of a long option (``--push-o``). An
    ambiguous one matches here too, which is harmless as git rejects it.
    In a cluster of short options (``-uo``), ``o`` takes the rest of the
    word as its value, so it needs the next word only when it is last.

    :param str option: one option of ``git push``.
    :returns: whether it is a short cluster ending in ``-o``, or is or
        starts a long option that needs a value. ``-ovalue`` and
        ``--opt=value`` carry their own.
    :rtype: bool
    """
    if re.fullmatch(r"-[^-o]*o", option):
        return True
    long_with_value = (
        "--exec", "--push-option", "--receive-pack",
        "--recurse-submodules", "--repo",
    )  # fmt: skip
    return len(option) > len("--") and any(
        full.startswith(option)
        for full in long_with_value
    )  # fmt: skip


def is_forced(options: list[str]) -> bool:
    """
    Say whether the options force the push.

    :param list[str] options: the options of ``git push``.
    :returns: whether one of them is a force flag.
    :rtype: bool
    """
    for option in options:
        name = option.partition("=")[0]
        long_force = (
            name.startswith("--force") and name != "--force-if-includes"
        )
        short_force = re.match(r"-[^-o]*f", option)
        if long_force or short_force or name == "--mirror":
            return True
    return False


def pushes_every_branch(options: list[str]) -> bool:
    """
    Say whether an option pushes every branch.

    Git takes any unambiguous start of a long option (``--mirr``). An
    ambiguous one, which git rejects, is refused too.

    :param list[str] options: the options of ``git push``.
    :returns: whether one of them is, or starts, such an option.
    :rtype: bool
    """
    every_branch = ("--all", "--mirror", "--branches")
    return any(
        full.startswith(option)
        for option in options
        if len(option) > len("--")
        for full in every_branch
    )


def targets_main(git: Git, refspec: str) -> bool:
    """
    Say whether a refspec writes to main.

    :param Git git: the invocation.
    :param str refspec: one refspec.
    :returns: whether its destination is or may be main.
    :rtype: bool
    :raises Unreadable: when the current branch cannot be told.
    """
    if refspec == ":":
        return True  # matching: every branch both sides have, main included
    destination = refspec.rpartition(":")[2]
    if destination in ("HEAD", "@"):
        destination = git.branch()
    wildcard = "*" in destination and "refs/tags/" not in destination
    return destination in MAIN_REFS or wildcard


def pushes_main_bare(git: Git) -> bool:
    """
    Say whether a push without a refspec writes to main.

    :param Git git: the invocation.
    :returns: whether the current branch is main or pushes to it.
    :rtype: bool
    :raises Unreadable: when the repository cannot be told.
    """
    branch = git.branch()
    if branch == MAIN or not branch:
        return branch == MAIN
    upstream_modes = ("upstream", "tracking")
    if git.ask("config", "--get", "push.default") not in upstream_modes:
        return False
    return git.ask("config", "--get", f"branch.{branch}.merge") in MAIN_REFS


if __name__ == "__main__":
    sys.exit(main())
