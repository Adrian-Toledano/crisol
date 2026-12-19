"""`crisol bench`: measure a model with fixed prompts.

It sends each prompt of the bench file to one model through the real
server, prints the speeds and the VRAM in use, appends one CSV row per
prompt, and releases the GPU at the end.

The file is ordered constants, then functions.
"""

from typing import Annotated, NoReturn

import typer
from rich.console import Console

from crisol.application.bench.results_csv import append_results
from crisol.application.bench.runner import (
    DEFAULT_REPEATS,
    PRESET_SEPARATOR,
    BenchRunner,
)
from crisol.application.model_names import resolve_runtime_id
from crisol.bootstrap import Container, build_container
from crisol.config.bench_cases import load_bench_cases
from crisol.config.settings import ConfigError, Settings, load_settings
from crisol.domain.bench import BenchResult
from crisol.domain.errors import (
    ModelConfigError,
    ModelNotFound,
    ProviderError,
    ProviderUnavailable,
)
from crisol.domain.ports import ModelRegistry
from crisol.entrypoints.cli.common import (
    ProviderChoice,
    apply_provider,
    exit_with_error,
    think_option,
)
from crisol.entrypoints.cli.completion import complete_model

BENCH_HELP = "Measure a model's speed and VRAM with fixed prompts."


def bench_command(
    model: Annotated[
        str | None,
        typer.Option(
            "--model",
            "-m",
            help="Registry alias or llama-swap model id. Default: the "
            "default model of the settings.",
            autocompletion=complete_model,
        ),
    ] = None,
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

    :param str | None model: Alias or model id, or None for the default.
    :param ProviderChoice | None provider: Provider override, or None.
    :param int repeat: Measured requests per prompt, at least 1.
    :param bool | None think: Thinking switch, or None for the setting.
    :returns: Nothing. Prints one line per prompt and the CSV path; on a
        domain error writes a message to standard error and exits with
        code 1.
    :rtype: None
    :raises typer.Exit: With code 1 when a domain error happens.
    """
    try:
        run_bench(Console(), model, provider, repeat, think)
    except (
        ProviderError,
        ConfigError,
        ModelConfigError,
        OSError,
    ) as error:
        fail(error)


def run_bench(
    console: Console,
    model: str | None,
    provider: ProviderChoice | None,
    repeat: int = DEFAULT_REPEATS,
    think: bool | None = None,
) -> None:
    """
    Load the settings, run the prompts, report and save.

    :param Console console: Where output goes.
    :param str | None model: Alias or model id, or None for the default.
    :param ProviderChoice | None provider: Provider override, or None.
    :param int repeat: Measured requests per prompt, at least 1.
    :param bool | None think: Thinking switch, or None for the setting.
    :returns: Nothing.
    :rtype: None
    :raises ProviderError: If the provider fails.
    :raises ConfigError: If the settings or the prompts are invalid.
    :raises ModelConfigError: If the llama-swap file cannot be read.
    :raises OSError: If the CSV cannot be written.
    """
    settings = apply_provider(load_settings(), provider)
    warn_if_runtime_is_fake(settings)
    cases = load_bench_cases(settings.bench_prompts)
    container = build_container(settings)
    model_id = resolve_model_id(
        container.registry, model or settings.default_model
    )
    saved: list[BenchResult] = []

    def record(result: BenchResult) -> None:
        report_and_save(console, settings, result)
        saved.append(result)

    if think is None:
        think = think_option(settings.think)
    runner = make_runner(container, think, repeat)
    runner.run(model_id, cases, record)
    summarize(console, settings, saved)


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
    given. A name with a preset (`<base>:<preset>`) is checked: the base
    and the preset must exist, so a typo fails before any request.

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
        return name


def report_and_save(
    console: Console, settings: Settings, result: BenchResult
) -> None:
    """
    Print one result and append its row, so a later failure keeps it.

    :param Console console: Where output goes.
    :param Settings settings: Supplies `bench_csv`.
    :param BenchResult result: The finished case.
    :returns: Nothing.
    :rtype: None
    :raises OSError: If the file cannot be written.
    """
    console.print(format_result(result), markup=False, highlight=False)
    append_results(settings.bench_csv, [result])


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
