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
    DIRTY_NOTE,
    NO_SHA,
    compare_summaries,
    describe_machine,
    read_summaries,
    save_summary,
    with_dirty_note,
    write_baseline_doc,
)
from crisol.domain.hardware import GpuInfo, HardwareProfile
from crisol.domain.perf import PerfSummary
from crisol.infrastructure.fakes import FakeHardware
from crisol.infrastructure.files.atomic_write import write_if_changed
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


def test_the_baseline_doc_creates_a_nested_folder(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A scratch folder.
    :returns: None. A pass means a document whose folder and its parent
        do not exist yet is written, so every missing level is made.
    :rtype: None
    """
    parts = make_rig(tmp_path).parts
    save_summary(parts, summary("cli.help", 0.5))
    nested = tmp_path / "one" / "two" / "perf-baseline.md"
    moved = replace(parts, files=replace(parts.files, baseline_doc=nested))
    assert write_baseline_doc(moved) == nested
    assert nested.is_file()


def test_the_baseline_doc_is_written_over_an_existing_folder(
    tmp_path: Path,
) -> None:
    """
    :param Path tmp_path: A scratch folder.
    :returns: None. A pass means a folder that already exists is no
        error, and a second write replaces the first.
    :rtype: None
    """
    parts = make_rig(tmp_path).parts
    save_summary(parts, summary("cli.help", 0.5))
    (tmp_path / "docs").mkdir()
    write_baseline_doc(parts)
    assert write_baseline_doc(parts).is_file()


def test_a_latest_row_without_a_sha_names_the_reason(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A scratch folder.
    :returns: None. A pass means a latest row with no commit refuses with
        a message about the git sha, as text.
    :rtype: None
    """
    parts = make_rig(tmp_path).parts
    save_summary(with_sha(parts, ""), summary("cli.help", 0.5))
    with pytest.raises(PerfError) as caught:
        write_baseline_doc(parts)
    assert str(caught.value) == NO_SHA


def test_the_dirty_note_follows_an_existing_note() -> None:
    """
    :returns: None. A pass means a note is kept and the warning is added
        after `; `, and with no note the warning stands alone.
    :rtype: None
    """
    noted = replace(summary("cli.help", 1.0), note="slow disk")
    assert with_dirty_note(noted, True).note == f"slow disk; {DIRTY_NOTE}"
    assert with_dirty_note(summary("cli.help", 1.0), True).note == DIRTY_NOTE
    assert with_dirty_note(noted, False) is noted


def test_saving_upgrades_an_older_header_with_the_parts_writer(
    tmp_path: Path,
) -> None:
    """
    :param Path tmp_path: A scratch folder.
    :returns: None. A pass means the atomic writer of the parts, not a
        default one, rewrites a file that has an older header.
    :rtype: None
    """
    parts = make_rig(tmp_path).parts
    written: list[Path] = []

    def record(target: Path, text: str) -> bool:
        written.append(target)
        return write_if_changed(target, text)

    recording = replace(parts, files=replace(parts.files, write_file=record))
    parts.files.perf_csv.parent.mkdir(parents=True)
    parts.files.perf_csv.write_text("timestamp,git_sha\r\n")
    save_summary(recording, summary("cli.help", 0.5))
    assert written == [parts.files.perf_csv]


def test_the_machine_text_has_the_cpu_only_when_it_is_known() -> None:
    """
    :returns: None. A pass means the text without a cpu name starts with
        the RAM, with no empty fact before it.
    :rtype: None
    """
    hardware = FakeHardware(HardwareProfile((), 16000))
    assert describe_machine("", hardware) == "16000 MiB RAM; no GPU"


def test_reading_with_a_prefix_of_two_commits_is_refused(
    tmp_path: Path,
) -> None:
    """
    :param Path tmp_path: A scratch folder.
    :returns: None. A pass means the error names both commits and no
        rows are mixed.
    :rtype: None
    """
    parts = make_rig(tmp_path).parts
    save_summary(with_sha(parts, "abc1111"), summary("cli.help", 9.0))
    save_summary(with_sha(parts, "abc2222"), summary("cli.help", 1.0))
    with pytest.raises(PerfError, match="abc2222"):
        read_summaries(parts, "abc")
