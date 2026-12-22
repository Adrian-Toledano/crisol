"""Helpers for the documentation freshness tests (standard library only).

The file is ordered constants, then functions.
"""

import re
from pathlib import Path
from typing import Any

import typer.main

from crisol.entrypoints.cli.lazy import find_entry, load_command
from crisol.entrypoints.cli.main import app

ROOT = Path(__file__).resolve().parents[2]
COMMAND_PREFIXES = ("uv run crisol ", "crisol ")
INLINE_CODE = re.compile(r"`([^`\n]+)`")
FENCE = "```"
PLACEHOLDER_STARTS = ("-", "<", "[", "$", "/", ".", "(", "#")
ALTERNATIVES = re.compile(r"\\?\|")

LINK = re.compile(r"\[[^\]]*\]\(([^)\s]+)")
PATH_ROOTS = (
    "docs/",
    "src/",
    "config/",
    "deploy/",
    "tests/",
    "scripts/",
    ".github/",
)
NOT_A_PATH = ("*", "<", "{", "$", "...", "…")
EXTERNAL = ("http://", "https://", "mailto:", "#")

# Paths a doc names on purpose although the file is not in the checkout.
# Key: (document, path as written). The value is the reason.
ALLOWED_PATHS = {
    ("docs/endpoint-contract.md", "deploy/runtime/.env"): "user file, ignored",
    ("docs/install.md", "deploy/runtime/.env"): "user file, ignored",
    ("docs/runtime.md", "deploy/runtime/.env"): "user file, ignored",
    ("docs/runtime.md", "docs/config.example.yaml"): "upstream llama-swap",
    ("docs/plan.md", "docs/research/plan-phase-N.md"): "N is a placeholder",
    ("docs/plan.md", "docs/salvage.md"): "said to be removed",
    ("docs/plan.md", "deploy/linux/"): "said to have no file",
    ("docs/plan.md", "docs/research/phase-9-findings/domain.md"): (
        "Phase 9 piece table written before the files were named"
    ),
}

# Commands a doc names on purpose although the CLI does not have them: the
# doc says they are deferred or dropped. Key: (document, unknown word).
ALLOWED_MISSING = {
    ("docs/backlog.md", "server"): "deferred, ADR-0022, said as such",
    ("docs/scope.md", "server"): "deferred, ADR-0022, said as such",
    ("docs/plan.md", "server"): "deferred, ADR-0022, the plan keeps it",
    ("docs/plan.md", "loop"): "reflection loop dropped, ADR-0034",
}


def current_docs() -> list[Path]:
    """
    List the documents that must describe the code as it is now.

    History folders (`docs/research`, `docs/adr`, `docs/walkthrough`) are
    not listed: they record what was true when they were written.

    :returns: The README and the top-level `docs/*.md` files.
    :rtype: list[Path]
    """
    return [ROOT / "README.md", *sorted((ROOT / "docs").glob("*.md"))]


def doc_name(path: Path) -> str:
    """
    Name a document relative to the repository root.

    :param Path path: A file under the repository.
    :returns: The relative path as text.
    :rtype: str
    """
    return str(path.relative_to(ROOT))


def command_tree() -> Any:
    """
    Get the real command tree of the `crisol` CLI, in-process.

    :returns: The root group built from the Typer app; its lazy
        commands are loaded by `child_command`.
    :rtype: Any
    """
    return typer.main.get_command(app)


def quoted_commands(text: str) -> list[str]:
    """
    Find the `crisol ...` commands quoted in a document.

    A command is an inline code span, or a line of a fenced block, that
    starts with `crisol ` or `uv run crisol `.

    :param str text: The markdown text.
    :returns: The commands, each without the `uv run ` prefix.
    :rtype: list[str]
    """
    found = []
    for snippet in code_snippets(text):
        for prefix in COMMAND_PREFIXES:
            if snippet.startswith(prefix):
                found.append(snippet.removeprefix("uv run "))
                break
    return found


def code_snippets(text: str) -> list[str]:
    """
    Split a document into its inline spans and fenced-block lines.

    :param str text: The markdown text.
    :returns: Each snippet, stripped.
    :rtype: list[str]
    """
    snippets: list[str] = []
    in_fence = False
    for line in text.splitlines():
        if line.lstrip().startswith(FENCE):
            in_fence = not in_fence
        elif in_fence:
            snippets.append(line.strip())
        else:
            snippets.extend(m.strip() for m in INLINE_CODE.findall(line))
    return snippets


def missing_word(command: str, root: Any) -> str | None:
    """
    Find the first word of a command that the CLI does not have.

    Words after the command path (options, placeholders, arguments) end
    the walk. A word such as `list|show` names alternatives: each must
    exist, and the walk goes on with the first.

    :param str command: A command starting with `crisol `.
    :param Any root: The root of the command tree.
    :returns: The unknown word, or None when the path exists.
    :rtype: str | None
    """
    node = root
    for word in command.split()[1:]:
        if not hasattr(node, "commands"):
            return None
        if word.startswith(PLACEHOLDER_STARTS):
            return None
        children = [
            child_command(node, name, node is root)
            for name in ALTERNATIVES.split(word)
        ]
        if None in children:
            return word
        node = children[0]
    return None


def child_command(group: Any, word: str, is_root: bool) -> Any:
    """
    Get the subcommand of a group, loading a lazy one of the root.

    :param Any group: The group to look in.
    :param str word: The subcommand name.
    :param bool is_root: True for the root group, whose commands are lazy.
    :returns: The command, or None when the group has no such command.
    :rtype: Any
    """
    entry = find_entry(word) if is_root else None
    if entry is not None:
        return load_command(entry)
    return group.commands.get(word)


def stale_commands(path: Path, root: Any) -> list[str]:
    """
    List the commands in a document that the CLI does not have.

    :param Path path: The document.
    :param Any root: The root of the command tree.
    :returns: One line per stale command, naming the file.
    :rtype: list[str]
    """
    problems = []
    for command in quoted_commands(path.read_text(encoding="utf-8")):
        word = missing_word(command, root)
        allowed = (doc_name(path), word) in ALLOWED_MISSING
        if word is not None and not allowed:
            problems.append(f"{doc_name(path)}: `{command}` ({word})")
    return problems


def missing_paths(path: Path) -> list[str]:
    """
    List the links and file paths in a document that do not exist.

    Two things are checked: markdown link targets (relative to the
    document) and inline code spans that start with a repository folder,
    such as `docs/runtime.md` (relative to the repository root).

    :param Path path: The document.
    :returns: One line per missing target, naming the file.
    :rtype: list[str]
    """
    text = path.read_text(encoding="utf-8")
    targets = [(path.parent / t, t) for t in link_targets(text)]
    targets += [(ROOT / t, t) for t in code_paths(text)]
    return [
        f"{doc_name(path)}: {shown}"
        for full, shown in targets
        if not full.exists() and (doc_name(path), shown) not in ALLOWED_PATHS
    ]


def link_targets(text: str) -> list[str]:
    """
    Find the local targets of the markdown links in a text.

    :param str text: The markdown text.
    :returns: Each target without its `#anchor`; web links are left out.
    :rtype: list[str]
    """
    found = []
    for target in LINK.findall(text):
        if not target.startswith(EXTERNAL):
            found.append(target.split("#")[0])
    return [target for target in found if target]


def code_paths(text: str) -> list[str]:
    """
    Find the inline code spans that name a file or folder of the repo.

    :param str text: The markdown text.
    :returns: Each path, with no trailing punctuation.
    :rtype: list[str]
    """
    found = []
    for snippet in INLINE_CODE.findall(text):
        if is_repo_path(snippet):
            found.append(snippet.split("#")[0].rstrip(".,:;"))
    return found


def is_repo_path(snippet: str) -> bool:
    """
    Tell whether a code span names one file or folder of the repository.

    :param str snippet: The text of an inline code span.
    :returns: True when it starts with a repository folder, has no space
        and no wildcard or placeholder mark.
    :rtype: bool
    """
    if not snippet.startswith(PATH_ROOTS) or " " in snippet:
        return False
    return not any(mark in snippet for mark in NOT_A_PATH)
