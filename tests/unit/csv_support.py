"""Test helper: append bench rows the way the container wires it.

The file is ordered functions only.
"""

from collections.abc import Callable, Sequence
from pathlib import Path

from crisol.application.bench.results_csv import append_results as append_with
from crisol.domain.bench import BenchResult
from crisol.infrastructure.files.atomic_write import write_if_changed


def append_results(
    path: Path,
    results: Sequence[BenchResult],
    rewrite: Callable[[Path, str], object] = write_if_changed,
) -> None:
    """
    Append rows with the shared atomic writer, as the container wires it.

    :param Path path: The CSV file.
    :param Sequence[BenchResult] results: The rows.
    :param Callable[[Path, str], object] rewrite: The migration writer.
    :returns: Nothing.
    :rtype: None
    """
    append_with(path, results, rewrite)
