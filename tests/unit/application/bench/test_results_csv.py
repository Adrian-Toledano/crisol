"""Tests for the bench CSV output.

The file is ordered constants, functions, then tests.
"""

import csv
import os
import shutil
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from crisol.application.bench.results_csv import (
    COLUMNS,
    LEGACY_COLUMNS,
    V2_COLUMNS,
    V3_COLUMNS,
    V4_COLUMNS,
    BenchCsvError,
    read_results,
)
from crisol.domain.bench import BenchResult
from crisol.domain.chat import Timings
from tests.unit.csv_support import append_results

NOW = datetime(2026, 12, 13, 12, 0, tzinfo=UTC)
OLD_FIXTURE = Path(__file__).parents[3] / "fixtures" / "bench_old_format.csv"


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
        "peak_vram_mb": "",
        "flags_fingerprint": "abc123",
        "think": "",
        "ctx": "",
        "preset": "",
        "vram_baseline_mb": "",
        "server_build": "",
        "repeats": "1",
        "gen_spread_pct": "",
        "prompt_spread_pct": "",
        "vram_after_case_mb": "5000",
        "wall_ttft_s": "",
        "load_s": "",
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
    assert (*unknown, row["vram_after_case_mb"]) == ("", "", "", "")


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


def test_read_results_round_trips_what_was_written(tmp_path: Path) -> None:
    """
    Rows written by `append_results` read back equal, unknowns as None.

    :param Path tmp_path: Pytest fixture, an empty directory.
    :returns: Nothing. Passes when the lists are equal.
    :rtype: None
    """
    path = tmp_path / "bench.csv"
    unknown = BenchResult(
        "m2", "x", Timings(None, None, None), None, "unknown", NOW
    )
    written = [make_result("a"), unknown]
    append_results(path, written)
    assert list(read_results(path)) == written


def test_read_results_of_a_missing_file_is_empty(tmp_path: Path) -> None:
    """
    No file means no runs yet, not an error.

    :param Path tmp_path: Pytest fixture, an empty directory.
    :returns: Nothing. Passes when the result is empty.
    :rtype: None
    """
    assert read_results(tmp_path / "none.csv") == ()


def test_read_results_names_a_bad_row(tmp_path: Path) -> None:
    """
    A row that cannot be parsed raises `BenchCsvError` naming file and row.

    :param Path tmp_path: Pytest fixture, an empty directory.
    :returns: Nothing. Passes when the message has the path and row number.
    :rtype: None
    """
    path = tmp_path / "bench.csv"
    append_results(path, [make_result()])
    with path.open("a", encoding="utf-8") as handle:
        handle.write("not-a-date,m,c,,,,,fp\n")
    with pytest.raises(BenchCsvError, match=r"bench\.csv: row 3"):
        read_results(path)


def copy_old_file(tmp_path: Path) -> Path:
    """
    Copy the old-format fixture into the test directory.

    :param Path tmp_path: The test directory.
    :returns: The copy.
    :rtype: Path
    """
    path = tmp_path / "bench.csv"
    shutil.copy(OLD_FIXTURE, path)
    return path


def test_the_new_columns_follow_the_old_ones() -> None:
    """
    The old columns keep their names and order; new ones are appended.

    :returns: Nothing. Passes when `COLUMNS` starts with the old header.
    :rtype: None
    """
    assert COLUMNS[: len(LEGACY_COLUMNS)] == LEGACY_COLUMNS
    assert V2_COLUMNS[len(LEGACY_COLUMNS) :] == (
        "think",
        "ctx",
        "preset",
        "vram_baseline_mb",
        "server_build",
    )
    assert V3_COLUMNS[: len(V2_COLUMNS)] == V2_COLUMNS
    assert V3_COLUMNS[len(V2_COLUMNS) :] == (
        "repeats",
        "gen_spread_pct",
        "prompt_spread_pct",
    )
    assert (*V3_COLUMNS, "vram_after_case_mb") == V4_COLUMNS
    assert COLUMNS[: len(V4_COLUMNS)] == V4_COLUMNS
    assert COLUMNS[len(V4_COLUMNS) :] == ("wall_ttft_s", "load_s")


def test_the_new_fields_round_trip(tmp_path: Path) -> None:
    """
    Think, ctx, preset, baseline and build survive a write and a read.

    :param Path tmp_path: Pytest fixture, an empty directory.
    :returns: Nothing. Passes when the lists are equal.
    :rtype: None
    """
    path = tmp_path / "bench.csv"
    timings = Timings(1.0, 2.0, None)
    full = [
        BenchResult(
            "m", "c", timings, 9, "f", NOW, think, 4096, "p", 300, "b1234"
        )
        for think in (True, False, None)
    ]
    append_results(path, full)
    assert list(read_results(path)) == full


def test_an_old_file_is_read_with_unknown_new_fields(
    tmp_path: Path,
) -> None:
    """
    Rows without the new columns read with their defaults.

    :param Path tmp_path: Pytest fixture, an empty directory.
    :returns: Nothing. Passes when old values are kept and new are unknown.
    :rtype: None
    """
    results = read_results(copy_old_file(tmp_path))
    assert [r.case for r in results] == ["short", "long", "short"]
    assert results[0].timings.gen_tps == 41.2
    assert results[0].vram_after_case_mb == 6120
    assert results[2].vram_after_case_mb is None
    unknown = (r.think for r in results)
    assert all(value is None for value in unknown)
    assert {r.preset for r in results} == {""}
    assert {r.ctx for r in results} == {None}


def test_appending_to_an_old_file_migrates_the_header(
    tmp_path: Path,
) -> None:
    """
    The header gets the new columns and old rows keep their values.

    :param Path tmp_path: Pytest fixture, an empty directory.
    :returns: Nothing. Passes when old rows are intact, padded, then new.
    :rtype: None
    """
    path = copy_old_file(tmp_path)
    old_lines = OLD_FIXTURE.read_text(encoding="utf-8").splitlines()
    append_results(path, [make_result("fresh")])
    lines = path.read_text(encoding="utf-8").splitlines()
    assert lines[0] == ",".join(COLUMNS)
    padding = "," * (len(COLUMNS) - len(LEGACY_COLUMNS))
    assert lines[1:4] == [line + padding for line in old_lines[1:]]
    assert [row["case"] for row in read_rows(path)] == [
        "short",
        "long",
        "short",
        "fresh",
    ]


def test_a_migrated_file_is_not_migrated_again(tmp_path: Path) -> None:
    """
    A second append only adds a row.

    :param Path tmp_path: Pytest fixture, an empty directory.
    :returns: Nothing. Passes when there is one header and five rows.
    :rtype: None
    """
    path = copy_old_file(tmp_path)
    append_results(path, [make_result("a")])
    append_results(path, [make_result("b")])
    assert len(path.read_text(encoding="utf-8").splitlines()) == 6


def test_a_failed_migration_leaves_the_old_file_untouched(
    tmp_path: Path,
) -> None:
    """
    If the rewrite raises, the file is byte-identical and nothing is added.

    :param Path tmp_path: Pytest fixture, an empty directory.
    :returns: Nothing. Passes when the bytes are the same and the error
        propagates.
    :rtype: None
    """
    path = copy_old_file(tmp_path)
    before = path.read_bytes()

    def fail(*_: object) -> bool:
        raise OSError("disk full")

    with pytest.raises(OSError, match="disk full"):
        append_results(path, [make_result()], rewrite=fail)
    assert path.read_bytes() == before


def test_a_migration_keeps_the_file_mode(tmp_path: Path) -> None:
    """
    The rewritten file has the permission bits the old one had.

    :param Path tmp_path: Pytest fixture, an empty directory.
    :returns: Nothing. Passes when a 0600 file is still 0600 after the
        header migration.
    :rtype: None
    """
    path = copy_old_file(tmp_path)
    path.chmod(0o600)
    append_results(path, [make_result()])
    assert path.stat().st_mode & 0o777 == 0o600
    assert path.read_text(encoding="utf-8").startswith(",".join(COLUMNS))


def test_a_failed_replace_leaves_no_temp_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    If the final replace fails, the error propagates, the old file is
    unchanged and no `.bench.*` temp file stays beside it.

    :param Path tmp_path: Pytest fixture, an empty directory.
    :param pytest.MonkeyPatch monkeypatch: Pytest fixture.
    :returns: Nothing. Passes when only the CSV is in the folder.
    :rtype: None
    """
    path = copy_old_file(tmp_path)
    before = path.read_bytes()

    def broken(*_: object) -> Path:
        raise OSError("replace failed")

    monkeypatch.setattr(Path, "replace", broken)
    with pytest.raises(OSError, match="replace failed"):
        append_results(path, [make_result()])
    assert path.read_bytes() == before
    assert list(tmp_path.glob(".bench.*")) == []


def test_an_unknown_header_is_refused(tmp_path: Path) -> None:
    """
    A file with another header is not changed or appended to.

    :param Path tmp_path: Pytest fixture, an empty directory.
    :returns: Nothing. Passes when `BenchCsvError` is raised and the file
        is unchanged.
    :rtype: None
    """
    path = tmp_path / "bench.csv"
    path.write_text("a,b\n1,2\n", encoding="utf-8")
    with pytest.raises(BenchCsvError, match=r"bench\.csv"):
        append_results(path, [make_result()])
    assert path.read_text(encoding="utf-8") == "a,b\n1,2\n"


def test_the_repeat_fields_round_trip(tmp_path: Path) -> None:
    """
    Repeats and both spreads survive a write and a read, also when unknown.

    :param Path tmp_path: Pytest fixture, an empty directory.
    :returns: Nothing. Passes when the lists are equal.
    :rtype: None
    """
    path = tmp_path / "bench.csv"
    timings = Timings(1.0, 2.0, None)
    spread = BenchResult(
        "m",
        "c",
        timings,
        9,
        "f",
        NOW,
        repeats=3,
        gen_spread_pct=1.25,
        prompt_spread_pct=0.5,
    )
    single = BenchResult("m", "c", timings, 9, "f", NOW)
    append_results(path, [spread, single])
    assert list(read_results(path)) == [spread, single]


def test_a_thirteen_column_file_is_migrated_too(tmp_path: Path) -> None:
    """
    A file with the unreleased 13-column header gets the three new columns,
    its rows keep their values and read as one repeat.

    :param Path tmp_path: Pytest fixture, an empty directory.
    :returns: Nothing. Passes when the header is current and rows padded.
    :rtype: None
    """
    path = tmp_path / "bench.csv"
    row = "2026-12-13T12:00:00+00:00,m,c,1.0,2.0,0.5,9,f,,,,,"
    path.write_text(
        ",".join(V2_COLUMNS) + "\r\n" + row + "\r\n", encoding="utf-8"
    )
    append_results(path, [make_result("fresh")])
    lines = path.read_text(encoding="utf-8").splitlines()
    assert lines[0] == ",".join(COLUMNS)
    assert lines[1] == row + ",,,,,,"
    assert [r.repeats for r in read_results(path)] == [1, 1]


def test_the_legacy_column_is_read_into_the_after_case_field(
    tmp_path: Path,
) -> None:
    """
    An old row has its VRAM only under the legacy name, and it still reads.

    :param Path tmp_path: Pytest fixture, an empty directory.
    :returns: Nothing. Passes when the old and the new row both read 6120
        and 5000.
    :rtype: None
    """
    path = copy_old_file(tmp_path)
    append_results(path, [make_result("fresh")])
    values = [r.vram_after_case_mb for r in read_results(path)]
    assert values == [6120, 6480, None, 5000]


def test_new_rows_leave_the_legacy_column_empty(tmp_path: Path) -> None:
    """
    The reading is written once, under its new name only.

    :param Path tmp_path: Pytest fixture, an empty directory.
    :returns: Nothing. Passes when the legacy cell is empty and the new
        one holds the value.
    :rtype: None
    """
    path = tmp_path / "bench.csv"
    append_results(path, [make_result()])
    row = read_rows(path)[0]
    assert (row["peak_vram_mb"], row["vram_after_case_mb"]) == ("", "5000")


def test_a_sixteen_column_file_is_migrated_too(tmp_path: Path) -> None:
    """
    A file with the 16-column header gets the new column, keeps its
    legacy VRAM value, and reads it into the new field.

    :param Path tmp_path: Pytest fixture, an empty directory.
    :returns: Nothing. Passes when the header is current and values read.
    :rtype: None
    """
    path = tmp_path / "bench.csv"
    row = "2026-12-13T12:00:00+00:00,m,c,1.0,2.0,0.5,9,f,,,,,,2,1.5,0.5"
    path.write_text(
        ",".join(V3_COLUMNS) + "\r\n" + row + "\r\n", encoding="utf-8"
    )
    append_results(path, [make_result("fresh")])
    lines = path.read_text(encoding="utf-8").splitlines()
    assert lines[0] == ",".join(COLUMNS)
    assert lines[1] == row + ",,,"
    assert [r.vram_after_case_mb for r in read_results(path)] == [9, 5000]


def test_the_wall_time_fields_round_trip(tmp_path: Path) -> None:
    """
    Wall time to first token and load time survive a write and a read, also
    when unknown, and are written as plain seconds.

    :param Path tmp_path: Pytest fixture, an empty directory.
    :returns: Nothing. Passes when the lists and the cells are as expected.
    :rtype: None
    """
    path = tmp_path / "bench.csv"
    timings = Timings(1.0, 2.0, None)
    timed = BenchResult(
        "m", "c", timings, 9, "f", NOW, wall_ttft_s=0.75, load_s=4.5
    )
    plain = BenchResult("m", "c", timings, 9, "f", NOW)
    append_results(path, [timed, plain])
    assert list(read_results(path)) == [timed, plain]
    rows = read_rows(path)
    assert (rows[0]["wall_ttft_s"], rows[0]["load_s"]) == ("0.75", "4.5")
    assert (rows[1]["wall_ttft_s"], rows[1]["load_s"]) == ("", "")


def test_a_seventeen_column_file_is_migrated_too(tmp_path: Path) -> None:
    """
    A file with the 17-column header gets the two new columns, keeps its
    rows, and reads them with unknown wall times.

    :param Path tmp_path: Pytest fixture, an empty directory.
    :returns: Nothing. Passes when the header is current and the old row
        has unknown wall times.
    :rtype: None
    """
    path = tmp_path / "bench.csv"
    row = "2026-12-13T12:00:00+00:00,m,c,1.0,2.0,0.5,,f,,,,,,2,1.5,0.5,9"
    path.write_text(
        ",".join(V4_COLUMNS) + "\r\n" + row + "\r\n", encoding="utf-8"
    )
    append_results(path, [make_result("fresh")])
    lines = path.read_text(encoding="utf-8").splitlines()
    assert lines[0] == ",".join(COLUMNS)
    assert lines[1] == row + ",,"
    old = read_results(path)[0]
    assert (old.wall_ttft_s, old.load_s) == (None, None)


def full_row(**changes: str) -> dict[str, str]:
    """
    Build the cells of one current-format row, with some replaced.

    :param str changes: Column names and the text to put in them.
    :returns: The cells by column name.
    :rtype: dict[str, str]
    """
    row = dict.fromkeys(COLUMNS, "")
    row.update(
        at=NOW.isoformat(),
        model="m1",
        case="short",
        flags_fingerprint="abc",
        repeats="1",
    )
    row.update(changes)
    return row


def write_rows(path: Path, rows: list[dict[str, str]]) -> None:
    """
    Write rows as a CSV with the current header.

    :param Path path: The file.
    :param list[dict[str, str]] rows: The rows.
    :returns: Nothing.
    :rtype: None
    """
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(rows)


def test_the_new_vram_column_wins_over_the_legacy_one(tmp_path: Path) -> None:
    """
    When both VRAM columns are filled and differ, the new one is read; the
    legacy one is used only when the new one is empty.

    :param Path tmp_path: Pytest fixture, an empty directory.
    :returns: Nothing. Passes when the values are 111 and 222.
    :rtype: None
    """
    path = tmp_path / "bench.csv"
    both = full_row(vram_after_case_mb="111", peak_vram_mb="999")
    legacy = full_row(case="long", peak_vram_mb="222")
    write_rows(path, [both, legacy])
    results = read_results(path)
    assert [r.vram_after_case_mb for r in results] == [111, 222]


def test_think_reads_true_and_false_and_refuses_anything_else(
    tmp_path: Path,
) -> None:
    """
    The think cell is exactly `true`, `false` or empty; another word is an
    error that names the file and the row.

    :param Path tmp_path: Pytest fixture, an empty directory.
    :returns: Nothing. Passes when the three good values read back and
        `maybe` raises `BenchCsvError` naming row 3.
    :rtype: None
    """
    path = tmp_path / "bench.csv"
    good = [full_row(think=text) for text in ("true", "false", "")]
    write_rows(path, good)
    assert [r.think for r in read_results(path)] == [True, False, None]
    write_rows(path, [full_row(), full_row(think="maybe")])
    with pytest.raises(BenchCsvError, match=r"bench\.csv: row 3: .*maybe"):
        read_results(path)
    write_rows(path, [full_row(think="True")])
    with pytest.raises(BenchCsvError, match="row 2"):
        read_results(path)


def test_a_migration_syncs_the_new_file_to_disk(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    The shared writer flushes the rewritten file with `fsync` before the
    replace, so a crash cannot leave a half-written CSV.

    :param Path tmp_path: Pytest fixture, an empty directory.
    :param pytest.MonkeyPatch monkeypatch: Pytest fixture.
    :returns: Nothing. Passes when `os.fsync` was called during a
        migration.
    :rtype: None
    """
    calls: list[int] = []
    real = os.fsync

    def spy(descriptor: int) -> None:
        calls.append(descriptor)
        real(descriptor)

    monkeypatch.setattr(os, "fsync", spy)
    append_results(copy_old_file(tmp_path), [make_result()])
    assert calls
