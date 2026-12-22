"""`crisol bench eval`: score models on public quality items.

It sends the items of IFEval, GSM8K and BFCL to each chosen model, one
model after another, prints how many each suite passed with a 95 percent
range, appends one CSV row per item to its own file (`eval_csv`, apart from
`bench.csv`) and releases the GPU after each model. `--presets` adds the
presets of each base model. The model `auto` (Phase 12, ADR-0038) is
resolved per item by the routing rules of the models file; its rows are
recorded under `auto`.

The file is ordered constants, classes, then functions.
"""

import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console

from crisol.application.evals.auto import EvalAutoRouter
from crisol.application.evals.compare import (
    Rate,
    ReferenceBuildError,
    pass_rate,
    reference_builds,
    reference_scores,
)
from crisol.application.evals.report import margin_line
from crisol.application.evals.results_csv import (
    EvalCsvError,
    append_eval_results,
    check_header,
    read_eval_results,
)
from crisol.application.evals.runner import (
    TRUNCATED_PREFIX,
    EvalRunner,
    ItemProgress,
    answer_budget,
    item_hash,
    reuse_index,
)
from crisol.application.evals.sample import sample_items
from crisol.application.evals.suites import (
    QUICK_MAX_TOKENS,
    QUICK_SIZES,
    SUITE_SOURCES,
    SuiteSource,
)
from crisol.bootstrap.container import Container, build_container
from crisol.bootstrap.models import build_route_policy
from crisol.config.settings import Settings, load_settings
from crisol.domain.errors import ConfigError, ModelConfigError, ProviderError
from crisol.domain.evals import EvalItem, EvalResult, RunMode
from crisol.domain.ports import ModelRegistry
from crisol.domain.routing import AUTO, RoutePolicy
from crisol.entrypoints.cli.bench_eval_compare import compare_command
from crisol.entrypoints.cli.bench_eval_report import report_command
from crisol.entrypoints.cli.bench_models import (
    announce,
    fail,
    resolve_model_id,
    resolve_model_ids,
    warn_if_runtime_is_fake,
)
from crisol.entrypoints.cli.common import (
    ProviderChoice,
    SuiteChoice,
    apply_provider,
    exit_with_error,
    think_option,
)
from crisol.entrypoints.cli.completion import complete_model

EVAL_HELP = "Score models on public quality items (IFEval, GSM8K, BFCL)."
# A run of more items per entry than this asks before it starts: with
# thinking on one item can take a minute, so one entry can take hours.
CONFIRM_ABOVE_ITEMS = 60


@dataclass(frozen=True, slots=True)
class EvalOptions:
    """
    What the user asked of one `bench eval` run.

    :ivar tuple[str, ...] models: Aliases or ids; empty means the default.
    :ivar bool presets: Whether to add the presets of each base model.
    :ivar tuple[SuiteChoice, ...] suites: The suites to run, in order.
    :ivar ProviderChoice | None provider: Provider override, or None.
    :ivar bool | None think: Thinking switch, or None for the setting.
    :ivar int | None limit: Items per suite (the first ones), or None for
        all.
    :ivar Path | None csv: The CSV to append to, or None for the setting.
    :ivar bool yes: Whether to skip the question before a long run.
    :ivar bool quick: Whether to run the fixed sample of each suite, with
        thinking off unless `think` is given (ADR-0040).
    :ivar bool fresh: Whether to ask for every item instead of copying the
        stored result of an unchanged one.
    :ivar str against: A reference model whose stored score ends a suite
        early once the verdict is decided; empty for none.
    """

    models: tuple[str, ...]
    presets: bool
    suites: tuple[SuiteChoice, ...]
    provider: ProviderChoice | None
    think: bool | None
    limit: int | None
    csv: Path | None
    yes: bool = False
    quick: bool = False
    against: str = ""
    fresh: bool = False


@dataclass(frozen=True, slots=True)
class ReferenceKey:
    """
    What a stored row must match to be the reference of `--against`.

    :ivar Sequence[EvalItem] items: The items of the run.
    :ivar bool | None think: The thinking switch of the run.
    :ivar int | None max_tokens: The answer budget given, or None.
    :ivar str mode: `quick` or `full`.
    """

    items: Sequence[EvalItem]
    think: bool | None
    max_tokens: int | None
    mode: str

    def hashes(self) -> dict[tuple[str, str], str]:
        """
        Hash each item as the runner will when it records the row.

        :returns: The item hash by (suite, item id).
        :rtype: dict[tuple[str, str], str]
        """
        budget = answer_budget(self.think, self.max_tokens)
        return {
            (item.suite, item.item_id): item_hash(item, budget)
            for item in self.items
        }


eval_app = typer.Typer(help=EVAL_HELP)
eval_app.command(
    name="report",
    help="Show the eval CSV as a table with ranges, read only.",
)(report_command)
eval_app.command(
    name="compare",
    help="Compare two runs item by item, with a 95% range, read only.",
)(compare_command)


@eval_app.callback(invoke_without_command=True)
def eval_command(
    ctx: typer.Context,
    model: Annotated[
        list[str] | None,
        typer.Option(
            "--model",
            "-m",
            help="Registry alias or llama-swap model id; repeat to score "
            "several, one after another. `auto` lets the routing rules of "
            "the models file choose the model of each item. Default: the "
            "default model of the settings.",
            autocompletion=complete_model,
        ),
    ] = None,
    presets: Annotated[
        bool,
        typer.Option(
            "--presets",
            help="Also score every preset of each given base model, as "
            "`<base>:<preset>`, after the base (not for `auto`).",
        ),
    ] = False,
    suite: Annotated[
        list[SuiteChoice] | None,
        typer.Option(
            "--suite",
            help="Suite to run; repeat for several. Default: all three. "
            "bfcl needs llama-server started with --jinja.",
        ),
    ] = None,
    provider: Annotated[
        ProviderChoice | None,
        typer.Option(help="Provider for this run, instead of the settings."),
    ] = None,
    think: Annotated[
        bool | None,
        typer.Option(
            "--think/--no-think",
            help="Turn thinking on or off for every item. Default: the "
            "`think` setting.",
        ),
    ] = None,
    limit: Annotated[
        int | None,
        typer.Option(
            "--limit",
            min=1,
            help="Only the first N items of each suite (not a sample; see "
            "--quick).",
        ),
    ] = None,
    csv: Annotated[
        Path | None,
        typer.Option(
            "--csv",
            help="Append to this CSV instead of the `eval_csv` setting.",
        ),
    ] = None,
    quick: Annotated[
        bool,
        typer.Option(
            "--quick",
            help="Run a fixed sample of each suite (30 IFEval, 30 GSM8K, "
            "20 BFCL) with thinking off unless --think is given, and "
            "skip the long-run question. The range is wider and the "
            "scores are not comparable with thinking-on ones. Not with "
            "--limit.",
        ),
    ] = False,
    against: Annotated[
        str,
        typer.Option(
            "--against",
            help="A reference model (alias or id, `<base>:<preset>` for "
            "a preset) whose stored rows on the same items and answer "
            "budget (same prompts, tools and scoring inputs, same "
            "--quick or full run, same thinking switch, same server build) "
            "are the score to beat; a run stopped early never counts. A "
            "suite stops as soon as the run cannot reach it ('worse than the "
            "reference') or already has it ('at least as good on this "
            "sample'); the verdict is about the items run, not the whole "
            "suite. Run the reference first with --quick. Not with "
            "`auto`.",
            autocompletion=complete_model,
        ),
    ] = "",
    fresh: Annotated[
        bool,
        typer.Option(
            "--fresh",
            help="Ask for every item again. By default an item whose "
            "model, preset, thinking switch, server build, id and prompt "
            "are unchanged is copied from the CSV, not requested (reused N "
            "of M is printed). Use this after replacing the weights under "
            "the same model id: that change is not seen.",
        ),
    ] = False,
    yes: Annotated[
        bool,
        typer.Option(
            "--yes",
            help="Do not ask before a long run (more than "
            f"{CONFIRM_ABOVE_ITEMS} items per model). Needed when there "
            "is no terminal.",
        ),
    ] = False,
) -> None:
    """
    Run the eval, turning domain errors into a short message.

    This is the callback of the `eval` group: it runs unless a subcommand
    was named.

    :param typer.Context ctx: The Typer context.
    :param list[str] | None model: Aliases or model ids, or None for the
        default.
    :param bool presets: Whether to add the presets of each base model.
    :param list[SuiteChoice] | None suite: Suites to run, or None for all.
    :param ProviderChoice | None provider: Provider override, or None.
    :param bool | None think: Thinking switch, or None for the setting.
    :param int | None limit: Items per suite, at least 1, or None for all.
    :param Path | None csv: The CSV path, or None for the setting.
    :param bool quick: Run the fixed sample of each suite.
    :param str against: The reference model, or empty.
    :param bool fresh: Ask for every item again, reusing nothing.
    :param bool yes: Skip the question before a long run.
    :returns: Nothing. Prints one block per model and the CSV path; on a
        domain error writes a message to standard error and exits with
        code 1. A failing model stops the run; earlier rows stay.
    :rtype: None
    :raises typer.Exit: With code 1 when a domain error happens.
    """
    if ctx.invoked_subcommand is not None:
        return
    options = EvalOptions(
        tuple(model or ()),
        presets,
        tuple(dict.fromkeys(suite or tuple(SuiteChoice))),
        provider,
        think,
        limit,
        csv,
        yes,
        quick,
        against,
        fresh,
    )
    try:
        run_eval(Console(), options)
    except (
        ProviderError,
        ConfigError,
        ModelConfigError,
        EvalCsvError,
        OSError,
    ) as error:
        fail(error)


def run_eval(console: Console, options: EvalOptions) -> None:
    """
    Load the settings and the items, score each model, report and save.

    The CSV header is checked and the items are read before the first
    request, so a problem there costs no model time. Each model's rows are
    appended when it finishes; if a model fails, the run stops there, its
    rows are not saved, the earlier ones stay and the error is raised.

    :param Console console: Where output goes.
    :param EvalOptions options: What was asked.
    :returns: Nothing.
    :rtype: None
    :raises ProviderError: If the provider fails.
    :raises ConfigError: If the settings or the items are invalid.
    :raises EvalCsvError: If the CSV header is not a known one.
    :raises ModelNotFound: If a name with a preset is unknown.
    :raises OSError: If the CSV cannot be read or written.
    """
    check_quick(options)
    settings = apply_provider(load_settings(), options.provider)
    warn_if_runtime_is_fake(settings)
    path = options.csv or settings.eval_csv
    names = options.models or (settings.default_model,)
    policy = policy_for(settings, names)
    check_header(path)
    whole = read_suites(settings, options.suites)
    totals = suite_totals(whole)
    items = pick_items(whole, options.limit, options.quick)
    container = build_container(settings)
    model_ids = resolve_entries(container.registry, names, options.presets)
    think = think_for(options, settings)
    if not confirmed(console, options, len(model_ids), len(items)):
        return
    run = ReferenceKey(
        items,
        think,
        QUICK_MAX_TOKENS if options.quick else None,
        RunMode.QUICK if options.quick else RunMode.FULL,
    )
    runner = build_runner(console, options, container, path, run)
    note_jinja(console, options.suites)
    router = auto_router(container, policy)
    saved = 0
    for position, model_id in enumerate(model_ids, start=1):
        announce(console, model_id, position, len(model_ids))
        results = run_one_entry(
            console, runner, model_id, items, router, options
        )
        save_and_report(console, container, path, results, totals)
        saved += len(results)
    message = f"{saved} rows appended to {path}"
    console.print(message, markup=False, highlight=False, soft_wrap=True)


def build_runner(
    console: Console,
    options: EvalOptions,
    container: Container,
    path: Path,
    run: ReferenceKey,
) -> EvalRunner:
    """
    Build the runner of the run, with the reference and the reuse index.

    :param Console console: Where progress goes.
    :param EvalOptions options: What was asked.
    :param Container container: Supplies the provider and the runtime.
    :param Path path: The eval CSV.
    :param ReferenceKey run: The items, switch, budget and mode.
    :returns: The runner.
    :rtype: EvalRunner
    :raises typer.Exit: With code 1 on a bad `--against`.
    :raises EvalCsvError: If the CSV header is not a known one.
    :raises OSError: If the CSV cannot be read.
    """
    against = against_scores(options, container.registry, path, run)
    scores, builds = against or (None, frozenset())
    stored = [] if options.fresh else read_eval_results(path)
    return EvalRunner(
        container.provider,
        container.runtime,
        think=run.think,
        on_item=lambda progress: print_progress(console, progress),
        max_tokens=run.max_tokens,
        against=scores,
        against_builds=builds,
        mode=run.mode,
        reuse=None if options.fresh else reuse_index(stored),
    )


def run_one_entry(
    console: Console,
    runner: EvalRunner,
    model_id: str,
    items: Sequence[EvalItem],
    router: EvalAutoRouter | None,
    options: EvalOptions,
) -> list[EvalResult]:
    """
    Score one entry and say how many of its items were copied.

    :param Console console: Where output goes.
    :param EvalRunner runner: The runner.
    :param str model_id: The runtime id, or `auto`.
    :param Sequence[EvalItem] items: The items.
    :param EvalAutoRouter | None router: The router of an `auto` entry.
    :param EvalOptions options: What was asked.
    :returns: One result per item visited.
    :rtype: list[EvalResult]
    :raises ProviderError: If the model fails.
    """
    results = run_entry(runner, model_id, items, router)
    if not options.fresh and model_id != AUTO:
        line = f"reused {runner.reused} of {len(results)}"
        console.print(line, markup=False, highlight=False)
    return results


def check_quick(options: EvalOptions) -> None:
    """
    Refuse `--quick` together with `--limit`, before any work.

    :param EvalOptions options: What was asked.
    :returns: Nothing.
    :rtype: None
    :raises typer.Exit: With code 1 when both were given.
    """
    if options.quick and options.limit is not None:
        exit_with_error(
            "--quick runs a fixed sample of each suite; do not combine "
            "it with --limit"
        )


def against_scores(
    options: EvalOptions,
    registry: ModelRegistry,
    path: Path,
    run: ReferenceKey,
) -> tuple[dict[str, int], frozenset[str]] | None:
    """
    Read the reference score and builds of `--against` from the stored rows.

    :param EvalOptions options: What was asked.
    :param ModelRegistry registry: Resolves the reference name.
    :param Path path: The eval CSV.
    :param ReferenceKey run: What the reference rows must match.
    :returns: The reference passes by suite and the server builds of its
        rows, or None without `--against`.
    :rtype: tuple[dict[str, int], frozenset[str]] | None
    :raises typer.Exit: With code 1 when `auto` is among the models or the
        reference has no stored run with the same items and budget.
    :raises EvalCsvError: If the CSV header is not a known one.
    :raises OSError: If the CSV cannot be read.
    """
    if not options.against:
        return None
    if AUTO in options.models:
        exit_with_error("--against cannot be used with `-m auto`")
    reference = resolve_model_id(registry, options.against)
    rows = read_eval_results(path)
    args = (reference, run.think, run.hashes(), run.mode)
    try:
        return reference_scores(rows, *args), reference_builds(rows, *args)
    except ValueError as error:
        exit_with_error(str(error))


def think_for(options: EvalOptions, settings: Settings) -> bool | None:
    """
    Choose the thinking switch: the flag, else off for a quick run, else
    the setting.

    :param EvalOptions options: What was asked.
    :param Settings settings: Supplies the `think` setting.
    :returns: The switch, or None to leave the server default.
    :rtype: bool | None
    """
    if options.think is not None:
        return options.think
    if options.quick:
        return False
    return think_option(settings.think)


def policy_for(settings: Settings, names: Sequence[str]) -> RoutePolicy | None:
    """
    Read the routing policy when `auto` is among the names.

    :param Settings settings: Supplies the models file.
    :param Sequence[str] names: The names asked for.
    :returns: The policy, or None when `auto` was not asked for.
    :rtype: RoutePolicy | None
    :raises typer.Exit: With code 1 when `auto` is asked for and the models
        file has no `routing:` block.
    :raises ConfigError: If the `routing:` block is invalid.
    """
    if AUTO not in names:
        return None
    policy = build_route_policy(settings)
    if policy is None:
        exit_with_error(
            f"no routing: block in {settings.models_file}, "
            "`-m auto` has nothing to route with"
        )
    return policy


def resolve_entries(
    registry: ModelRegistry, names: Sequence[str], presets: bool
) -> tuple[str, ...]:
    """
    Turn the names into the entries to score; `auto` stays as it is.

    :param ModelRegistry registry: The model catalog.
    :param Sequence[str] names: Aliases, ids or `auto`, in order.
    :param bool presets: Whether to add the presets of each base model;
        `auto` has none.
    :returns: The entries without repeats, in first-seen order.
    :rtype: tuple[str, ...]
    :raises ModelNotFound: If a name with a preset is unknown.
    """
    entries: list[str] = []
    for name in names:
        if name == AUTO:
            entries.append(AUTO)
        else:
            entries.extend(resolve_model_ids(registry, (name,), presets))
    return tuple(dict.fromkeys(entries))


def auto_router(
    container: Container, policy: RoutePolicy | None
) -> EvalAutoRouter | None:
    """
    Build the router of an `auto` entry.

    :param Container container: Supplies the registry.
    :param RoutePolicy | None policy: The policy, or None without `auto`.
    :returns: The router, or None when there is no policy.
    :rtype: EvalAutoRouter | None
    """
    if policy is None:
        return None
    return EvalAutoRouter(
        policy, lambda alias: resolve_model_id(container.registry, alias)
    )


def confirmed(
    console: Console, options: EvalOptions, entries: int, items: int
) -> bool:
    """
    Ask before a long run, unless it is short or `--yes` was given.

    :param Console console: Where output goes.
    :param EvalOptions options: What was asked; a quick run never asks.
    :param int entries: Models to score, presets included.
    :param int items: Items each entry will run.
    :returns: True to go on; False when the user declined, after saying
        nothing was run.
    :rtype: bool
    :raises typer.Exit: With code 1 when a question is needed but standard
        input is not a terminal.
    """
    if options.yes or options.quick or items <= CONFIRM_ABOVE_ITEMS:
        return True
    if not stdin_is_tty():
        exit_with_error(
            f"this run has {items} items per entry and would ask first, "
            "but there is no terminal; add --yes to run it anyway, or "
            f"--limit N to keep it to {CONFIRM_ABOVE_ITEMS} items or fewer."
        )
    console.print(
        long_run_notice(entries, items),
        markup=False,
        highlight=False,
        soft_wrap=True,
    )
    if typer.confirm("Run it?", default=False):
        return True
    console.print("nothing was run", markup=False, highlight=False)
    return False


def long_run_notice(entries: int, items: int) -> str:
    """
    Explain what a full run costs and how to make it shorter.

    :param int entries: Models to score, presets included.
    :param int items: Items each entry will run.
    :returns: The text shown before the question.
    :rtype: str
    """
    word = "entry" if entries == 1 else "entries"
    return (
        f"This run scores {entries} {word} of {items} items each. With "
        "thinking on it can take hours (one entry often takes 30 to 60 "
        "minutes or more). --limit N runs only the first N items of each "
        "suite; --no-think is much faster but its scores are not "
        "comparable with thinking-on ones."
    )


def stdin_is_tty() -> bool:
    """
    Tell whether standard input is a terminal.

    :returns: True when somebody can answer a question.
    :rtype: bool
    """
    return sys.stdin.isatty()


def print_progress(console: Console, progress: ItemProgress) -> None:
    """
    Print the line of one finished item as the entry runs.

    :param Console console: Where output goes.
    :param ItemProgress progress: The finished item.
    :returns: Nothing. Prints one line, and a second one when the item
        decided the suite against the reference.
    :rtype: None
    """
    lines = [progress_line(progress)]
    if progress.decision:
        lines.append(f"  {progress.suite}: {progress.decision}")
    for line in lines:
        console.print(line, markup=False, highlight=False, soft_wrap=True)


def progress_line(progress: ItemProgress) -> str:
    """
    Describe a finished item on one line.

    :param ItemProgress progress: The finished item.
    :returns: Text such as "  ifeval 12/97 ifeval-136 passed", with
        " (truncated)" added when the reply was cut at the token limit and
        " -> <model>" when an `auto` run chose the model.
    :rtype: str
    """
    result = progress.result
    verdict = "passed" if result.passed else "failed"
    cut = " (truncated)" if result.detail.startswith(TRUNCATED_PREFIX) else ""
    served = f" -> {progress.served_by}" if progress.served_by else ""
    return (
        f"  {progress.suite} {progress.position}/{progress.total} "
        f"{result.item_id} {verdict}{cut}{served}"
    )


def note_jinja(console: Console, suites: Sequence[SuiteChoice]) -> None:
    """
    Remind that the BFCL suite needs the server started with `--jinja`.

    :param Console console: Where output goes.
    :param Sequence[SuiteChoice] suites: The suites of the run.
    :returns: Nothing. Prints one line when BFCL is among them.
    :rtype: None
    """
    if SuiteChoice.BFCL in suites:
        console.print(
            "note: bfcl needs llama-server started with --jinja, or no "
            "tool call comes back.",
            markup=False,
            highlight=False,
            soft_wrap=True,
        )


def load_items(
    settings: Settings,
    suites: Sequence[SuiteChoice],
    limit: int | None,
) -> tuple[EvalItem, ...]:
    """
    Read the items of the chosen suites, cut to `limit` each.

    The item files sit beside the bench prompts file, in one folder per
    suite.

    :param Settings settings: Supplies `bench_prompts`.
    :param Sequence[SuiteChoice] suites: The suites, in run order.
    :param int | None limit: Items per suite, or None for all.
    :returns: The items of each suite in file order, suite after suite.
    :rtype: tuple[EvalItem, ...]
    :raises ConfigError: If an items file is invalid.
    :raises OSError: If an items file cannot be read.
    """
    whole = read_suites(settings, suites)
    return pick_items(whole, limit, False)


def read_suites(
    settings: Settings, suites: Sequence[SuiteChoice]
) -> dict[SuiteChoice, tuple[EvalItem, ...]]:
    """
    Read each items file once, whole.

    :param Settings settings: Supplies `bench_prompts`.
    :param Sequence[SuiteChoice] suites: The suites, in run order.
    :returns: Every item of each suite, in file order, by suite.
    :rtype: dict[SuiteChoice, tuple[EvalItem, ...]]
    :raises ConfigError: If an items file is invalid.
    :raises OSError: If an items file cannot be read.
    """
    root = settings.bench_prompts.parent
    whole: dict[SuiteChoice, tuple[EvalItem, ...]] = {}
    for suite in suites:
        source = SUITE_SOURCES[suite]
        path = root / source.folder / source.filename
        whole[suite] = read_suite(source, path)
    return whole


def pick_items(
    whole: Mapping[SuiteChoice, tuple[EvalItem, ...]],
    limit: int | None,
    quick: bool,
) -> tuple[EvalItem, ...]:
    """
    Cut each suite to `limit` items, or to its fixed sample when quick.

    :param Mapping[SuiteChoice, tuple[EvalItem, ...]] whole: Every item of
        each suite.
    :param int | None limit: Items per suite, or None for all.
    :param bool quick: Take the fixed sample of each suite instead.
    :returns: The items of each suite in file order (the sample, sorted by
        id, when quick), suite after suite.
    :rtype: tuple[EvalItem, ...]
    """
    items: list[EvalItem] = []
    for suite, found in whole.items():
        if quick:
            items.extend(sample_items(found, QUICK_SIZES[suite]))
        else:
            items.extend(found[:limit])
    return tuple(items)


def suite_totals(
    whole: Mapping[SuiteChoice, tuple[EvalItem, ...]],
) -> dict[str, int]:
    """
    Count the items of each whole suite, whatever the run takes of it.

    :param Mapping[SuiteChoice, tuple[EvalItem, ...]] whole: Every item of
        each suite.
    :returns: The item count by suite name.
    :rtype: dict[str, int]
    """
    return {suite.value: len(found) for suite, found in whole.items()}


def read_suite(source: SuiteSource, path: Path) -> tuple[EvalItem, ...]:
    """
    Read one items file, turning a bad file into a configuration error.

    :param SuiteSource source: How to read the suite.
    :param Path path: The items file.
    :returns: The items.
    :rtype: tuple[EvalItem, ...]
    :raises ConfigError: If the file holds an invalid item.
    :raises OSError: If the file cannot be read.
    """
    try:
        return source.load(path)
    except (ValueError, KeyError) as error:
        raise ConfigError(f"{path}: {error}") from error


def run_entry(
    runner: EvalRunner,
    model_id: str,
    items: Sequence[EvalItem],
    router: EvalAutoRouter | None = None,
) -> list[EvalResult]:
    """
    Score one model; on failure say which one stopped the run.

    :param EvalRunner runner: The runner.
    :param str model_id: The runtime id, or `auto`.
    :param Sequence[EvalItem] items: The items.
    :param EvalAutoRouter | None router: Chooses the model per item when the
        entry is `auto`.
    :returns: One result per item.
    :rtype: list[EvalResult]
    :raises ProviderError: If the model fails; it is raised again after a
        line on standard error says which model stopped the run.
    :raises typer.Exit: With code 1 when `--against` has a reference of
        another or an unknown server build.
    """
    try:
        if router is not None and model_id == AUTO:
            return runner.run_auto(items, router)
        return runner.run(model_id, items)
    except ReferenceBuildError as error:
        exit_with_error(str(error))
    except ProviderError:
        typer.echo(
            f"eval stopped at {model_id}; its rows were not saved, the "
            "rows of the earlier models are kept, the rest were not run.",
            err=True,
        )
        raise


def save_and_report(
    console: Console,
    container: Container,
    path: Path,
    results: Sequence[EvalResult],
    totals: dict[str, int],
) -> None:
    """
    Append the rows of one model, then print its count per suite, each
    followed by its margin line (sample size, range, truncated count).

    :param Console console: Where output goes.
    :param Container container: Supplies the atomic file writer.
    :param Path path: The CSV file.
    :param Sequence[EvalResult] results: The model's results.
    :param dict[str, int] totals: Items of each whole suite, by name.
    :returns: Nothing.
    :rtype: None
    :raises EvalCsvError: If the header is not a known one.
    :raises OSError: If the file cannot be written.
    """
    append_eval_results(path, results, container.write_file)
    for suite in SuiteChoice:
        scored = [r for r in results if r.suite == suite.value]
        if scored:
            line = rate_line(suite.value, pass_rate(scored))
            console.print(line, markup=False, highlight=False)
            note = margin_line(scored, totals[suite.value])
            console.print(note, markup=False, highlight=False)


def rate_line(suite: str, rate: Rate) -> str:
    """
    Describe a suite result on one line, with its range.

    :param str suite: The suite name.
    :param Rate rate: The pass rate and its range.
    :returns: Text such as "ifeval: 31/97 passed (32%, 95% range 23% to
        42%)".
    :rtype: str
    """
    return (
        f"{suite}: {rate.passes}/{rate.n} passed ({rate.rate:.0%}, "
        f"95% range {rate.low:.0%} to {rate.high:.0%})"
    )
