"""Tests for the bench CSV output.

The file is ordered constants, functions, then tests.
"""

import csv
from datetime import UTC, datetime, timedelta
from pathlib import Path

from crisol.application.bench.results_csv import COLUMNS, append_results
from crisol.domain.bench import BenchResult
from crisol.domain.chat import Timings

NOW = datetime(2026, 12, 13, 12, 0, tzinfo=UTC)


def make_result(case: str = "short", vram: int | None = 5000) -> BenchResult:
    """
    Build a result with all timings known.

    :param str case: The case name.
    :param int | None vram: The VRAM reading.
    :returns: The result.
    :rtype: BenchResult
    """
    timings = Timings(100.5, 20.25, timedelta(milliseconds=250))
    return BenchResult("m1", case, timings, vram, "abc123", NOW)


def read_rows(path: Path) -> list[dict[str, str]]:
    """
    Read the CSV back as dictionaries.

    :param Path path: The file.
    :returns: One dictionary per data row.
    :rtype: list[dict[str, str]]
    """
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def test_a_new_file_gets_a_header_and_the_rows(tmp_path: Path) -> None:
    """
    The first write creates the file with the header and one row per result.

    :param Path tmp_path: Pytest fixture, an empty directory.
    :returns: Nothing. Passes when the header and rows are as expected.
    :rtype: None
    """
    path = tmp_path / "bench.csv"
    append_results(path, [make_result("a"), make_result("b")])
    first_line = path.read_text(encoding="utf-8").splitlines()[0]
    assert first_line.split(",") == list(COLUMNS)
    assert [row["case"] for row in read_rows(path)] == ["a", "b"]


def test_a_second_write_appends_without_a_second_header(
    tmp_path: Path,
) -> None:
    """
    Later runs add rows and keep the earlier ones.

    :param Path tmp_path: Pytest fixture, an empty directory.
    :returns: Nothing. Passes when there is one header and all rows.
    :rtype: None
    """
    path = tmp_path / "bench.csv"
    append_results(path, [make_result("a")])
    append_results(path, [make_result("b")])
    lines = path.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 3
    assert [row["case"] for row in read_rows(path)] == ["a", "b"]


def test_the_parent_directory_is_created(tmp_path: Path) -> None:
    """
    A missing directory is made, as for the default data folder.

    :param Path tmp_path: Pytest fixture, an empty directory.
    :returns: Nothing. Passes when the file exists.
    :rtype: None
    """
    path = tmp_path / "a" / "b" / "bench.csv"
    append_results(path, [make_result()])
    assert path.is_file()


def test_values_are_written_in_plain_units(tmp_path: Path) -> None:
    """
    Speeds in tok/s, ttft in seconds, VRAM in MiB, time in ISO 8601.

    :param Path tmp_path: Pytest fixture, an empty directory.
    :returns: Nothing. Passes when each cell holds the expected text.
    :rtype: None
    """
    path = tmp_path / "bench.csv"
    append_results(path, [make_result()])
    assert read_rows(path)[0] == {
        "at": "2026-12-13T12:00:00+00:00",
        "model": "m1",
        "case": "short",
        "prompt_tps": "100.5",
        "gen_tps": "20.25",
        "ttft_s": "0.25",
        "peak_vram_mb": "5000",
        "flags_fingerprint": "abc123",
    }


def test_unknown_values_are_empty_cells(tmp_path: Path) -> None:
    """
    None becomes an empty cell, not the text "None".

    :param Path tmp_path: Pytest fixture, an empty directory.
    :returns: Nothing. Passes when the unknown cells are empty strings.
    :rtype: None
    """
    path = tmp_path / "bench.csv"
    empty = BenchResult("m1", "c", Timings(None, None, None), None, "f", NOW)
    append_results(path, [empty])
    row = read_rows(path)[0]
    unknown = (row["prompt_tps"], row["gen_tps"], row["ttft_s"])
    assert (*unknown, row["peak_vram_mb"]) == ("", "", "", "")


def test_an_existing_empty_file_gets_the_header(tmp_path: Path) -> None:
    """
    A zero-byte file counts as new.

    :param Path tmp_path: Pytest fixture, an empty directory.
    :returns: Nothing. Passes when the header is written once.
    :rtype: None
    """
    path = tmp_path / "bench.csv"
    path.write_text("")
    append_results(path, [make_result()])
    assert path.read_text(encoding="utf-8").startswith(",".join(COLUMNS))
