"""Measure the design of the code and append the rows to `design.csv`.

Standard library only. `measure` writes one row per metric and scope
(size, churn, coupling, files per change, and optionally mutation
survivors and coverage), tagged with the git sha. `compare` prints two shas
side by side with the ratio and a verdict. The header is the schema and
the file is append only, like `perf.csv` (it reuses the writer of
`perf_tooling.py`).

Run it with `make design-metrics ARGS="measure"` or
`ARGS="compare <sha_a> <sha_b>"`. The file is
`$CRISOL_PERF_DIR/design.csv`, by default
`~/.local/share/crisol/perf/design.csv`. It takes a few seconds, so it
never asks first. The git runner and the clock are injected, so the tests
never start `git` or read real time.
"""

import argparse
import ast
import csv
import json
import os
import sys
import tomllib
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from perf_tooling import Runner, RunResult, append_rows, subprocess_runner

COLUMNS = (
    "timestamp",
    "git_sha",
    "metric",
    "scope",
    "value",
    "unit",
    "note",
)
ALL = "all"
PERF_DIR_VARIABLE = "CRISOL_PERF_DIR"
DEFAULT_PERF_DIR = "~/.local/share/crisol/perf"
CSV_NAME = "design.csv"
PACKAGE = "src/crisol"
CHURN_COMMITS = 200
LOWER = "lower"
HIGHER = "higher"
NEUTRAL = "neutral"
DIRECTIONS = {
    "size_lines": LOWER,
    "size_files": LOWER,
    "size_ports": NEUTRAL,
    "size_settings_keys": LOWER,
    "size_cli_commands": NEUTRAL,
    "size_cli_options": LOWER,
    "size_dependencies": LOWER,
    "size_doc_pages": NEUTRAL,
    "churn_commits": LOWER,
    "churn_lines": LOWER,
    "coupling_fan_in": NEUTRAL,
    "coupling_fan_out": LOWER,
    "coupling_cycles": LOWER,
    "files_per_change": LOWER,
    "mutation_survivors": LOWER,
    "coverage_percent": HIGHER,
}
# The dry-run proxy of plan principle 13: the figure is how many `src/` and
# `tests/` files name the thing a change of that kind touches. The same
# list is in docs/research/phase-9-metrics.md.
REFERENCE_CHANGES = (
    ("cli option", "--repeats"),
    ("probe", "cli.help"),
    ("setting", "perf_dir"),
    ("port", "GpuSensor"),
)
OWN_TEST = "test_design_metrics.py"
CLI_CALLS = ("command", "add_typer")
CLI_FOLDER = "entrypoints/cli"


@dataclass(frozen=True, slots=True)
class Environment:
    """
    Everything the script takes from the outside, so tests can replace it.

    :ivar Runner runner: Runs a git command with an optional timeout.
    :ivar Callable say: Prints one line.
    :ivar Callable now: Returns the aware ISO timestamp for the rows.
    :ivar Path root: The repository folder.
    """

    runner: Runner
    say: Callable[[str], None]
    now: Callable[[], str]
    root: Path


Row = dict[str, str]
Graph = dict[str, set[str]]


def main(argv: Sequence[str], env: Environment) -> int:
    """
    Run the script.

    :param Sequence[str] argv: Command-line arguments.
    :param Environment env: The injected outside world.
    :returns: 0 on success, 1 when a sha has no rows.
    :rtype: int
    """
    args = parse_args(argv)
    if args.command == "compare":
        return compare(args, env)
    rows = measure_rows(env, args.mutants, args.coverage_json)
    append_rows(args.csv, stamp_rows(rows, env), COLUMNS)
    env.say(f"Wrote {len(rows)} rows to {args.csv}.")
    return 0


def default_csv(environ: Mapping[str, str]) -> Path:
    """
    Name the CSV file, the same folder `crisol perf` uses.

    :param Mapping[str, str] environ: The environment variables.
    :returns: `design.csv` in `CRISOL_PERF_DIR`, or in the default folder.
    :rtype: Path
    """
    folder = environ.get(PERF_DIR_VARIABLE) or DEFAULT_PERF_DIR
    return Path(folder).expanduser() / CSV_NAME


def parse_args(argv: Sequence[str]) -> argparse.Namespace:
    """
    Read the command line.

    :param Sequence[str] argv: Command-line arguments.
    :returns: The parsed arguments.
    :rtype: argparse.Namespace
    """
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--csv", type=Path, default=default_csv(os.environ))
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    measure = commands.add_parser("measure", parents=[common])
    measure.add_argument("--mutants", type=Path, help="lines: module count")
    measure.add_argument("--coverage-json", type=Path)
    compare_parser = commands.add_parser("compare", parents=[common])
    compare_parser.add_argument("sha_a")
    compare_parser.add_argument("sha_b")
    compare_parser.add_argument("--full", action="store_true")
    return parser.parse_args(list(argv))


def measure_rows(
    env: Environment, mutants: Path | None, coverage: Path | None
) -> list[Row]:
    """
    Take every metric.

    :param Environment env: The injected outside world.
    :param Path | None mutants: A `module count` text file, or None.
    :param Path | None coverage: A coverage.py JSON file, or None.
    :returns: The rows, without the stamp columns.
    :rtype: list[Row]
    """
    rows = size_rows(env.root)
    rows.extend(churn_rows(env))
    rows.extend(coupling_rows(env.root))
    rows.extend(change_rows(env.root))
    rows.extend(mutant_rows(mutants, env))
    rows.extend(coverage_rows(coverage, env))
    return rows


def row(
    metric: str, scope: str, value: float, unit: str, note: str = ""
) -> Row:
    """
    Build one row without the stamp columns.

    :param str metric: The metric name.
    :param str scope: A module path or `all`.
    :param float value: The number.
    :param str unit: What the number counts.
    :param str note: Free text.
    :returns: The row.
    :rtype: Row
    """
    return {
        "metric": metric,
        "scope": scope,
        "value": f"{value:g}",
        "unit": unit,
        "note": note,
    }


def source_files(root: Path) -> list[Path]:
    """
    List the Python files of the package, sorted.

    :param Path root: The repository folder.
    :returns: The files under `src/crisol`.
    :rtype: list[Path]
    """
    return sorted((root / PACKAGE).rglob("*.py"))


def relative(path: Path, root: Path) -> str:
    """
    Name a file by its path from the repository root.

    :param Path path: A file in the repository.
    :param Path root: The repository folder.
    :returns: The path with forward slashes.
    :rtype: str
    """
    return path.relative_to(root).as_posix()


def size_rows(root: Path) -> list[Row]:
    """
    Count lines, files, ports, settings, CLI, dependencies and docs.

    :param Path root: The repository folder.
    :returns: The size rows.
    :rtype: list[Row]
    """
    files = source_files(root)
    rows = line_rows(files, root)
    rows.extend(layer_rows(files, root))
    rows.append(port_row(root))
    rows.append(settings_row(root))
    rows.extend(cli_rows(files))
    rows.extend(dependency_rows(root))
    pages = len(list((root / "docs").rglob("*.md")))
    rows.append(row("size_doc_pages", ALL, pages, "pages"))
    return rows


def line_rows(files: list[Path], root: Path) -> list[Row]:
    """
    Count the lines of each file and of all of them.

    :param list files: The package files.
    :param Path root: The repository folder.
    :returns: One row per file and one total.
    :rtype: list[Row]
    """
    rows = [
        row("size_lines", relative(path, root), count_lines(path), "lines")
        for path in files
    ]
    total = sum(float(item["value"]) for item in rows)
    return [*rows, row("size_lines", ALL, total, "lines")]


def count_lines(path: Path) -> int:
    """
    Count the lines of a text file.

    :param Path path: The file.
    :returns: The number of lines.
    :rtype: int
    """
    return len(path.read_text().splitlines())


def layer_name(path: Path, root: Path) -> str:
    """
    Name the layer of a file: the folder under `src/crisol`, or `root`.

    :param Path path: A package file.
    :param Path root: The repository folder.
    :returns: `domain`, `application` and so on, or `root`.
    :rtype: str
    """
    parts = path.relative_to(root / PACKAGE).parts
    return parts[0] if len(parts) > 1 else "root"


def layer_rows(files: list[Path], root: Path) -> list[Row]:
    """
    Count the files in each layer and in all.

    :param list files: The package files.
    :param Path root: The repository folder.
    :returns: One row per layer and one total.
    :rtype: list[Row]
    """
    counts: dict[str, int] = {}
    for path in files:
        layer = layer_name(path, root)
        counts[layer] = counts.get(layer, 0) + 1
    rows = [
        row("size_files", k, v, "files") for k, v in sorted(counts.items())
    ]
    return [*rows, row("size_files", ALL, len(files), "files")]


def parse_tree(path: Path) -> ast.Module:
    """
    Parse a Python file.

    :param Path path: The file.
    :returns: The syntax tree.
    :rtype: ast.Module
    """
    return ast.parse(path.read_text())


def port_row(root: Path) -> Row:
    """
    Count the `Protocol` classes of `domain/ports.py`.

    :param Path root: The repository folder.
    :returns: The `size_ports` row.
    :rtype: Row
    """
    tree = parse_tree(root / PACKAGE / "domain" / "ports.py")
    ports = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.ClassDef) and has_protocol_base(node)
    ]
    return row("size_ports", ALL, len(ports), "ports")


def has_protocol_base(node: ast.ClassDef) -> bool:
    """
    Tell whether a class lists `Protocol` among its bases.

    :param ast.ClassDef node: The class.
    :returns: True for a port.
    :rtype: bool
    """
    return any(
        isinstance(base, ast.Name) and base.id == "Protocol"
        for base in node.bases
    )


def settings_row(root: Path) -> Row:
    """
    Count the annotated fields of the `Settings` class.

    :param Path root: The repository folder.
    :returns: The `size_settings_keys` row.
    :rtype: Row
    """
    tree = parse_tree(root / PACKAGE / "config" / "settings.py")
    keys = [
        item
        for node in ast.walk(tree)
        if isinstance(node, ast.ClassDef) and node.name == "Settings"
        for item in node.body
        if isinstance(item, ast.AnnAssign)
    ]
    return row("size_settings_keys", ALL, len(keys), "keys")


def cli_rows(files: list[Path]) -> list[Row]:
    """
    Count the registered commands and the `typer.Option` declarations.

    A command is a `.command(...)` or `.add_typer(...)` call in the CLI
    folder. It is a proxy: a command added in a loop counts once.

    :param list files: The package files.
    :returns: The `size_cli_commands` and `size_cli_options` rows.
    :rtype: list[Row]
    """
    calls = [
        node
        for path in files
        if CLI_FOLDER in path.as_posix()
        for node in ast.walk(parse_tree(path))
        if isinstance(node, ast.Call)
    ]
    commands = [c for c in calls if called_attribute(c) in CLI_CALLS]
    options = [c for c in calls if called_attribute(c) == "Option"]
    return [
        row("size_cli_commands", ALL, len(commands), "commands"),
        row("size_cli_options", ALL, len(options), "options"),
    ]


def called_attribute(call: ast.Call) -> str:
    """
    Name the method of a call such as `app.command(...)`.

    :param ast.Call call: The call node.
    :returns: The attribute name, or an empty string.
    :rtype: str
    """
    func = call.func
    return func.attr if isinstance(func, ast.Attribute) else ""


def dependency_rows(root: Path) -> list[Row]:
    """
    Count the dependencies declared in `pyproject.toml`.

    :param Path root: The repository folder.
    :returns: One row each for runtime, optional and dev.
    :rtype: list[Row]
    """
    with (root / "pyproject.toml").open("rb") as handle:
        data = tomllib.load(handle)
    optional = data["project"].get("optional-dependencies", {})
    groups = data.get("dependency-groups", {})
    counts = {
        "runtime": len(data["project"].get("dependencies", [])),
        "optional": sum(len(names) for names in optional.values()),
        "dev": sum(len(names) for names in groups.values()),
    }
    return [
        row("size_dependencies", k, v, "packages") for k, v in counts.items()
    ]


def churn_rows(env: Environment) -> list[Row]:
    """
    Count the commits and changed lines per file over recent history.

    :param Environment env: The injected outside world.
    :returns: Rows for files that still exist, plus a note with the size.
    :rtype: list[Row]
    """
    command = (
        "git",
        "-C",
        str(env.root),
        "log",
        f"-{CHURN_COMMITS}",
        "--numstat",
        "--pretty=tformat:@@commit",
        "--",
        "src",
    )
    totals = parse_numstat(env.runner(command, None).stdout)
    rows: list[Row] = []
    for path, (commits, changed) in sorted(totals.items()):
        if not (env.root / path).is_file():
            continue
        size = f"lines={count_lines(env.root / path)}"
        rows.append(row("churn_commits", path, commits, "commits", size))
        rows.append(row("churn_lines", path, changed, "lines", size))
    return rows


def parse_numstat(text: str) -> dict[str, tuple[int, int]]:
    """
    Add up `git log --numstat` output per file.

    :param str text: Output with `@@commit` between commits.
    :returns: Path to (commits touching it, lines added plus removed).
    :rtype: dict[str, tuple[int, int]]
    """
    totals: dict[str, tuple[int, int]] = {}
    for line in text.splitlines():
        parts = line.split("\t")
        if len(parts) != 3:
            continue
        commits, changed = totals.get(parts[2], (0, 0))
        moved = sum(int(p) for p in parts[:2] if p.isdigit())
        totals[parts[2]] = (commits + 1, changed + moved)
    return totals


def coupling_rows(root: Path) -> list[Row]:
    """
    Count fan-in, fan-out and import cycles inside `src/crisol`.

    :param Path root: The repository folder.
    :returns: Fan-in and fan-out per module and the cycle count.
    :rtype: list[Row]
    """
    files = source_files(root)
    names = {module_name(path, root): path for path in files}
    graph = {
        name: imported_modules(path, name, set(names))
        for name, path in names.items()
    }
    rows: list[Row] = []
    for name, path in names.items():
        scope = relative(path, root)
        fan_in = sum(1 for targets in graph.values() if name in targets)
        rows.append(row("coupling_fan_in", scope, fan_in, "modules"))
        rows.append(
            row("coupling_fan_out", scope, len(graph[name]), "modules")
        )
    cycles = find_cycles(graph)
    note = " -> ".join(cycles[0]) if cycles else ""
    rows.append(row("coupling_cycles", ALL, len(cycles), "cycles", note))
    return rows


def module_name(path: Path, root: Path) -> str:
    """
    Turn a file path into a dotted module name.

    :param Path path: A package file.
    :param Path root: The repository folder.
    :returns: For example `crisol.domain.ports`; a package for `__init__`.
    :rtype: str
    """
    parts = list((path.relative_to(root / "src")).with_suffix("").parts)
    if parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def imported_modules(path: Path, name: str, known: set[str]) -> set[str]:
    """
    Find the package modules a file imports, at any depth of the tree.

    :param Path path: The file.
    :param str name: Its dotted module name.
    :param set known: Every module name of the package.
    :returns: The distinct imported modules, without the file itself.
    :rtype: set[str]
    """
    found: set[str] = set()
    for node in ast.walk(parse_tree(path)):
        for dotted in import_targets(node, name, path.stem == "__init__"):
            target = resolve(dotted, known)
            if target and target != name:
                found.add(target)
    return found


def import_targets(node: ast.AST, name: str, is_package: bool) -> list[str]:
    """
    List the dotted names one import statement refers to.

    :param ast.AST node: Any node; only imports give names.
    :param str name: The dotted name of the file that holds the node.
    :param bool is_package: True when the file is an `__init__`.
    :returns: Dotted names, each possibly longer than a module.
    :rtype: list[str]
    """
    if isinstance(node, ast.Import):
        return [alias.name for alias in node.names]
    if not isinstance(node, ast.ImportFrom):
        return []
    base = from_base(node, name, is_package)
    return [f"{base}.{alias.name}" for alias in node.names] if base else []


def from_base(node: ast.ImportFrom, name: str, is_package: bool) -> str:
    """
    Resolve the module of a `from` import, relative or absolute.

    :param ast.ImportFrom node: The import.
    :param str name: The dotted name of the importing file.
    :param bool is_package: True when the file is an `__init__`.
    :returns: The absolute dotted module, or an empty string.
    :rtype: str
    """
    if node.level == 0:
        return node.module or ""
    parts = name.split(".")
    keep = len(parts) - node.level + (1 if is_package else 0)
    prefix = parts[:keep]
    if node.module:
        prefix.append(node.module)
    return ".".join(prefix)


def resolve(dotted: str, known: set[str]) -> str:
    """
    Cut a dotted name back to the longest known module.

    :param str dotted: For example `crisol.domain.ports.GpuSensor`.
    :param set known: Every module name of the package.
    :returns: The module, or an empty string for an outside name.
    :rtype: str
    """
    parts = dotted.split(".")
    while parts:
        candidate = ".".join(parts)
        if candidate in known:
            return candidate
        parts.pop()
    return ""


def find_cycles(graph: Graph) -> list[list[str]]:
    """
    Find import cycles with a depth-first search (one per back edge).

    :param dict graph: Module to the modules it imports.
    :returns: Each cycle as a path that starts and ends at the same module.
    :rtype: list[list[str]]
    """
    cycles: list[list[str]] = []
    done: set[str] = set()
    for start in sorted(graph):
        visit(start, graph, [], done, cycles)
    return cycles


def visit(
    name: str,
    graph: Graph,
    stack: list[str],
    done: set[str],
    cycles: list[list[str]],
) -> None:
    """
    Walk one module and its imports, recording each back edge.

    :param str name: The module to visit.
    :param dict graph: Module to the modules it imports.
    :param list stack: The modules on the current path.
    :param set done: Modules already fully visited.
    :param list cycles: Receives the cycles found.
    :returns: Nothing.
    :rtype: None
    """
    if name in stack:
        start = stack.index(name)
        cycles.append([*stack[start:], name])
        return
    if name in done:
        return
    stack.append(name)
    for target in sorted(graph[name]):
        visit(target, graph, stack, done, cycles)
    stack.pop()
    done.add(name)


def change_rows(root: Path) -> list[Row]:
    """
    Count the files that name each reference change (the dry-run proxy).

    :param Path root: The repository folder.
    :returns: One row per reference change.
    :rtype: list[Row]
    """
    rows: list[Row] = []
    for _kind, name in REFERENCE_CHANGES:
        in_src = count_mentions(root / "src", name)
        in_tests = count_mentions(root / "tests", name)
        note = f"src={in_src} tests={in_tests}"
        rows.append(
            row("files_per_change", name, in_src + in_tests, "files", note)
        )
    return rows


def count_mentions(folder: Path, name: str) -> int:
    """
    Count the Python files under a folder whose text holds a name.

    The tests of this script name every reference change, so they are not
    counted.

    :param Path folder: `src` or `tests`.
    :param str name: The text to look for.
    :returns: The number of files.
    :rtype: int
    """
    files = [p for p in folder.rglob("*.py") if p.name != OWN_TEST]
    return sum(1 for path in files if name in path.read_text())


def mutant_rows(path: Path | None, env: Environment) -> list[Row]:
    """
    Read the surviving mutants per module from a text file.

    :param Path | None path: A file of `module count` lines, or None.
    :param Environment env: The injected outside world.
    :returns: One row per module and a total; nothing without a file.
    :rtype: list[Row]
    """
    if path is None:
        env.say("No --mutants file: mutation survivors skipped.")
        return []
    counts: dict[str, int] = {}
    for line in path.read_text().splitlines():
        parts = line.split()
        if len(parts) == 2 and not line.startswith("#"):
            counts[parts[0]] = int(parts[1])
    rows = [
        row("mutation_survivors", k, v, "mutants")
        for k, v in sorted(counts.items())
    ]
    total = sum(counts.values())
    return [*rows, row("mutation_survivors", ALL, total, "mutants")]


def coverage_rows(path: Path | None, env: Environment) -> list[Row]:
    """
    Read line coverage from a `coverage json` report.

    :param Path | None path: The report, or None.
    :param Environment env: The injected outside world.
    :returns: One row per file and the total; nothing without a report.
    :rtype: list[Row]
    """
    if path is None:
        env.say("No --coverage-json file: coverage skipped.")
        return []
    data = json.loads(path.read_text())
    rows = [
        row(
            "coverage_percent",
            name,
            item["summary"]["percent_covered"],
            "percent",
        )
        for name, item in sorted(data["files"].items())
    ]
    total = data["totals"]["percent_covered"]
    return [*rows, row("coverage_percent", ALL, total, "percent")]


def stamp_rows(rows: list[Row], env: Environment) -> list[Row]:
    """
    Add the timestamp and the full commit sha to every row.

    :param list rows: The rows from the metrics.
    :param Environment env: The injected outside world.
    :returns: New rows with the stamp columns filled.
    :rtype: list[Row]
    """
    sha = git_output(env, "rev-parse", "HEAD").stdout.strip()
    stamp = {"timestamp": env.now(), "git_sha": sha}
    return [{**stamp, **item} for item in rows]


def git_output(env: Environment, *args: str) -> RunResult:
    """
    Run git in the repository folder.

    :param Environment env: The injected outside world.
    :param str args: The git arguments.
    :returns: The result.
    :rtype: RunResult
    """
    return env.runner(("git", "-C", str(env.root), *args), None)


def compare(args: argparse.Namespace, env: Environment) -> int:
    """
    Print the rows of two shas side by side.

    :param argparse.Namespace args: The parsed arguments.
    :param Environment env: The injected outside world.
    :returns: 0, or 1 when a sha has no rows in the file.
    :rtype: int
    """
    table = read_rows(args.csv)
    shas = (args.sha_a, args.sha_b)
    sides = [pick_rows(table, resolve_sha(sha, env)) for sha in shas]
    for sha, side in zip(shas, sides, strict=True):
        if not side:
            env.say(f"No rows for {sha} in {args.csv}.")
            return 1
    for line in compare_lines(sides[0], sides[1], args.full):
        env.say(line)
    return 0


def read_rows(path: Path) -> list[Row]:
    """
    Read the CSV file by column name.

    :param Path path: The file; a missing one gives no rows.
    :returns: The rows.
    :rtype: list[Row]
    """
    if not path.exists():
        return []
    with path.open(newline="") as handle:
        return [dict(item) for item in csv.DictReader(handle)]


def resolve_sha(sha: str, env: Environment) -> str:
    """
    Turn a short sha or a name into the full sha, with git.

    :param str sha: What the user typed.
    :param Environment env: The injected outside world.
    :returns: The full sha, or the text itself when git does not know it.
    :rtype: str
    """
    result = git_output(env, "rev-parse", sha)
    full = result.stdout.strip()
    return full if result.returncode == 0 and full else sha


def pick_rows(table: list[Row], sha: str) -> dict[tuple[str, str], Row]:
    """
    Keep the latest row of each metric and scope for one sha.

    :param list table: Every row of the file.
    :param str sha: The full sha, or a prefix.
    :returns: (metric, scope) to row; later rows replace earlier ones.
    :rtype: dict[tuple[str, str], Row]
    """
    return {
        (item["metric"], item["scope"]): item
        for item in table
        if item["git_sha"].startswith(sha)
    }


def compare_lines(
    side_a: dict[tuple[str, str], Row],
    side_b: dict[tuple[str, str], Row],
    full: bool,
) -> list[str]:
    """
    Build the text lines of the comparison and its totals.

    :param dict side_a: Rows of the first sha.
    :param dict side_b: Rows of the second sha.
    :param bool full: True to print every scope, else only `all` and the
        scopes whose value changed.
    :returns: Header, one line per shown pair, and a summary line.
    :rtype: list[str]
    """
    lines = [
        f"{'metric':<22}{'scope':<44}{'a':>9}{'b':>9}{'ratio':>7}  verdict"
    ]
    tally = {"better": 0, "worse": 0, "same": 0, "changed": 0, "n/a": 0}
    for key in sorted(side_a.keys() | side_b.keys()):
        old, new = side_a.get(key), side_b.get(key)
        verdict = judge(key[0], old, new)
        tally[verdict] += 1
        if full or key[1] == ALL or verdict != "same":
            lines.append(pair_line(key, old, new, verdict))
    counts = ", ".join(f"{n} {name}" for name, n in tally.items() if n)
    return [*lines, counts]


def value_of(item: Row | None) -> float | None:
    """
    Read the number of a row.

    :param Row | None item: A row, or None.
    :returns: The value, or None for a missing row.
    :rtype: float | None
    """
    return None if item is None else float(item["value"])


def judge(metric: str, old: Row | None, new: Row | None) -> str:
    """
    Say whether a metric got better, worse or stayed the same.

    :param str metric: The metric name; its direction is in `DIRECTIONS`.
    :param Row | None old: The first sha's row.
    :param Row | None new: The second sha's row.
    :returns: `better`, `worse`, `same`, `changed` (no direction) or `n/a`
        (a row is missing).
    :rtype: str
    """
    before, after = value_of(old), value_of(new)
    if before is None or after is None:
        return "n/a"
    if before == after:
        return "same"
    wanted = DIRECTIONS.get(metric, NEUTRAL)
    if wanted == NEUTRAL:
        return "changed"
    improved = after < before if wanted == LOWER else after > before
    return "better" if improved else "worse"


def pair_line(
    key: tuple[str, str], old: Row | None, new: Row | None, verdict: str
) -> str:
    """
    Format one comparison line.

    :param tuple key: (metric, scope).
    :param Row | None old: The first sha's row.
    :param Row | None new: The second sha's row.
    :param str verdict: The verdict from `judge`.
    :returns: The line.
    :rtype: str
    """
    before, after = value_of(old), value_of(new)
    ratio = "-"
    if before and after is not None:
        ratio = f"{after / before:.2f}"
    left = "-" if before is None else f"{before:g}"
    right = "-" if after is None else f"{after:g}"
    return (
        f"{key[0]:<22}{key[1][-42:]:<44}{left:>9}{right:>9}{ratio:>7}"
        f"  {verdict}"
    )


def real_environment() -> Environment:
    """
    Build the environment of a real run.

    :returns: The git runner, the clock and the repository of this checkout.
    :rtype: Environment
    """
    return Environment(
        runner=subprocess_runner,
        say=print,
        now=lambda: datetime.now().astimezone().isoformat(timespec="seconds"),
        root=Path(__file__).resolve().parents[1],
    )


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:], real_environment()))
