"""Tests for the probe catalog: what exists, what it costs.

The file is ordered tests only.
"""

import pytest

from crisol.application.perf.perf_catalog import (
    CATALOG,
    estimate_minutes,
    plan_for,
    select_probes,
    spec_of,
)
from crisol.application.perf.perf_parts import PerfError
from crisol.application.perf.report import SWAP_MARK, SWAP_SUFFIXES
from crisol.application.perf.stack_probes import SWAP_PROBES
from crisol.domain.perf import PROBE_GROUPS


def test_probe_names_are_unique_and_in_known_groups() -> None:
    """
    :returns: None. A pass means no name repeats and every group is a
        probe group, with the group written in the name.
    :rtype: None
    """
    names = [spec.probe.name for spec in CATALOG]
    assert len(names) == len(set(names))
    for spec in CATALOG:
        assert spec.probe.group in PROBE_GROUPS
        assert spec.probe.name.startswith(f"{spec.probe.group}.")


def test_the_catalog_has_the_swap_probes_the_report_groups() -> None:
    """
    :returns: None. A pass means the catalog lists the two swap probes
        by the names the report looks for.
    :rtype: None
    """
    names = [spec.probe.name for spec in CATALOG]
    for probe in SWAP_PROBES:
        assert probe.name in names
        assert SWAP_MARK in probe.name
        assert probe.name.endswith(SWAP_SUFFIXES)


def test_select_keeps_catalog_order_within_the_groups_asked() -> None:
    """
    :returns: None. A pass means only the asked groups come back, in
        catalog order and not in the order they were asked.
    :rtype: None
    """
    probes = select_probes(("memory", "cli"))
    groups = [probe.group for probe in probes]
    assert set(groups) == {"cli", "memory"}
    assert groups == sorted(groups, key=("cli", "memory").index)


def test_the_tooling_group_has_no_probe_here() -> None:
    """
    :returns: None. A pass means the tooling group is timed by the
        script, so selecting it gives nothing.
    :rtype: None
    """
    assert select_probes(("tooling",)) == ()


def test_no_group_selects_only_probes_that_need_nothing() -> None:
    """
    :returns: None. A pass means the default selection (no group) holds
        the help, version, imports and memory probes and nothing that
        needs the stack or the GPU.
    :rtype: None
    """
    probes = select_probes(())
    assert {p.name for p in probes} == {
        "cli.help",
        "cli.version",
        "cli.imports",
        "memory.rss_help",
        "memory.rss_tune_plan",
    }
    assert not any(p.needs_gpu or p.needs_stack for p in probes)


def test_the_probes_that_touch_the_stack_say_so() -> None:
    """
    :returns: None. A pass means the cli probes that talk to the stack,
        start it or rewrite the config are marked, the one that loads a
        model also needs the GPU, and every stack probe needs the GPU.
    :rtype: None
    """
    cli = {p.name: p for p in select_probes(("cli",))}
    for name in (
        "cli.doctor",
        "cli.doctor_deep",
        "cli.connect_continue",
        "cli.model_list",
        "cli.model_apply",
        "cli.ui_start",
    ):
        assert cli[name].needs_stack
    assert cli["cli.doctor_deep"].needs_gpu
    assert not cli["cli.doctor"].needs_gpu
    assert all(p.needs_gpu for p in select_probes(("stack",)))


def test_plan_uses_the_repeat_count_when_given() -> None:
    """
    :returns: None. A pass means a repeat count replaces the default
        measured runs and keeps the warmup.
    :rtype: None
    """
    spec = spec_of("cli.help")
    assert plan_for(spec, None) == (spec.runs, spec.warmup)
    assert plan_for(spec, 2) == (2, spec.warmup)


def test_an_unknown_probe_is_an_error() -> None:
    """
    :returns: None. A pass means a name outside the catalog is refused
        with a message that names it.
    :rtype: None
    """
    with pytest.raises(PerfError, match=r"cli\.nothing"):
        spec_of("cli.nothing")


def test_the_estimate_grows_with_the_repeat_count() -> None:
    """
    :returns: None. A pass means more repeats take more minutes, the
        stack takes longer than the cli, and an empty run takes none.
    :rtype: None
    """
    cli = select_probes(("cli",))
    stack = select_probes(("stack",))
    assert estimate_minutes(cli, 9) > estimate_minutes(cli, 1) > 0
    assert estimate_minutes(stack, None) > estimate_minutes(cli, None)
    assert estimate_minutes((), None) == 0


def test_the_estimate_counts_the_warmup_runs_in_minutes() -> None:
    """
    :returns: None. A pass means one probe takes its seconds per run times
        the measured and the warmup runs, divided by 60.
    :rtype: None
    """
    (probe,) = select_probes(("cli",))[:1]
    spec = spec_of(probe.name)
    assert spec.warmup > 0
    expected = spec.seconds * (spec.runs + spec.warmup) / 60
    assert estimate_minutes((probe,), None) == pytest.approx(expected)
    wanted = spec.seconds * (5 + spec.warmup) / 60
    assert estimate_minutes((probe,), 5) == pytest.approx(wanted)
