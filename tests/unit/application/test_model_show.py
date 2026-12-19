"""Tests for the `model show` text.

The file is ordered constants, functions, then tests.
"""

from datetime import UTC, datetime, timedelta

from crisol.application.model_catalog import FileState
from crisol.application.model_show import render_show
from crisol.domain.bench import BenchResult
from crisol.domain.chat import Timings
from crisol.domain.model_files import ModelSource
from crisol.domain.models import ModelRole, ModelSpec, SharedSettings

PRESENT = FileState("present", 3 * 2**30)
SHARED = SharedSettings(
    base="/app/llama-server\n  --port ${PORT}",
    health_check_timeout=300,
    ttl=900,
)
EARLY = datetime(2026, 12, 1, tzinfo=UTC)
LATE = datetime(2026, 12, 2, tzinfo=UTC)


def make_spec() -> ModelSpec:
    """
    Build an effective spec with every optional field set.

    :returns: The spec.
    :rtype: ModelSpec
    """
    return ModelSpec(
        alias="m:long",
        runtime_id="m:long",
        roles=frozenset({ModelRole.CHAT}),
        context_length=32768,
        file="m.gguf",
        source=ModelSource("org/repo", "m.gguf", "v1"),
        flags=("--no-mmap", "--n-cpu-moe 28"),
        ttl=300,
    )


def make_result(
    case: str, gen_tps: float | None, at: datetime, model: str = "m:long"
) -> BenchResult:
    """
    Build a bench result.

    :param str case: The case name.
    :param float | None gen_tps: Generation speed.
    :param datetime at: When it finished.
    :param str model: The runtime id.
    :returns: The result.
    :rtype: BenchResult
    """
    timings = Timings(100.0, gen_tps, timedelta(milliseconds=250))
    return BenchResult(model, case, timings, 5000, "abc", at)


def render(results: tuple[BenchResult, ...] = ()) -> str:
    """
    Render the spec above with the given bench rows.

    :param tuple[BenchResult, ...] results: Rows of the whole CSV.
    :returns: The text.
    :rtype: str
    """
    return render_show(make_spec(), SHARED, PRESENT, results)


def test_parameters_are_listed() -> None:
    """
    The effective parameters appear one per line.

    :returns: Nothing. Passes when each expected line is present.
    :rtype: None
    """
    lines = render().splitlines()
    assert "id: m:long" in lines
    assert "roles: chat" in lines
    assert "file: m.gguf (present, 3.0 GiB)" in lines
    assert "context length: 32768" in lines
    assert "ttl: 300" in lines
    assert "source: org/repo m.gguf @ v1" in lines


def test_flags_are_one_per_line() -> None:
    """
    Each extra flag is its own indented line under "flags:".

    :returns: Nothing. Passes when both flags follow the heading.
    :rtype: None
    """
    lines = render().splitlines()
    start = lines.index("flags:")
    assert lines[start + 1 : start + 3] == [
        "  --no-mmap",
        "  --n-cpu-moe 28",
    ]


def test_shared_values_are_summarised_on_one_line_each() -> None:
    """
    The shared base macro is collapsed to one line, with the other shared
    values after it.

    :returns: Nothing. Passes when the lines are as expected.
    :rtype: None
    """
    lines = render().splitlines()
    assert "shared base: /app/llama-server --port ${PORT}" in lines
    assert "shared health check timeout: 300" in lines
    assert "shared ttl: 900" in lines


def test_unset_values_show_dashes() -> None:
    """
    A spec with nothing optional prints "-" or "none", and no flag block.

    :returns: Nothing. Passes when those lines are present.
    :rtype: None
    """
    spec = ModelSpec("m", "m", frozenset({ModelRole.CODE}), None)
    text = render_show(spec, SharedSettings(), FileState("unset", None), ())
    lines = text.splitlines()
    assert "context length: -" in lines
    assert "ttl: none" in lines
    assert "source: -" in lines
    assert "file: -" in lines
    assert "flags:" not in lines


def test_no_bench_rows_says_so() -> None:
    """
    With no rows for the id, the text says no bench runs yet, even when
    other ids have rows.

    :returns: Nothing. Passes when that line is present.
    :rtype: None
    """
    other = make_result("short", 10.0, LATE, model="other")
    assert "bench: no bench runs yet" in render((other,)).splitlines()


def test_bench_shows_the_latest_row_and_count_per_case() -> None:
    """
    For each case the numbers are from its latest row, with the row count.

    :returns: Nothing. Passes when "short" shows the late speed and 2 runs,
        and "long" shows 1 run.
    :rtype: None
    """
    results = (
        make_result("short", 10.0, LATE),
        make_result("short", 99.0, EARLY),
        make_result("long", None, EARLY),
    )
    lines = render(results).splitlines()
    start = lines.index("bench:")
    short = lines[start + 2]
    assert lines[start + 1].startswith("  long: n/a tok/s generation")
    assert "1 run," in lines[start + 1]
    assert short.startswith("  short: 10.0 tok/s generation")
    assert "2 runs," in short
    assert "5000 MiB VRAM" in short
    assert "s prompt eval" in short
    assert "to first token" not in short
    assert LATE.isoformat() in short


def test_a_missing_file_shows_its_name_and_no_size() -> None:
    """
    A file that is not on disk is named with "missing" and no size.

    :returns: Nothing. Passes when the file line is exactly that.
    :rtype: None
    """
    text = render_show(make_spec(), SHARED, FileState("missing", None), ())
    assert "file: m.gguf (missing)" in text.splitlines()
