"""`crisol bench`: measure models with fixed prompts.

It sends each prompt of the bench file to each chosen model through the
real server, one model after another, prints the speeds and the VRAM in
use, appends one CSV row per prompt, and releases the GPU after each
model. `--presets` adds the presets of each base model, so they can be
compared next to it.

The file is ordered constants, then functions.
"""

from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Annotated, NoReturn

import typer
from rich.console import Console

from crisol.application.bench.results_csv import append_results
from crisol.application.bench.runner import (
    DEFAULT_REPEATS,
    BenchRunner,
)
from crisol.application.model_names import resolve_runtime_id
from crisol.bootstrap import Container, build_container
from crisol.config.bench_cases import load_bench_cases
from crisol.config.settings import ConfigError, Settings, load_settings
from crisol.domain.bench import BenchCase, BenchResult
from crisol.domain.errors import (
    ModelConfigError,
    ModelNotFound,
    ProviderError,
    ProviderUnavailable,
)
from crisol.domain.models import PRESET_SEPARATOR
from crisol.domain.ports import ModelRegistry
from crisol.entrypoints.cli.bench_report import report_command
from crisol.entrypoints.cli.common import (
    ProviderChoice,
    apply_provider,
    exit_with_error,
    think_option,
)
from crisol.entrypoints.cli.completion import complete_model

BENCH_HELP = "Measure a model's speed and VRAM with fixed prompts."

bench_app = typer.Typer(help=BENCH_HELP)
bench_app.command(
    name="report", help="Show the bench CSV as a table, read only."
)(report_command)


@bench_app.callback(invoke_without_command=True)
def bench_command(
    ctx: typer.Context,
    model: Annotated[
        list[str] | None,
        typer.Option(
            "--model",
            "-m",
            help="Registry alias or llama-swap model id; repeat to bench "
            "several, one after another. Default: the default model of "
            "the settings.",
            autocompletion=complete_model,
        ),
    ] = None,
    presets: Annotated[
        bool,
        typer.Option(
            "--presets",
            help="Also bench every preset of each given base model, as "
            "`<base>:<preset>`, after the base.",
        ),
    ] = False,
    provider: Annotated[
        ProviderChoice | None,
        typer.Option(help="Provider for this run, instead of the settings."),
    ] = None,
    repeat: Annotated[
        int,
        typer.Option(
            "--repeat",
            min=1,
            help="Measured requests per prompt, after one warmup.",
        ),
    ] = DEFAULT_REPEATS,
    think: Annotated[
        bool | None,
        typer.Option(
            "--think/--no-think",
            help="Turn thinking on or off for every prompt. Default: the "
            "`think` setting.",
        ),
    ] = None,
) -> None:
    """
    Run the bench, turning domain errors into a short message.

    This is the callback of the `bench` group: it runs unless a
    subcommand such as `report` was named.

    :param typer.Context ctx: The Typer context.
    :param list[str] | None model: Aliases or model ids, or None for the
        default.
    :param bool presets: Whether to add the presets of each base model.
    :param ProviderChoice | None provider: Provider override, or None.
    :param int repeat: Measured requests per prompt, at least 1.
    :param bool | None think: Thinking switch, or None for the setting.
    :returns: Nothing. Prints one line per prompt and the CSV path; on a
        domain error writes a message to standard error and exits with
        code 1. A failing model stops the run; earlier rows stay.
    :rtype: None
    :raises typer.Exit: With code 1 when a domain error happens.
    """
    if ctx.invoked_subcommand is not None:
        return
    try:
        run_bench(Console(), model or (), presets, provider, repeat, think)
    except (
        ProviderError,
        ConfigError,
        ModelConfigError,
        OSError,
    ) as error:
        fail(error)


def run_bench(
    console: Console,
    models: Sequence[str],
    presets: bool,
    provider: ProviderChoice | None,
    repeat: int = DEFAULT_REPEATS,
    think: bool | None = None,
) -> None:
    """
    Load the settings, run the prompts on each model, report and save.

    A name with a preset (`<base>:<preset>`) is checked before the first
    request. A plain name the registry does not know is used as a
    llama-swap id, with a warning on standard error, because llama-swap
    ids are not all in the registry; a llama-swap id that itself contains
    ":" is therefore read as a preset id. If a model fails, the
    run stops there: the rows already written stay in the CSV, the
    models after it are not tried, and the error is raised. Resuming
    is the user's choice, since the cause (a crash, memory) is likely to
    hit the next model too.

    :param Console console: Where output goes.
    :param Sequence[str] models: Aliases or model ids; empty means the
        default model of the settings.
    :param bool presets: Whether to add the presets of each base model.
    :param ProviderChoice | None provider: Provider override, or None.
    :param int repeat: Measured requests per prompt, at least 1.
    :param bool | None think: Thinking switch, or None for the setting.
    :returns: Nothing.
    :rtype: None
    :raises ProviderError: If the provider fails.
    :raises ConfigError: If the settings or the prompts are invalid.
    :raises ModelConfigError: If the llama-swap file cannot be read.
    :raises ModelNotFound: If a name with a preset is unknown.
    :raises OSError: If the CSV cannot be written.
    """
    settings = apply_provider(load_settings(), provider)
    warn_if_runtime_is_fake(settings)
    cases = load_bench_cases(settings.bench_prompts)
    container = build_container(settings)
    names = tuple(models) or (settings.default_model,)
    model_ids = resolve_model_ids(container.registry, names, presets)
    saved: list[BenchResult] = []

    def record(result: BenchResult) -> None:
        report_and_save(console, settings, result, container.write_file)
        saved.append(result)

    if think is None:
        think = think_option(settings.think)
    runner = make_runner(container, think, repeat)
    for position, model_id in enumerate(model_ids, start=1):
        announce(console, model_id, position, len(model_ids))
        run_entry(runner, model_id, cases, record, len(model_ids))
    summarize(console, settings, saved)


def resolve_model_ids(
    registry: ModelRegistry, names: Sequence[str], presets: bool
) -> tuple[str, ...]:
    """
    Turn the names into the runtime ids to bench, checking all of them.

    :param ModelRegistry registry: The model catalog.
    :param Sequence[str] names: Aliases or ids, in the order given.
    :param bool presets: Whether to add each base's presets after it.
        A name that already has a preset is not expanded.
    :returns: The ids without repeats, in first-seen order.
    :rtype: tuple[str, ...]
    :raises ModelNotFound: If a name with a preset is unknown.
    """
    ids: list[str] = []
    for name in names:
        model_id = resolve_model_id(registry, name)
        ids.append(model_id)
        if presets and PRESET_SEPARATOR not in name:
            ids.extend(expand_presets(registry, model_id))
    return tuple(dict.fromkeys(ids))


def expand_presets(registry: ModelRegistry, model_id: str) -> list[str]:
    """
    List the preset ids of a base model, warning when there are none.

    :param ModelRegistry registry: The model catalog.
    :param str model_id: The runtime id of the base model.
    :returns: The preset ids, possibly empty.
    :rtype: list[str]
    """
    found = preset_ids(registry, model_id)
    if not found:
        typer.echo(f"warning: no presets found for {model_id}", err=True)
    return found


def preset_ids(registry: ModelRegistry, model_id: str) -> list[str]:
    """
    List the `<base>:<preset>` ids of a base model.

    :param ModelRegistry registry: The model catalog.
    :param str model_id: The runtime id of the base model.
    :returns: The preset ids, empty when the registry does not know the
        model (a plain llama-swap id) or it has no presets.
    :rtype: list[str]
    """
    return [
        f"{spec.runtime_id}{PRESET_SEPARATOR}{preset.name}"
        for spec in registry.list()
        if spec.runtime_id == model_id
        for preset in spec.presets
    ]


def announce(
    console: Console, model_id: str, position: int, total: int
) -> None:
    """
    Print which model starts, when there is more than one.

    :param Console console: Where output goes.
    :param str model_id: The runtime id about to run.
    :param int position: Its place, starting at 1.
    :param int total: How many models will run.
    :returns: Nothing.
    :rtype: None
    """
    if total > 1:
        line = f"{model_id} ({position} of {total})"
        console.print(line, markup=False, highlight=False)


def run_entry(
    runner: BenchRunner,
    model_id: str,
    cases: Sequence[BenchCase],
    record: Callable[[BenchResult], None],
    total: int,
) -> None:
    """
    Run one model; on failure name it when several were requested.

    :param BenchRunner runner: The runner.
    :param str model_id: The runtime id.
    :param Sequence[BenchCase] cases: The prompts.
    :param Callable[[BenchResult], None] record: Called per result.
    :param int total: How many models were requested.
    :returns: Nothing.
    :rtype: None
    :raises ProviderError: If the model fails; it is raised again after
        a line on standard error says which model stopped the run.
    :raises ModelConfigError: If the model config cannot be read.
    """
    try:
        runner.run(model_id, cases, record)
    except (ProviderError, ModelConfigError):
        if total > 1:
            typer.echo(
                f"bench stopped at {model_id}; rows of the earlier "
                "models are kept, the rest were not run.",
                err=True,
            )
        raise


def warn_if_runtime_is_fake(settings: Settings) -> None:
    """
    Warn when a real server is measured through the fake runtime.

    The fake runtime has no launch command, gives a made-up GPU reading
    through the fake hardware and unloads nothing, so the run would look
    real and not be.

    :param Settings settings: Supplies `provider` and `runtime`.
    :returns: Nothing. Writes a line to standard error when the provider
        is real and the runtime is the fake one.
    :rtype: None
    """
    if settings.provider == "openai_compat" and settings.runtime == "fake":
        warning = (
            "warning: the provider is real but the runtime is fake, so the "
            "fingerprint is 'unknown', VRAM is not measured and models are "
            "not unloaded. Set `runtime: llamaswap` and `hardware: "
            "nvidia-smi` for a real run."
        )
        typer.echo(warning, err=True)


def make_runner(
    container: Container, think: bool | None, repeats: int
) -> BenchRunner:
    """
    Wire the runner with the ports it needs.

    :param Container container: The wired ports.
    :param bool | None think: The thinking switch for every prompt.
    :param int repeats: Measured requests per prompt, at least 1.
    :returns: The runner.
    :rtype: BenchRunner
    """
    return BenchRunner(
        container.provider,
        container.runtime,
        container.hardware,
        container.model_config,
        think=think,
        repeats=repeats,
    )


def resolve_model_id(registry: ModelRegistry, name: str) -> str:
    """
    Turn an alias into its runtime id, or take the name as the id.

    llama-swap ids are the keys of its file, such as `code-moe`, and the
    registry does not list them all, so an unknown plain name is used as
    given, with a warning on standard error so a typo is not silent. A
    name with a preset (`<base>:<preset>`) is checked: the base and the
    preset must exist, so a typo fails before any request. A llama-swap
    id that contains ":" is treated as a preset id too.

    :param ModelRegistry registry: The model catalog.
    :param str name: An alias or a runtime model id.
    :returns: The runtime model id.
    :rtype: str
    :raises ModelNotFound: If a name with a preset names an unknown base
        or preset; the message lists the known presets.
    """
    try:
        return resolve_runtime_id(registry, name)
    except ModelNotFound:
        if PRESET_SEPARATOR in name:
            raise
        warning = (
            f"warning: {name} is not in the registry; using it as a "
            "llama-swap model id"
        )
        typer.echo(warning, err=True)
        return name


def report_and_save(
    console: Console,
    settings: Settings,
    result: BenchResult,
    write_file: Callable[[Path, str], object],
) -> None:
    """
    Print one result and append its row, so a later failure keeps it.

    :param Console console: Where output goes.
    :param Settings settings: Supplies `bench_csv`.
    :param BenchResult result: The finished case.
    :param Callable[[Path, str], object] write_file: The atomic writer for
        the CSV migration.
    :returns: Nothing.
    :rtype: None
    :raises OSError: If the file cannot be written.
    """
    console.print(format_result(result), markup=False, highlight=False)
    append_results(settings.bench_csv, [result], write_file)


def summarize(
    console: Console, settings: Settings, results: list[BenchResult]
) -> None:
    """
    Say how many rows went to the CSV and where.

    :param Console console: Where output goes.
    :param Settings settings: Supplies `bench_csv`.
    :param list[BenchResult] results: The rows already appended.
    :returns: Nothing.
    :rtype: None
    """
    message = f"{len(results)} rows appended to {settings.bench_csv}"
    console.print(message, markup=False, highlight=False, soft_wrap=True)


def format_result(result: BenchResult) -> str:
    """
    Describe a result on one line, with "n/a" for unknown values.

    :param BenchResult result: The result.
    :returns: Text such as "short: 20.5 tok/s generation, 100.0 tok/s
        prompt, 0.25 s prompt eval, 0.40 s to first token, 4321 MiB VRAM".
        "Prompt eval" is the server's prompt processing time; "to first
        token" is the wall time from the request to the first text.
    :rtype: str
    """
    timings = result.timings
    parts = [
        f"{show(timings.gen_tps, '.1f')} tok/s generation",
        f"{show(timings.prompt_tps, '.1f')} tok/s prompt",
        f"{show(timings.ttft_seconds, '.2f')} s prompt eval",
        f"{show(result.wall_ttft_s, '.2f')} s to first token",
        f"{show(result.vram_after_case_mb, 'd')} MiB VRAM",
    ]
    return f"{result.case}: " + ", ".join(parts)


def show(value: float | int | None, spec: str) -> str:
    """
    Format a number, or "n/a" when it is unknown.

    :param float | int | None value: The number.
    :param str spec: A format specification such as ".1f".
    :returns: The text.
    :rtype: str
    """
    return "n/a" if value is None else format(value, spec)


def fail(error: Exception) -> NoReturn:
    """
    Print a short message on standard error and exit with code 1.

    :param Exception error: The domain error to report.
    :returns: Never.
    :rtype: NoReturn
    :raises typer.Exit: Always, with code 1.
    """
    message = str(error)
    if isinstance(error, ProviderUnavailable):
        hint = "Hint: run `crisol doctor` to check the server."
        message = f"{message}\n{hint}"
    exit_with_error(message)
