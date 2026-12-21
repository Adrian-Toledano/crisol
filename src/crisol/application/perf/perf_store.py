"""Save, read, compare and document the rows of `perf.csv`.

The file path, the facts of a row and the atomic write come from
`PerfParts`. Errors of the CSV (`PerfCsvError`, `OSError`) pass through;
the command wrapper turns them into a message.

The file is ordered constants, then functions.
"""

from dataclasses import replace
from pathlib import Path

from crisol.application.perf.commit_rows import rows_of_commit
from crisol.application.perf.compare import Comparison, compare_commits
from crisol.application.perf.perf_csv import PerfRow, append_rows, read_rows
from crisol.application.perf.perf_parts import PerfError, PerfParts
from crisol.application.perf.report import latest_rows, render_baseline_doc
from crisol.domain.perf import PerfSummary
from crisol.domain.ports import HardwareDetector

NOTHING_MEASURED = "nothing measured yet: run `crisol perf run` first"
NO_SHA = "the latest run has no git sha, so no baseline can be named"
NO_CHECKOUT = (
    "the baseline document can only be written when Crisol runs from a "
    "source checkout; run it from the repository's environment"
)
DIRTY_NOTE = "uncommitted changes in the working tree"
NO_GPU = "no GPU"
SEPARATOR = "; "


def save_summary(parts: PerfParts, summary: PerfSummary) -> None:
    """
    Append one probe's row to `perf.csv`, with the facts of the run.

    :param PerfParts parts: The adapters and files.
    :param PerfSummary summary: The result of the probe.
    :returns: Nothing.
    :rtype: None
    :raises PerfCsvError: If the file's header is not a known one.
    :raises OSError: If the file cannot be written.
    """
    facts = parts.facts
    row = PerfRow(
        summary=with_dirty_note(summary, facts.dirty()),
        timestamp=facts.now(),
        git_sha=facts.git_sha(),
        crisol_version=facts.version,
        machine=facts.machine(),
        llama_swap_build=facts.llama_swap_build(),
    )
    append_rows(parts.files.perf_csv, [row], parts.files.write_file)


def with_dirty_note(summary: PerfSummary, dirty: bool) -> PerfSummary:
    """
    Add the dirty-tree warning to the note of a summary.

    :param PerfSummary summary: The result of the probe.
    :param bool dirty: True when the working tree has uncommitted changes.
    :returns: The same summary, or a copy whose note ends with the
        warning.
    :rtype: PerfSummary
    """
    if not dirty:
        return summary
    note = f"{summary.note}; {DIRTY_NOTE}" if summary.note else DIRTY_NOTE
    return replace(summary, note=note)


def read_summaries(
    parts: PerfParts, sha: str | None
) -> tuple[PerfSummary, ...]:
    """
    Read the summaries of one commit, the last row of each probe.

    :param PerfParts parts: The adapters and files.
    :param str | None sha: The commit, whole or its start, or None for
        the last row of each probe whatever its commit.
    :returns: The summaries; empty when the file does not exist or holds
        no row of that commit.
    :rtype: tuple[PerfSummary, ...]
    :raises PerfCsvError: If the file cannot be read.
    :raises OSError: If the file exists and cannot be read.
    """
    rows = read_rows(parts.files.perf_csv)
    chosen = rows_of_run(rows, sha)
    return tuple(item.summary for item in latest_rows(chosen).values())


def rows_of_run(rows: tuple[PerfRow, ...], sha: str | None) -> list[PerfRow]:
    """
    Keep the rows of one commit, or all of them.

    :param tuple[PerfRow, ...] rows: Every row of the file.
    :param str | None sha: The commit, whole or its start, or None to
        keep every row (a later step shows the last row of each probe).
    :returns: The rows of the commit.
    :rtype: list[PerfRow]
    """
    if sha is None:
        return list(rows)
    return rows_of_commit(rows, sha)


def compare_summaries(
    parts: PerfParts, sha_a: str, sha_b: str
) -> tuple[Comparison, ...]:
    """
    Compare two commits' rows.

    :param PerfParts parts: The adapters and files.
    :param str sha_a: The first commit, whole or its start.
    :param str sha_b: The second commit, whole or its start.
    :returns: One comparison per probe found in either commit.
    :rtype: tuple[Comparison, ...]
    :raises PerfCsvError: If the file cannot be read.
    :raises OSError: If the file exists and cannot be read.
    """
    rows = read_rows(parts.files.perf_csv)
    return compare_commits(rows, sha_a, sha_b)


def write_baseline_doc(parts: PerfParts) -> Path:
    """
    Write `docs/perf-baseline.md` for the commit of the latest run.

    :param PerfParts parts: The adapters and files.
    :returns: The path written.
    :rtype: Path
    :raises PerfError: If there are no rows, the latest has no sha or
        Crisol does not run from a source checkout.
    :raises PerfCsvError: If the file cannot be read.
    :raises OSError: If a file cannot be read or written.
    """
    rows = read_rows(parts.files.perf_csv)
    if not rows:
        raise PerfError(NOTHING_MEASURED)
    sha = rows[-1].git_sha
    if not sha:
        raise PerfError(NO_SHA)
    target = parts.files.baseline_doc
    if target is None:
        raise PerfError(NO_CHECKOUT)
    target.parent.mkdir(parents=True, exist_ok=True)
    parts.files.write_file(target, render_baseline_doc(rows, sha))
    return target


def describe_machine(cpu: str, hardware: HardwareDetector) -> str:
    """
    Describe the machine in one text: cpu, ram, gpu and driver.

    :param str cpu: The processor name, empty when unknown.
    :param HardwareDetector hardware: Reads the GPU and the RAM.
    :returns: The facts joined by `; `; a fact that is unknown is left
        out, and a machine with no GPU says so.
    :rtype: str
    """
    profile = hardware.detect()
    facts = [cpu] if cpu else []
    if profile.ram_total_mb:
        facts.append(f"{profile.ram_total_mb} MiB RAM")
    if not profile.gpus:
        facts.append(NO_GPU)
        return SEPARATOR.join(facts)
    gpu = profile.gpus[0]
    facts.append(f"{gpu.name}, {gpu.vram_total_mb} MiB")
    if gpu.driver:
        facts.append(f"driver {gpu.driver}")
    return SEPARATOR.join(facts)
