"""Tests for running one catalog probe on fakes.

No test uses a process, a GPU, a port or real time. The file is ordered
constants, functions, then tests.
"""

from dataclasses import replace
from pathlib import Path

import pytest

from crisol.application.perf import perf_probes
from crisol.application.perf.cli_probes import ImportProbeResult
from crisol.application.perf.perf_catalog import spec_of
from crisol.application.perf.perf_parts import BenchSetup, PerfError
from crisol.application.perf.perf_probes import (
    default_model_id,
    import_summary,
    run_bench,
    run_cli_probe,
    run_memory_probe,
    run_probe,
)
from crisol.application.perf.resource_probes import SittingBaseline
from crisol.application.perf.stats import ModuleImport
from crisol.domain.bench import BenchCase
from crisol.domain.perf import PerfProbe, PerfSummary, ProbeStatus
from tests.unit.application.perf.perf_support import (
    BIG,
    GEN_TPS,
    SMALL,
    Rig,
    make_rig,
)


def run(rig: Rig, name: str, repeats: int | None = None) -> PerfSummary:
    """
    Run one probe of the catalog with a fresh pending store.

    :param Rig rig: The fakes.
    :param str name: The probe name.
    :param int | None repeats: The repeat count.
    :returns: The summary.
    :rtype: PerfSummary
    """
    return run_probe(rig.parts, {}, spec_of(name).probe, repeats)


def test_a_cli_probe_runs_the_command_warmup_plus_repeats_times(
    tmp_path: Path,
) -> None:
    """
    :param Path tmp_path: A scratch folder.
    :returns: None. A pass means `crisol --help` ran 1 + 4 times and the
        summary counts only the 4.
    :rtype: None
    """
    rig = make_rig(tmp_path)
    summary = run(rig, "cli.help", 4)
    assert rig.commands.calls == [("crisol", "--help")] * 5
    assert (summary.n, summary.warmup, summary.status) == (4, 1, "ok")


def test_the_import_probe_lists_the_slowest_modules_in_the_note(
    tmp_path: Path,
) -> None:
    """
    :param Path tmp_path: A scratch folder.
    :returns: None. A pass means it ran the project's interpreter with
        `-X importtime` once and the note names the slowest module first.
    :rtype: None
    """
    rig = make_rig(tmp_path)
    summary = run(rig, "cli.imports")
    assert rig.commands.calls[0][:3] == (
        "python-for-tests",
        "-X",
        "importtime",
    )
    assert summary.n == 1
    assert summary.note.startswith("crisol.slow_module")
    assert "alpha" in summary.note


def test_model_apply_puts_the_config_files_back(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A scratch folder.
    :returns: None. A pass means the files were saved before the command
        and restored after it.
    :rtype: None
    """
    rig = make_rig(tmp_path)
    run(rig, "cli.model_apply", 1)
    assert rig.guard.events == ["save", "restore"]
    assert ("crisol", "model", "apply") in rig.commands.calls


def test_ui_start_is_refused_when_the_port_is_taken(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A scratch folder.
    :returns: None. A pass means nothing was started and the summary says
        refused.
    :rtype: None
    """
    rig = make_rig(tmp_path, port_taken=True)
    summary = run(rig, "cli.ui_start", 1)
    assert summary.status == "refused"
    assert rig.commands.calls == []


def test_the_memory_probe_reports_the_peak_of_a_fresh_child(
    tmp_path: Path,
) -> None:
    """
    :param Path tmp_path: A scratch folder.
    :returns: None. A pass means a child that peaks at 51200 KiB gives
        50 MiB, one child per run, running `crisol --help`.
    :rtype: None
    """
    rig = make_rig(tmp_path, peak_kb=51200)
    summary = run(rig, "memory.rss_help", 2)
    assert summary.rss_peak_mb == 50.0
    assert rig.peaks == [("crisol", "--help")] * 2
    assert summary.n == 2
    assert "helper" in summary.note


def test_the_memory_probe_fails_when_no_peak_could_be_read(
    tmp_path: Path,
) -> None:
    """
    :param Path tmp_path: A scratch folder.
    :returns: None. A pass means a peak of 0 is a failed probe, not a
        measured 0 MiB.
    :rtype: None
    """
    rig = make_rig(tmp_path, peak_kb=0)
    summary = run(rig, "memory.rss_help", 1)
    assert summary.status == "failed"
    assert summary.note == "the peak memory of the child could not be read"


def test_the_tune_plan_memory_probe_plans_the_shipped_example(
    tmp_path: Path,
) -> None:
    """
    :param Path tmp_path: A scratch folder.
    :returns: None. A pass means the child is `crisol tune plan` on the
        example experiment file.
    :rtype: None
    """
    rig = make_rig(tmp_path)
    run(rig, "memory.rss_tune_plan", 1)
    assert rig.peaks == [
        ("crisol", "tune", "plan", "config/tune/ctx-kv-batch.yaml")
    ]


def test_load_times_a_chat_to_the_default_model(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A scratch folder.
    :returns: None. A pass means three runs were timed and every chat
        went to the first model of the registry.
    :rtype: None
    """
    rig = make_rig(tmp_path)
    summary = run(rig, "stack.load", 3)
    assert (summary.n, summary.status) == (3, "ok")
    assert set(rig.provider.models) == {SMALL}


def test_unload_runs_on_the_default_model(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A scratch folder.
    :returns: None. A pass means the probe is ok and loaded the default
        model before each unload.
    :rtype: None
    """
    rig = make_rig(tmp_path)
    summary = run(rig, "stack.unload", 2)
    assert summary.status == "ok"
    assert rig.provider.models == [SMALL] * 2


def test_foreign_gpu_memory_refuses_a_stack_probe(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A scratch folder.
    :returns: None. A pass means 2000 MiB held by others (over the 1000
        MiB limit) gives status refused and no chat was sent.
    :rtype: None
    """
    rig = make_rig(tmp_path, used=(2000,))
    summary = run(rig, "stack.load", 1)
    assert summary.status == "refused"
    assert rig.provider.models == []


def test_a_desktop_sized_use_does_not_refuse(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A scratch folder.
    :returns: None. A pass means 700 MiB (a desktop session) is under
        the 1000 MiB limit, so the probe runs.
    :rtype: None
    """
    rig = make_rig(tmp_path, used=(700,))
    assert run(rig, "stack.load", 1).status == "ok"


def test_swap_runs_once_and_gives_both_calls(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A scratch folder.
    :returns: None. A pass means asking the first call ran the swap and
        asking the second call gave the stored result without another
        chat, and the models are the first and the second of the
        registry.
    :rtype: None
    """
    rig = make_rig(tmp_path)
    pending: dict[str, PerfSummary] = {}
    first = run_probe(rig.parts, pending, spec_of("stack.swap.first").probe, 2)
    chats = len(rig.provider.models)
    second = run_probe(
        rig.parts, pending, spec_of("stack.swap.second").probe, 2
    )
    assert len(rig.provider.models) == chats
    assert (first.probe, second.probe) == (
        "stack.swap.first",
        "stack.swap.second",
    )
    assert set(rig.provider.models) == {SMALL, BIG}
    assert pending == {}


def test_swap_with_one_model_is_refused(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A scratch folder.
    :returns: None. A pass means a registry with one chat model cannot
        swap, so both calls are refused with a note, and no chat is sent.
    :rtype: None
    """
    rig = make_rig(tmp_path, models=(SMALL,))
    pending: dict[str, PerfSummary] = {}
    first = run_probe(rig.parts, pending, spec_of("stack.swap.first").probe, 1)
    second = run_probe(
        rig.parts, pending, spec_of("stack.swap.second").probe, 1
    )
    assert (first.status, second.status) == ("refused", "refused")
    assert "second" in first.note
    assert rig.provider.models == []


def test_the_speed_probes_come_from_one_bench_run(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A scratch folder.
    :returns: None. A pass means the bench ran once, the first token is
        the wall time, and the speed is stored as seconds per token.
    :rtype: None
    """
    rig = make_rig(tmp_path)
    pending: dict[str, PerfSummary] = {}
    token = run_probe(
        rig.parts, pending, spec_of("stack.first_token").probe, 2
    )
    requests = len(rig.provider.models)
    speed = run_probe(
        rig.parts, pending, spec_of("stack.tokens_per_s").probe, 2
    )
    assert len(rig.provider.models) == requests
    assert token.status == "ok"
    assert speed.median_s == pytest.approx(1 / GEN_TPS)
    assert speed.n == 2


def test_the_speed_probes_are_refused_with_foreign_gpu_use(
    tmp_path: Path,
) -> None:
    """
    :param Path tmp_path: A scratch folder.
    :returns: None. A pass means both speed rows are refused and the
        bench never ran.
    :rtype: None
    """
    rig = make_rig(tmp_path, used=(5000,))
    pending: dict[str, PerfSummary] = {}
    token = run_probe(
        rig.parts, pending, spec_of("stack.first_token").probe, 1
    )
    speed = run_probe(
        rig.parts, pending, spec_of("stack.tokens_per_s").probe, 1
    )
    assert (token.status, speed.status) == ("refused", "refused")
    assert rig.provider.models == []


def test_the_speed_probes_stop_when_memory_is_grabbed_mid_sitting(
    tmp_path: Path,
) -> None:
    """
    :param Path tmp_path: A scratch folder.
    :returns: None. A pass means the first reading (200 MiB) is the
        baseline, a later reading of 700 MiB (under the 1000 ceiling)
        refuses both speed rows and the note names 700 and 200.
    :rtype: None
    """
    rig = make_rig(tmp_path, used=(200, 700))
    baseline = SittingBaseline()
    guard = replace(rig.parts.guard, baseline=baseline)
    parts = replace(rig.parts, guard=guard)
    pending: dict[str, PerfSummary] = {}
    first = run_probe(parts, pending, spec_of("stack.vram").probe, 1)
    token = run_probe(parts, pending, spec_of("stack.first_token").probe, 1)
    assert baseline.mb == 200
    assert first.status == "ok"
    assert token.status == "refused"
    assert "700" in token.note
    assert "200" in token.note


def test_the_vram_probe_refuses_without_a_gpu(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A scratch folder.
    :returns: None. A pass means the row is refused with a note that says
        there is no GPU and holds no VRAM figure.
    :rtype: None
    """
    rig = make_rig(tmp_path, no_gpu=True)
    summary = run(rig, "stack.vram", 1)
    assert summary.status == ProbeStatus.REFUSED
    assert "no GPU" in summary.note
    assert summary.vram_mb is None


def test_vram_stages_are_in_the_summary(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A scratch folder.
    :returns: None. A pass means the readings before the load, after it
        and after the unload (400, 5400, 420 MiB) are in the note and
        the figure kept is the one with the model loaded.
    :rtype: None
    """
    rig = make_rig(tmp_path, used=(400, 400, 5400, 420))
    summary = run(rig, "stack.vram", 1)
    assert summary.vram_mb == 5400
    assert "400" in summary.note
    assert "420" in summary.note
    assert summary.note.endswith("; a VRAM read costs about 20 ms")


def test_an_engine_that_is_down_fails_the_probe_with_a_note(
    tmp_path: Path,
) -> None:
    """
    :param Path tmp_path: A scratch folder.
    :returns: None. A pass means the engine error is a failed summary.
    :rtype: None
    """
    down = make_rig(tmp_path, reachable=False)
    summary = run(down, "stack.load", 1)
    assert summary.status == "failed"


def test_an_unknown_probe_name_is_an_error(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A scratch folder.
    :returns: None. A pass means a probe outside the catalog raises.
    :rtype: None
    """
    rig = make_rig(tmp_path)
    with pytest.raises(PerfError):
        run_probe(rig.parts, {}, PerfProbe("cli.nothing", "cli", False), None)


def test_an_unknown_cli_name_names_the_probe_in_the_error(
    tmp_path: Path,
) -> None:
    """
    :param Path tmp_path: A scratch folder.
    :returns: None. A pass means the error text has the probe name.
    :rtype: None
    """
    rig = make_rig(tmp_path)
    with pytest.raises(PerfError, match=r"cli\.nothing"):
        run_cli_probe(rig.parts, "cli.nothing", 1, 0)


def test_an_unknown_memory_name_names_the_probe_in_the_error(
    tmp_path: Path,
) -> None:
    """
    :param Path tmp_path: A scratch folder.
    :returns: None. A pass means the error text has the probe name.
    :rtype: None
    """
    rig = make_rig(tmp_path)
    odd = PerfProbe("memory.nothing", "memory", False)
    with pytest.raises(PerfError, match=r"memory\.nothing"):
        run_memory_probe(rig.parts, odd, 1)


def test_ui_start_is_refused_when_the_stack_is_down(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A scratch folder.
    :returns: None. A pass means a free port but a stopped llama-swap
        gives a refused summary and no command ran.
    :rtype: None
    """
    rig = make_rig(tmp_path, reachable=False)
    summary = run(rig, "cli.ui_start", 1)
    assert summary.status == "refused"
    assert rig.commands.calls == []


def test_the_import_note_gives_each_module_with_its_milliseconds(
    tmp_path: Path,
) -> None:
    """
    :param Path tmp_path: A scratch folder.
    :returns: None. A pass means the self time is in milliseconds with
        one decimal and the modules are joined by a comma and a space.
    :rtype: None
    """
    rig = make_rig(tmp_path)
    note = import_summary(rig.parts).note
    assert note == "crisol.slow_module 0.9 ms, alpha 0.1 ms"


def test_a_failed_memory_probe_has_no_warmup(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A scratch folder.
    :returns: None. A pass means failed and ok memory summaries both
        count zero warmup runs.
    :rtype: None
    """
    failed = run(make_rig(tmp_path, peak_kb=0), "memory.rss_help", 1)
    good = run(make_rig(tmp_path, peak_kb=2048), "memory.rss_help", 1)
    assert failed.warmup == 0
    assert good.warmup == 0


def test_the_vram_probe_chats_and_unloads_the_default_model(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    :param Path tmp_path: A scratch folder.
    :param pytest.MonkeyPatch monkeypatch: Replaces the runtime unload.
    :returns: None. A pass means one chat reached the default model and
        the unload was asked for it.
    :rtype: None
    """
    rig = make_rig(tmp_path, used=(400, 400, 5400, 420))
    unloaded: list[str] = []
    monkeypatch.setattr(rig.runtime, "unload", unloaded.append)
    run(rig, "stack.vram", 1)
    assert rig.provider.models == [SMALL]
    assert unloaded == [SMALL]


def test_the_swap_runs_the_asked_number_of_times(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A scratch folder.
    :returns: None. A pass means the first call's row counts 2 runs,
        not the default 3.
    :rtype: None
    """
    rig = make_rig(tmp_path)
    assert run(rig, "stack.swap.first", 2).n == 2


def test_a_refused_speed_pair_carries_the_gpu_reason(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A scratch folder.
    :returns: None. A pass means both refused rows have a note and it is
        the same reason.
    :rtype: None
    """
    rig = make_rig(tmp_path, used=(5000,))
    pending: dict[str, PerfSummary] = {}
    token = run_probe(
        rig.parts, pending, spec_of("stack.first_token").probe, 1
    )
    assert token.note
    assert pending["stack.tokens_per_s"].note == token.note


def test_a_failed_bench_names_each_probe_and_the_error(
    tmp_path: Path,
) -> None:
    """
    :param Path tmp_path: A scratch folder.
    :returns: None. A pass means both speed rows are failed, each with
        its own probe name and the same real error text.
    :rtype: None
    """
    rig = make_rig(tmp_path, reachable=False)
    pending: dict[str, PerfSummary] = {}
    token = run_probe(
        rig.parts, pending, spec_of("stack.first_token").probe, 1
    )
    speed = pending["stack.tokens_per_s"]
    assert (token.status, speed.status) == ("failed", "failed")
    assert (token.probe, speed.probe) == (
        "stack.first_token",
        "stack.tokens_per_s",
    )
    assert token.note
    assert token.note != "None"
    assert speed.note == token.note


def test_the_bench_passes_the_thinking_switch_on(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A scratch folder.
    :returns: None. A pass means every bench request carried think=True.
    :rtype: None
    """
    rig = make_rig(tmp_path)
    setup = replace(rig.parts.bench, think=True)
    run_bench(replace(rig.parts, bench=setup), 1)
    assert rig.provider.thinks
    assert set(rig.provider.thinks) == {True}


def test_a_bench_file_without_cases_is_an_error(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A scratch folder.
    :returns: None. A pass means the error says the file has no case.
    :rtype: None
    """
    rig = make_rig(tmp_path)
    setup = BenchSetup(rig.parts.bench.model_config, lambda: [], None)
    with pytest.raises(PerfError, match=r"^the bench file has no case$"):
        run_bench(replace(rig.parts, bench=setup), 1)


def test_the_bench_runs_only_the_first_case(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A scratch folder.
    :returns: None. A pass means two cases make as many requests as one.
    :rtype: None
    """
    rig = make_rig(tmp_path)
    one = rig.parts.bench.cases()
    run_bench(rig.parts, 1)
    single = len(rig.provider.models)
    two = [*one, BenchCase("other", "Say bye.", 8)]
    setup = replace(rig.parts.bench, cases=lambda: two)
    run_bench(replace(rig.parts, bench=setup), 1)
    assert len(rig.provider.models) == 2 * single


def test_an_unknown_default_model_says_it_cannot_be_found(
    tmp_path: Path,
) -> None:
    """
    :param Path tmp_path: A scratch folder.
    :returns: None. A pass means the error text starts with the reason.
    :rtype: None
    """
    rig = make_rig(tmp_path)
    with pytest.raises(PerfError, match="cannot find the model"):
        default_model_id(replace(rig.parts, default_model="ghost"))


def test_the_import_note_divides_microseconds_by_exactly_1000(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    :param Path tmp_path: A scratch folder.
    :param pytest.MonkeyPatch monkeypatch: Swaps the import probe.
    :returns: None. A pass means 5 000 000 us of self time is written
        as 5000.0 ms.
    :rtype: None
    """
    rig = make_rig(tmp_path)
    base = import_summary(rig.parts)
    result = ImportProbeResult(base, (ModuleImport("big", 5_000_000, 1),))
    monkeypatch.setattr(perf_probes, "probe_imports", lambda *_: result)
    assert import_summary(rig.parts).note == "big 5000.0 ms"
