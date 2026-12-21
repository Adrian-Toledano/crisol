"""Tests for `scripts/design_metrics.py`.

No test starts `git` for real or reads the real perf folder: the runner and
the clock are scripted and the repository is a tiny fake one in `tmp_path`.
The script is loaded by path because `scripts/` is not a package.

The file is ordered constants, functions, then tests.
"""

import csv
import importlib.util
import json
import sys
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[3]
SCRIPTS = ROOT / "scripts"
SCRIPT = SCRIPTS / "design_metrics.py"
METRICS_DOC = ROOT / "docs" / "research" / "phase-9-metrics.md"
SHA_A = "a" * 40
SHA_B = "b" * 40
NOW = "2026-12-20T10:00:00+01:00"
FAKE_FILES = {
    "src/crisol/__init__.py": "",
    "src/crisol/domain/__init__.py": "",
    "src/crisol/domain/ports.py": (
        "from typing import Protocol\n\n\n"
        "class One(Protocol):\n    pass\n\n\n"
        "class Two(Protocol):\n    pass\n\n\n"
        "class Plain:\n    pass\n"
    ),
    "src/crisol/domain/a.py": "from crisol.domain import b\n",
    "src/crisol/domain/b.py": "import crisol.domain.a\n",
    "src/crisol/application/__init__.py": "",
    "src/crisol/application/c.py": (
        "from crisol.domain import a\nfrom crisol.domain.b import thing\n"
    ),
    "src/crisol/config/__init__.py": "",
    "src/crisol/config/settings.py": (
        "class Settings:\n    perf_dir: str = 'x'\n    other: int = 1\n"
    ),
    "src/crisol/entrypoints/__init__.py": "",
    "src/crisol/entrypoints/cli/__init__.py": "",
    "src/crisol/entrypoints/cli/main.py": (
        "import typer\n\napp = typer.Typer()\n\n\n"
        "@app.command(name='go')\n"
        "def go(n: int = typer.Option(1, '--repeats')) -> None:\n"
        "    pass\n\n\n"
        "app.add_typer(typer.Typer(), name='sub')\n"
    ),
    "pyproject.toml": (
        "[project]\nname='x'\ndependencies=['a>=1','b>=2']\n"
        "[project.optional-dependencies]\nhf=['c']\n"
        "[dependency-groups]\ndev=['d','e','f']\n"
    ),
    "docs/one.md": "# one\n",
    "docs/sub/two.md": "# two\n",
    "tests/test_x.py": "NAMES = ['--repeats', 'GpuSensor']\n",
    "tests/test_y.py": "x = 'perf_dir'\n",
}


def load_script() -> ModuleType:
    """
    Load `scripts/design_metrics.py` as a module.

    :returns: The loaded module.
    :rtype: ModuleType
    """
    sys.path.insert(0, str(SCRIPTS))
    spec = importlib.util.spec_from_file_location("design_metrics", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["design_metrics"] = module
    spec.loader.exec_module(module)
    return module


metrics = load_script()
NUMSTAT = (
    "@@commit\n"
    "10\t2\tsrc/crisol/domain/a.py\n"
    "1\t1\tsrc/crisol/domain/gone.py\n"
    "-\t-\tsrc/crisol/domain/b.py\n"
    "@@commit\n"
    "3\t4\tsrc/crisol/domain/a.py\n"
)


class FakeRunner:
    """
    A scripted git runner that records every call.

    :ivar list calls: The `(command, timeout)` pairs received.
    :ivar dict replies: Joined command to output text.
    :ivar int code: The exit code of every reply.
    """

    def __init__(
        self, replies: dict[str, str] | None = None, code: int = 0
    ) -> None:
        """
        Build the runner.

        :param dict replies: Joined command to output text.
        :param int code: The exit code to return.
        :returns: Nothing.
        :rtype: None
        """
        self.calls: list[tuple[tuple[str, ...], float | None]] = []
        self.replies = replies or {}
        self.code = code

    def __call__(
        self, command: Sequence[str], timeout: float | None
    ) -> object:
        """
        Record the call and answer it.

        :param Sequence[str] command: The command line.
        :param float | None timeout: The cap in seconds.
        :returns: The scripted reply.
        :rtype: object
        """
        self.calls.append((tuple(command), timeout))
        text = self.replies.get(" ".join(command), "")
        return metrics.RunResult(self.code, text)


def make_repo(root: Path) -> Path:
    """
    Write the tiny fake repository.

    :param Path root: An empty folder.
    :returns: The same folder.
    :rtype: Path
    """
    for name, text in FAKE_FILES.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    return root


def make_env(
    root: Path, out: list[str], runner: FakeRunner | None = None
) -> object:
    """
    Build an injected environment over the fake repository.

    :param Path root: The fake repository.
    :param list out: Receives every printed line.
    :param FakeRunner runner: The git runner, or a default one.
    :returns: The environment.
    :rtype: object
    """
    git_log = (
        f"git -C {root} log -200 --numstat --pretty=tformat:@@commit -- src"
    )
    default = FakeRunner(
        {f"git -C {root} rev-parse HEAD": SHA_A + "\n", git_log: NUMSTAT}
    )
    return metrics.Environment(
        runner=runner or default,
        say=out.append,
        now=lambda: NOW,
        root=root,
    )


def find(
    rows: list[dict[str, str]], metric: str, scope: str
) -> dict[str, str]:
    """
    Find one row.

    :param list rows: The rows.
    :param str metric: The metric name.
    :param str scope: The scope.
    :returns: The row.
    :rtype: dict[str, str]
    """
    return next(
        row
        for row in rows
        if row["metric"] == metric and row["scope"] == scope
    )


def measured(tmp_path: Path) -> list[dict[str, str]]:
    """
    Measure the fake repository.

    :param Path tmp_path: A scratch folder.
    :returns: The rows, without stamp columns.
    :rtype: list[dict[str, str]]
    """
    root = make_repo(tmp_path / "repo")
    env = make_env(root, [])
    rows: list[dict[str, str]] = metrics.measure_rows(env, None, None)
    return rows


def write_design_csv(
    path: Path, rows: list[tuple[str, str, str, str]]
) -> None:
    """
    Write a design CSV with `(sha, metric, scope, value)` rows.

    :param Path path: The file.
    :param list rows: The rows to write.
    :returns: Nothing.
    :rtype: None
    """
    metrics.append_rows(
        path,
        [
            {
                "timestamp": NOW,
                "git_sha": sha,
                "metric": metric,
                "scope": scope,
                "value": value,
                "unit": "x",
                "note": "",
            }
            for sha, metric, scope, value in rows
        ],
        metrics.COLUMNS,
    )


def test_size_counts_lines_files_ports_settings_cli_and_deps(
    tmp_path: Path,
) -> None:
    """
    Size rows count what the fake repository holds.

    :param Path tmp_path: A scratch folder.
    :returns: None; a pass means each count equals what was written.
    :rtype: None
    """
    rows = measured(tmp_path)
    ports = "src/crisol/domain/ports.py"
    assert find(rows, "size_lines", ports)["value"] == "13"
    assert find(rows, "size_files", "domain")["value"] == "4"
    assert find(rows, "size_ports", "all")["value"] == "2"
    assert find(rows, "size_settings_keys", "all")["value"] == "2"
    assert find(rows, "size_cli_commands", "all")["value"] == "2"
    assert find(rows, "size_cli_options", "all")["value"] == "1"
    assert find(rows, "size_dependencies", "runtime")["value"] == "2"
    assert find(rows, "size_dependencies", "optional")["value"] == "1"
    assert find(rows, "size_dependencies", "dev")["value"] == "3"
    assert find(rows, "size_doc_pages", "all")["value"] == "2"


def test_churn_counts_commits_and_changed_lines_of_existing_files(
    tmp_path: Path,
) -> None:
    """
    Churn counts one commit per file and skips files that are gone.

    :param Path tmp_path: A scratch folder.
    :returns: None; a pass means the numstat sample gives 2 commits and 19
        changed lines for `a.py`, and no row for the deleted file.
    :rtype: None
    """
    rows = measured(tmp_path)
    path = "src/crisol/domain/a.py"
    assert find(rows, "churn_commits", path)["value"] == "2"
    assert find(rows, "churn_lines", path)["value"] == "19"
    scopes = {r["scope"] for r in rows if r["metric"] == "churn_commits"}
    assert "src/crisol/domain/gone.py" not in scopes


def test_coupling_gives_fan_in_fan_out_and_cycles(tmp_path: Path) -> None:
    """
    Coupling counts distinct internal imports and finds the cycle.

    :param Path tmp_path: A scratch folder.
    :returns: None; a pass means `a` and `b` import each other (one cycle)
        and `c` imports both.
    :rtype: None
    """
    rows = measured(tmp_path)
    a = "src/crisol/domain/a.py"
    c = "src/crisol/application/c.py"
    assert find(rows, "coupling_fan_in", a)["value"] == "2"
    assert find(rows, "coupling_fan_out", c)["value"] == "2"
    assert find(rows, "coupling_cycles", "all")["value"] == "1"


def test_coupling_without_a_cycle_gives_zero(tmp_path: Path) -> None:
    """
    No cycle gives a count of zero.

    :param Path tmp_path: A scratch folder.
    :returns: None; a pass means the cycle count is 0.
    :rtype: None
    """
    root = make_repo(tmp_path / "repo")
    (root / "src/crisol/domain/b.py").write_text("")
    rows = metrics.measure_rows(make_env(root, []), None, None)
    assert find(rows, "coupling_cycles", "all")["value"] == "0"


def test_files_per_change_counts_src_and_tests_files(
    tmp_path: Path,
) -> None:
    """
    A reference name counts the files that mention it, split by folder.

    :param Path tmp_path: A scratch folder.
    :returns: None; a pass means `--repeats` is in one src file and one
        test file, and the notes say so.
    :rtype: None
    """
    rows = measured(tmp_path)
    row = find(rows, "files_per_change", "--repeats")
    assert row["value"] == "2"
    assert row["note"] == "src=1 tests=1"
    assert find(rows, "files_per_change", "perf_dir")["value"] == "2"


def test_mutants_file_gives_survivors_per_module(tmp_path: Path) -> None:
    """
    A `module count` file gives one row per module and a total.

    :param Path tmp_path: A scratch folder.
    :returns: None; a pass means the rows and the total match the file.
    :rtype: None
    """
    root = make_repo(tmp_path / "repo")
    mutants = tmp_path / "mutants.txt"
    mutants.write_text("# note\nsrc/a.py 3\n\nsrc/b.py 4\n")
    rows = metrics.measure_rows(make_env(root, []), mutants, None)
    assert find(rows, "mutation_survivors", "src/a.py")["value"] == "3"
    assert find(rows, "mutation_survivors", "all")["value"] == "7"


def test_mutants_and_coverage_are_skipped_without_their_files(
    tmp_path: Path,
) -> None:
    """
    No `--mutants` and no `--coverage-json` means no rows for them.

    :param Path tmp_path: A scratch folder.
    :returns: None; a pass means neither metric appears and no error.
    :rtype: None
    """
    names = {row["metric"] for row in measured(tmp_path)}
    assert "mutation_survivors" not in names
    assert "coverage_percent" not in names


def test_coverage_json_gives_percent_per_file(tmp_path: Path) -> None:
    """
    A coverage.py JSON file gives one row per file and the total.

    :param Path tmp_path: A scratch folder.
    :returns: None; a pass means the percentages are copied.
    :rtype: None
    """
    root = make_repo(tmp_path / "repo")
    report = tmp_path / "cov.json"
    report.write_text(
        json.dumps(
            {
                "files": {"src/a.py": {"summary": {"percent_covered": 80.5}}},
                "totals": {"percent_covered": 90.25},
            }
        )
    )
    rows = metrics.measure_rows(make_env(root, []), None, report)
    assert find(rows, "coverage_percent", "src/a.py")["value"] == "80.5"
    assert find(rows, "coverage_percent", "all")["value"] == "90.25"


def test_measure_writes_stamped_rows_and_appends(tmp_path: Path) -> None:
    """
    Measure writes the header as schema and never drops earlier rows.

    :param Path tmp_path: A scratch folder.
    :returns: None; a pass means the header is the schema, the sha is the
        full one, the timestamp has an offset, and a second run doubles the
        rows.
    :rtype: None
    """
    root = make_repo(tmp_path / "repo")
    out: list[str] = []
    target = tmp_path / "perf" / "design.csv"
    argv = ["measure", "--csv", str(target)]
    assert metrics.main(argv, make_env(root, out)) == 0
    with target.open(newline="") as handle:
        first = list(csv.DictReader(handle))
    assert first[0]["git_sha"] == SHA_A
    assert datetime.fromisoformat(first[0]["timestamp"]).utcoffset()
    assert tuple(first[0]) == metrics.COLUMNS
    assert f"Wrote {len(first)} rows" in out[-1]
    assert metrics.main(argv, make_env(root, out)) == 0
    with target.open(newline="") as handle:
        assert len(list(csv.DictReader(handle))) == 2 * len(first)


def test_default_csv_follows_the_perf_dir_variable(tmp_path: Path) -> None:
    """
    The file is `design.csv` in `CRISOL_PERF_DIR`, else the default folder.

    :param Path tmp_path: A scratch folder.
    :returns: None; a pass means both names are as documented.
    :rtype: None
    """
    given = {"CRISOL_PERF_DIR": str(tmp_path)}
    assert metrics.default_csv(given) == tmp_path / "design.csv"
    home = Path("~/.local/share/crisol/perf/design.csv").expanduser()
    assert metrics.default_csv({}) == home


def test_compare_marks_better_worse_and_same(tmp_path: Path) -> None:
    """
    Compare prints both values, the ratio and a verdict by metric type.

    :param Path tmp_path: A scratch folder.
    :returns: None; a pass means a lower size is better, lower coverage is
        worse and an equal value is same.
    :rtype: None
    """
    target = tmp_path / "design.csv"
    write_design_csv(
        target,
        [
            (SHA_A, "size_lines", "all", "100"),
            (SHA_B, "size_lines", "all", "80"),
            (SHA_A, "coverage_percent", "all", "90"),
            (SHA_B, "coverage_percent", "all", "45"),
            (SHA_A, "size_files", "all", "7"),
            (SHA_B, "size_files", "all", "7"),
        ],
    )
    out: list[str] = []
    env = make_env(tmp_path, out, FakeRunner())
    argv = ["compare", SHA_A, SHA_B, "--csv", str(target), "--full"]
    assert metrics.main(argv, env) == 0
    text = "\n".join(out)
    assert any(
        "size_lines" in line and "0.80" in line and "better" in line
        for line in out
    ), text
    assert any(
        "coverage_percent" in line and "0.50" in line and "worse" in line
        for line in out
    ), text
    assert any("size_files" in line and "same" in line for line in out), text


def test_compare_resolves_short_shas_and_rejects_unknown_ones(
    tmp_path: Path,
) -> None:
    """
    A short sha is resolved with git; a sha with no rows is an error.

    :param Path tmp_path: A scratch folder.
    :returns: None; a pass means the short sha finds its rows and an
        unknown one returns 1 with a message.
    :rtype: None
    """
    target = tmp_path / "design.csv"
    write_design_csv(
        target,
        [
            (SHA_A, "size_lines", "all", "100"),
            (SHA_B, "size_lines", "all", "80"),
        ],
    )
    replies = {
        f"git -C {tmp_path} rev-parse aaaa": SHA_A + "\n",
        f"git -C {tmp_path} rev-parse bbbb": SHA_B + "\n",
    }
    out: list[str] = []
    env = make_env(tmp_path, out, FakeRunner(replies))
    argv = ["compare", "aaaa", "bbbb", "--csv", str(target)]
    assert metrics.main(argv, env) == 0
    assert any("size_lines" in line for line in out)
    out.clear()
    bad = make_env(tmp_path, out, FakeRunner(code=1))
    argv = ["compare", "cccc", "bbbb", "--csv", str(target)]
    assert metrics.main(argv, bad) == 1
    assert "cccc" in out[-1]


def test_metrics_doc_lists_every_reference_change() -> None:
    """
    The method doc names each reference change the script counts.

    :returns: None; a pass means every name is in the doc.
    :rtype: None
    """
    text = METRICS_DOC.read_text()
    for _kind, name in metrics.REFERENCE_CHANGES:
        assert name in text
