"""Tests for saving, reading, comparing and documenting perf rows.

Every file lives under `tmp_path`; the clock and the facts are fixed. The
file is ordered constants, functions, then tests.
"""

from dataclasses import replace
from pathlib import Path

import pytest

from crisol.application.perf.perf_csv import PerfRow, read_rows
from crisol.application.perf.perf_parts import PerfError, PerfParts
from crisol.application.perf.perf_store import (
    compare_summaries,
    describe_machine,
    read_summaries,
    save_summary,
    write_baseline_doc,
)
from crisol.domain.hardware import GpuInfo, HardwareProfile
from crisol.domain.perf import PerfSummary
from crisol.infrastructure.fakes import FakeHardware
from tests.unit.application.perf.perf_support import NOW, make_rig


def summary(probe: str, median: float, group: str = "cli") -> PerfSummary:
    """
    Build a one-run summary.

    :param str probe: The probe name.
    :param float median: The only time, in seconds.
    :param str group: The group.
    :returns: The summary.
    :rtype: PerfSummary
    """
    return PerfSummary(probe, group, 1, 0, median, median, median)


def ranged(probe: str, low: float, high: float) -> PerfSummary:
    """
    Build a three-run summary with a range.

    :param str probe: The probe name.
    :param float low: The fastest run in seconds.
    :param float high: The slowest run in seconds.
    :returns: The summary, its median in the middle.
    :rtype: PerfSummary
    """
    middle = (low + high) / 2
    return PerfSummary(probe, "cli", 3, 0, low, middle, high)


def with_sha(parts: PerfParts, sha: str) -> PerfParts:
    """
    Copy the parts with another commit in the facts.

    :param PerfParts parts: The parts.
    :param str sha: The git sha to record.
    :returns: The new parts.
    :rtype: PerfParts
    """
    return replace(parts, facts=replace(parts.facts, git_sha=lambda: sha))


def test_a_saved_summary_carries_the_facts_of_the_run(
    tmp_path: Path,
) -> None:
    """
    :param Path tmp_path: A scratch folder.
    :returns: None. A pass means the row has the time, the commit, the
        version, the machine and the llama-swap build of the parts.
    :rtype: None
    """
    parts = make_rig(tmp_path).parts
    save_summary(parts, summary("cli.help", 0.5))
    (row,) = read_rows(parts.files.perf_csv)
    assert row.timestamp == NOW
    assert row.git_sha == "abc1234"
    assert row.crisol_version == "0.0.1"
    assert row.machine == "test machine"
    assert row.llama_swap_build == "v1-test"
    assert row.summary.median_s == 0.5


def test_a_dirty_tree_is_said_in_the_note(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A scratch folder.
    :returns: None. A pass means a row measured with uncommitted changes
        says so in its note, and a clean tree leaves the note alone.
    :rtype: None
    """
    parts = make_rig(tmp_path).parts
    dirty = replace(parts, facts=replace(parts.facts, dirty=lambda: True))
    save_summary(dirty, summary("cli.help", 1.0))
    save_summary(parts, summary("cli.version", 1.0))
    notes = {
        r.summary.probe: r.summary.note
        for r in read_rows(parts.files.perf_csv)
    }
    assert "uncommitted changes" in notes["cli.help"]
    assert notes["cli.version"] == ""


def test_the_baseline_doc_needs_a_source_checkout(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A scratch folder.
    :returns: None. A pass means with no place for the document (the
        package is not run from a checkout) the command refuses with a
        message and writes nothing.
    :rtype: None
    """
    parts = make_rig(tmp_path).parts
    save_summary(parts, summary("cli.help", 1.0))
    nowhere = replace(parts, files=replace(parts.files, baseline_doc=None))
    with pytest.raises(PerfError, match="source checkout"):
        write_baseline_doc(nowhere)


def test_saving_appends_and_keeps_earlier_rows(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A scratch folder.
    :returns: None. A pass means two saves leave two rows in order.
    :rtype: None
    """
    parts = make_rig(tmp_path).parts
    save_summary(parts, summary("cli.help", 0.5))
    save_summary(parts, summary("cli.version", 0.4))
    names = [row.summary.probe for row in read_rows(parts.files.perf_csv)]
    assert names == ["cli.help", "cli.version"]


def test_reading_without_a_sha_gives_the_latest_row_of_each_probe(
    tmp_path: Path,
) -> None:
    """
    :param Path tmp_path: A scratch folder.
    :returns: None. A pass means each probe shows its last row, even when
        that row was written by another commit than the last row of the
        file, and a repeated probe shows only its last row.
    :rtype: None
    """
    parts = make_rig(tmp_path).parts
    save_summary(with_sha(parts, "old1111"), summary("cli.help", 9.0))
    save_summary(with_sha(parts, "old1111"), summary("cli.version", 5.0))
    save_summary(with_sha(parts, "new2222"), summary("cli.help", 1.0))
    save_summary(with_sha(parts, "new2222"), summary("cli.help", 2.0))
    found = read_summaries(parts, None)
    assert {(s.probe, s.median_s) for s in found} == {
        ("cli.help", 2.0),
        ("cli.version", 5.0),
    }


def test_reading_with_a_sha_matches_its_start(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A scratch folder.
    :returns: None. A pass means a short sha picks that commit's rows.
    :rtype: None
    """
    parts = make_rig(tmp_path).parts
    save_summary(with_sha(parts, "old1111"), summary("cli.help", 9.0))
    save_summary(with_sha(parts, "new2222"), summary("cli.help", 1.0))
    assert read_summaries(parts, "old")[0].median_s == 9.0


def test_reading_a_file_that_does_not_exist_gives_nothing(
    tmp_path: Path,
) -> None:
    """
    :param Path tmp_path: A scratch folder.
    :returns: None. A pass means no file gives no rows, not an error.
    :rtype: None
    """
    assert read_summaries(make_rig(tmp_path).parts, None) == ()


def test_compare_marks_a_change_only_when_ranges_do_not_overlap(
    tmp_path: Path,
) -> None:
    """
    :param Path tmp_path: A scratch folder.
    :returns: None. A pass means 0.5 s against 2.0 s is a change and a
        probe measured only once is named, through the parts' files.
    :rtype: None
    """
    parts = make_rig(tmp_path).parts
    save_summary(with_sha(parts, "aaa1"), ranged("cli.help", 0.4, 0.6))
    save_summary(with_sha(parts, "bbb2"), ranged("cli.help", 1.8, 2.2))
    save_summary(with_sha(parts, "bbb2"), summary("cli.version", 2.0))
    found = {
        c.probe: c.verdict for c in compare_summaries(parts, "aaa", "bbb")
    }
    assert found["cli.help"] == "B above A"
    assert found["cli.version"] == "only in B"


def test_the_baseline_doc_is_written_for_the_latest_run(
    tmp_path: Path,
) -> None:
    """
    :param Path tmp_path: A scratch folder.
    :returns: None. A pass means the file is created with its folder and
        holds the commit and the machine.
    :rtype: None
    """
    parts = make_rig(tmp_path).parts
    save_summary(parts, summary("cli.help", 0.5))
    path = write_baseline_doc(parts)
    assert path == parts.files.baseline_doc
    text = path.read_text(encoding="utf-8")
    assert "abc1234" in text
    assert "test machine" in text


def test_the_baseline_doc_names_the_commit_of_its_rows(
    tmp_path: Path,
) -> None:
    """
    :param Path tmp_path: A scratch folder.
    :returns: None. A pass means the commit in the document is the whole
        sha stored in the rows, and rows of another commit are left out.
    :rtype: None
    """
    parts = make_rig(tmp_path).parts
    save_summary(with_sha(parts, "old1111aaaa"), summary("cli.help", 9.0))
    save_summary(with_sha(parts, "new2222bbbb"), summary("cli.help", 1.0))
    text = write_baseline_doc(parts).read_text(encoding="utf-8")
    assert "- Commit: new2222bbbb" in text
    assert "old1111aaaa" not in text
    assert "1.000" in text
    assert "9.000" not in text


def test_the_baseline_doc_needs_rows(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A scratch folder.
    :returns: None. A pass means no rows is an error that says to run
        first, and no file is written.
    :rtype: None
    """
    parts = make_rig(tmp_path).parts
    with pytest.raises(PerfError, match="perf run"):
        write_baseline_doc(parts)
    assert not (tmp_path / "docs" / "perf-baseline.md").exists()


def test_the_machine_text_lists_cpu_ram_gpu_and_driver() -> None:
    """
    :returns: None. A pass means every known fact is in the text and an
        unknown one (no cpu name) is left out.
    :rtype: None
    """
    gpu = GpuInfo(0, "Test GPU", 8188, 400, "999.1", ())
    hardware = FakeHardware(HardwareProfile((gpu,), 16000))
    text = describe_machine("Test CPU", hardware)
    assert "Test CPU" in text
    assert "16000 MiB RAM" in text
    assert "Test GPU" in text
    assert "driver 999.1" in text
    assert "CPU" not in describe_machine("", hardware).replace("GPU", "")


def test_the_machine_text_without_a_gpu_says_so() -> None:
    """
    :returns: None. A pass means a machine with no GPU still describes
        its cpu and ram, and says no GPU.
    :rtype: None
    """
    text = describe_machine("Test CPU", FakeHardware(HardwareProfile((), 0)))
    assert "Test CPU" in text
    assert "no GPU" in text
    assert "RAM" not in text


def test_rows_of_the_file_are_perf_rows(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A scratch folder.
    :returns: None. A pass means what was saved reads back as `PerfRow`.
    :rtype: None
    """
    parts = make_rig(tmp_path).parts
    save_summary(parts, summary("cli.help", 0.5))
    assert isinstance(read_rows(parts.files.perf_csv)[0], PerfRow)
