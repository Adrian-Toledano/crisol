"""`crisol model list|show|pull`: the models of `models.yaml`.

`list` prints one row per base model and per preset, with whether its file
is on disk. `show <id>` prints one model's effective parameters and the
numbers `crisol bench` saved for it. Both only read. `pull <id>` checks
that the model fits the VRAM, then downloads its file.

The file is ordered constants, then functions.
"""

from collections.abc import Iterator
from typing import Annotated

import typer

from crisol.application.bench.results_csv import BenchCsvError, read_results
from crisol.application.model_catalog import file_state, find_entry
from crisol.application.model_list import render_list
from crisol.application.model_pull import (
    PullError,
    PullPlan,
    format_progress,
    parse_size,
    percent_of,
    plan_pull,
    refusal,
    render_plan,
)
from crisol.application.model_show import render_show
from crisol.bootstrap import (
    build_hardware,
    build_header_parser,
    build_model_catalog,
    build_model_store,
)
from crisol.config.settings import ConfigError, Settings, load_settings
from crisol.domain.errors import InvalidGguf, ModelNotFound, ModelStoreError
from crisol.domain.model_files import ModelSource, Progress
from crisol.domain.model_ids import ModelId
from crisol.domain.models import ModelSpec, SharedSettings
from crisol.domain.ports import ModelStore
from crisol.entrypoints.cli.common import exit_with_error

MODEL_HELP = "List, show and pull the models of config/models.yaml."
MIB = 1024**2

model_app = typer.Typer(no_args_is_help=True, help=MODEL_HELP)


@model_app.command(name="list")
def list_command() -> None:
    """
    List every model and preset, and whether its file is on disk.

    :returns: Nothing. Prints a table; on a problem writes a message to
        standard error and exits with code 1.
    :rtype: None
    :raises typer.Exit: With code 1 when the settings or the models file
        are invalid or the models directory cannot be read.
    """
    try:
        settings = load_settings()
        catalog = build_model_catalog(settings)
        files = build_model_store(settings).files()
    except (ConfigError, OSError) as error:
        exit_with_error(str(error))
    typer.echo(render_list(catalog, files))


@model_app.command(name="show")
def show_command(
    model: Annotated[
        str,
        typer.Argument(
            help="Full model id: a base such as qwen3-8b-q4_k_m, or "
            "base:preset such as qwen3-8b-q4_k_m:long."
        ),
    ],
) -> None:
    """
    Show one model's parameters and its bench numbers.

    :param str model: The full id, `<base>` or `<base>:<preset>`.
    :returns: Nothing. Prints the parameters and the bench lines; on a
        problem writes a message to standard error and exits with code 1.
    :rtype: None
    :raises typer.Exit: With code 1 for a malformed or unknown id, invalid
        settings or models file, or an unreadable bench file or models
        directory.
    """
    try:
        model_id = ModelId.parse(model)
        settings = load_settings()
        catalog = build_model_catalog(settings)
        spec = find_entry(catalog, model_id)
        files = build_model_store(settings).files()
        results = read_results(settings.bench_csv)
    except ModelNotFound:
        exit_with_error(
            f"unknown model {model!r}. Run 'crisol model list' to see the ids."
        )
    except (ValueError, ConfigError, BenchCsvError, OSError) as error:
        exit_with_error(str(error))
    state = file_state(spec, files)
    typer.echo(render_show(spec, catalog.shared, state, results))


@model_app.command(name="pull")
def pull_command(
    model: Annotated[
        str,
        typer.Argument(
            help="Full model id, `<base>` or `<base>:<preset>`. The model "
            "needs a `source` in config/models.yaml."
        ),
    ],
    force: Annotated[
        bool,
        typer.Option(
            "--force",
            help="Download even if the model does not fit (for example "
            "for another machine), or if the fit cannot be checked.",
        ),
    ] = False,
    dry_run: Annotated[
        bool,
        typer.Option("--dry-run", help="Check the fit and download nothing."),
    ] = False,
    vram: Annotated[
        str | None,
        typer.Option(
            "--vram",
            help="Check against this VRAM instead of the detected one, "
            "for example 8GiB or 12288MiB.",
        ),
    ] = None,
) -> None:
    """
    Check that a model fits the VRAM, then download its file.

    :param str model: The full id.
    :param bool force: Download although the model does not fit.
    :param bool dry_run: Check only; download nothing.
    :param str | None vram: A size such as `8GiB`, or None to detect it.
    :returns: Nothing. Prints the check, then the download progress; on a
        problem writes a message to standard error and exits with code 1.
    :rtype: None
    :raises typer.Exit: With code 1 for an unknown id, a model without a
        source, a bad size, no VRAM to check against, a model that does
        not fit without --force, or any store failure.
    """
    try:
        run_pull(model, force, dry_run, vram)
    except ModelNotFound:
        exit_with_error(
            f"unknown model {model!r}. Run 'crisol model list' to see the ids."
        )
    except (PullError, ValueError, ConfigError, ModelStoreError, OSError) as e:
        exit_with_error(str(e))


def run_pull(model: str, force: bool, dry_run: bool, vram: str | None) -> None:
    """
    Check the fit, print it, refuse or download.

    :param str model: The full id.
    :param bool force: Download although the model does not fit.
    :param bool dry_run: Check only; download nothing.
    :param str | None vram: A size such as `8GiB`, or None to detect it.
    :returns: Nothing.
    :rtype: None
    :raises ModelNotFound: If the id is not registered.
    :raises PullError: If the pull cannot or must not go on.
    :raises ValueError: For a malformed id, size or cache type.
    :raises ConfigError: If the settings or the models file are invalid.
    :raises ModelStoreError: For any store failure.
    """
    settings = load_settings()
    catalog = build_model_catalog(settings)
    spec = find_entry(catalog, ModelId.parse(model))
    store = build_model_store(settings)
    available = available_bytes(settings, vram)
    plan = make_plan(store, spec, catalog.shared, available, force)
    if plan is not None:
        typer.echo(render_plan(plan))
        stop_if_refused(plan, force)
    if not dry_run and spec.source is not None:
        show_progress(store.download(spec.source), spec.source)


def available_bytes(settings: Settings, vram: str | None) -> int:
    """
    Give the VRAM to check against: --vram, else the first GPU's total.

    :param Settings settings: Supplies `hardware`.
    :param str | None vram: The --vram text, or None.
    :returns: Bytes.
    :rtype: int
    :raises ValueError: If the --vram text is not a size.
    :raises PullError: If there is no --vram and no GPU is detected.
    """
    if vram is not None:
        return parse_size(vram)
    gpus = build_hardware(settings).detect().gpus
    if not gpus:
        raise PullError(
            f"no GPU detected (hardware is {settings.hardware!r}); pass "
            "--vram <size>, for example --vram 8GiB"
        )
    return gpus[0].vram_total_mb * MIB


def make_plan(
    store: ModelStore,
    spec: ModelSpec,
    shared: SharedSettings,
    available: int,
    force: bool,
) -> PullPlan | None:
    """
    Plan the pull; with --force, an unreadable header skips the check.

    :param ModelStore store: Where the source is read.
    :param ModelSpec spec: The model.
    :param SharedSettings shared: The file's shared block.
    :param int available: The VRAM to check against, in bytes.
    :param bool force: True when the user passed --force.
    :returns: The plan, or None when --force skipped the check.
    :rtype: PullPlan | None
    :raises InvalidGguf: If the header is unreadable and force is off.
    """
    try:
        return plan_pull(store, build_header_parser(), spec, shared, available)
    except InvalidGguf as error:
        if not force:
            raise
        typer.echo(f"warning: {error}; fit check skipped (--force)")
        return None


def stop_if_refused(plan: PullPlan, force: bool) -> None:
    """
    Stop the pull when the model does not fit and --force is off.

    :param PullPlan plan: The plan, already printed.
    :param bool force: True when the user passed --force.
    :returns: Nothing.
    :rtype: None
    :raises PullError: If the model does not fit and force is off.
    """
    message = refusal(plan, force)
    if message is not None:
        raise PullError(message)


def show_progress(updates: Iterator[Progress], source: ModelSource) -> None:
    """
    Print a line each time the whole percent changes, then a summary.

    :param Iterator[Progress] updates: The download, read to its end.
    :param ModelSource source: What is being downloaded.
    :returns: Nothing.
    :rtype: None
    """
    shown = -1
    for update in updates:
        if percent_of(update) != shown:
            shown = percent_of(update)
            typer.echo(f"\r{format_progress(update)}", nl=False)
    typer.echo(f"\ndownloaded {source.file}")
