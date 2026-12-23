"""`crisol model pull`: check that a model fits, show its licence, download.

`pull <id>` reads the GGUF header, checks the model against the VRAM (or
the RAM on the CPU backend), prints the plan and the licence, asks to
continue, then downloads the file with progress. `--dry-run` stops after
the check and `--force` skips it. The command is registered on `model_app`
by `model.py`.

The file is ordered constants, then functions.
"""

import sys
from collections.abc import Iterator
from typing import Annotated

import typer

from crisol.application.model_catalog import find_entry
from crisol.application.model_pull import (
    PullError,
    PullPlan,
    format_progress,
    parse_size,
    percent_of,
    plan_pull,
    provider_spec,
    pullable_source,
    read_licence,
    refusal,
    render_licences,
    render_plan,
    unpinned_warning,
)
from crisol.bootstrap.models import (
    build_header_parser,
    build_model_catalog,
    build_model_store,
)
from crisol.bootstrap.ports import build_hardware
from crisol.config.settings import Settings, load_settings
from crisol.domain.errors import (
    ConfigError,
    InvalidGguf,
    ModelNotFound,
    ModelStoreError,
)
from crisol.domain.model_files import (
    HUGGING_FACE,
    PROVIDERS,
    ModelSource,
    Progress,
)
from crisol.domain.model_ids import ModelId
from crisol.domain.models import ModelSpec, SharedSettings
from crisol.domain.ports import ModelStore
from crisol.domain.sizes import MIB
from crisol.entrypoints.cli.common import exit_with_error
from crisol.entrypoints.cli.completion import complete_model


def pull_command(
    model: Annotated[
        str,
        typer.Argument(
            autocompletion=complete_model,
            help="Full model id, `<base>` or `<base>:<preset>`. The model "
            "needs a `source` in config/models.yaml.",
        ),
    ],
    force: Annotated[
        bool,
        typer.Option(
            "--force",
            help="Download even if the model does not fit (for example "
            "for another machine), or if the fit cannot be checked. "
            "Without --vram it skips the check and needs no GPU.",
        ),
    ] = False,
    dry_run: Annotated[
        bool,
        typer.Option(
            "--dry-run",
            help="Check the fit and download nothing. Needs a GPU or "
            "--vram, unless --force skips the check.",
        ),
    ] = False,
    vram: Annotated[
        str | None,
        typer.Option(
            "--vram",
            help="Check against this VRAM instead of the detected one, "
            "for example 8GiB or 12288MiB. On the CPU backend it "
            "replaces the detected total RAM (80 percent of it is the "
            "budget).",
        ),
    ] = None,
    yes: Annotated[
        bool,
        typer.Option(
            "--yes",
            help="Do not ask to continue after the licence is shown "
            "(needed without a terminal).",
        ),
    ] = False,
    provider: Annotated[
        str | None,
        typer.Option(
            "--provider",
            help="Where to download from: huggingface or modelscope. "
            "Overrides the `model_provider` setting for this pull. There "
            "is no automatic fallback.",
        ),
    ] = None,
) -> None:
    """
    Check that a model fits the VRAM, show its licence, then download it.

    :param str model: The full id.
    :param bool force: Download although the model does not fit.
    :param bool dry_run: Check only; download nothing.
    :param str | None vram: A size such as `8GiB`, or None to detect it.
    :param bool yes: Do not ask to continue after the licence.
    :param str | None provider: `huggingface` or `modelscope`, or None for
        the `model_provider` setting.
    :returns: Nothing. Prints the check and the licence, asks to continue
        (unless --yes or --dry-run), then prints the download progress; on
        a problem, or when the answer is no, writes a message to standard
        error and exits with code 1.
    :rtype: None
    :raises typer.Exit: With code 1 for an unknown id, a model without a
        source, a bad size, no VRAM to check against, a model that does
        not fit without --force, a "no" to the question, or any store
        failure.
    """
    try:
        run_pull(model, force, dry_run, vram, yes, provider)
    except ModelNotFound:
        exit_with_error(
            f"unknown model {model!r}. Run 'crisol model list' to see the ids."
        )
    except (PullError, ValueError, ConfigError, ModelStoreError, OSError) as e:
        exit_with_error(str(e))


def run_pull(
    model: str,
    force: bool,
    dry_run: bool,
    vram: str | None,
    yes: bool,
    provider: str | None = None,
) -> None:
    """
    Check the fit, print it, show the licence, then refuse or download.

    :param str model: The full id.
    :param bool force: Download although the model does not fit.
    :param bool dry_run: Check only; download nothing.
    :param str | None vram: A size such as `8GiB`, or None to detect it.
    :param bool yes: Do not ask to continue after the licence.
    :param str | None provider: `huggingface` or `modelscope`, or None for
        the `model_provider` setting.
    :returns: Nothing.
    :rtype: None
    :raises ModelNotFound: If the id is not registered.
    :raises PullError: If the pull cannot or must not go on, the provider
        is unknown, or the user answered no to the question.
    :raises ValueError: For a malformed id, size or cache type.
    :raises ConfigError: If the settings or the models file are invalid.
    :raises ModelStoreError: For any store failure.
    """
    settings = load_settings()
    chosen = chosen_provider(settings, provider)
    catalog = build_model_catalog(settings)
    original = find_entry(catalog, ModelId.parse(model))
    spec = provider_spec(original, chosen)
    store = build_model_store(settings, chosen)
    source = pullable_source(spec)
    available = (
        None if skips_check(force, vram) else available_bytes(settings, vram)
    )
    plan = make_plan(
        store,
        spec,
        catalog.shared,
        available,
        force,
        settings.backend == "cpu",
    )
    if plan is not None:
        typer.echo(render_plan(plan))
        stop_if_refused(plan, force)
    warning = unpinned_warning(chosen, original)
    if warning is not None:
        typer.echo(warning)
    typer.echo(show_licences(settings, chosen, store, spec, original))
    if dry_run:
        return
    stop_unless_confirmed(yes)
    show_progress(store.download(source), source)


def chosen_provider(settings: Settings, provider: str | None) -> str:
    """
    Pick the provider: `--provider`, else the `model_provider` setting.

    :param Settings settings: Supplies `model_provider`.
    :param str | None provider: The `--provider` text, or None.
    :returns: A name of `PROVIDERS`.
    :rtype: str
    :raises PullError: If the text is not a provider; the message lists
        the valid ones.
    """
    name = provider or settings.model_provider
    if name not in PROVIDERS:
        known = " or ".join(PROVIDERS)
        raise PullError(f"unknown provider {name!r}: use {known}")
    return name


def show_licences(
    settings: Settings,
    provider: str,
    store: ModelStore,
    spec: ModelSpec,
    original: ModelSpec,
) -> str:
    """
    Read the licence of the provider's card and, for a mirror, the
    original's from Hugging Face, and render them.

    :param Settings settings: Builds the Hugging Face store for a mirror.
    :param str provider: The provider of this pull.
    :param ModelStore store: The provider's store.
    :param ModelSpec spec: The model with the provider's source.
    :param ModelSpec original: The model with its Hugging Face source.
    :returns: The text to print.
    :rtype: str
    """
    shown = read_licence(store, pullable_source(spec))
    if provider == HUGGING_FACE:
        return render_licences(provider, shown, None)
    hugging_face = build_model_store(settings, HUGGING_FACE)
    found = read_licence(hugging_face, pullable_source(original))
    return render_licences(provider, shown, found)


def skips_check(force: bool, vram: str | None) -> bool:
    """
    Tell whether the fit check is skipped: --force with no --vram.

    :param bool force: True when the user passed --force.
    :param str | None vram: The --vram text, or None.
    :returns: True when there is nothing to check against and the user
        accepted that, so no GPU is looked for.
    :rtype: bool
    """
    return force and vram is None


def available_bytes(settings: Settings, vram: str | None) -> int:
    """
    Give the memory to check against: --vram, else the first GPU's total
    VRAM, or with `backend: cpu` the total system RAM.

    :param Settings settings: Supplies `hardware` and `backend`.
    :param str | None vram: The --vram text, or None.
    :returns: Bytes.
    :rtype: int
    :raises ValueError: If the --vram text is not a size.
    :raises PullError: If there is no --vram and no GPU is detected (or,
        on the CPU backend, the RAM cannot be read).
    """
    if vram is not None:
        return parse_size(vram)
    profile = build_hardware(settings).detect()
    if settings.backend == "cpu":
        return ram_bytes(profile.ram_total_mb)
    gpus = profile.gpus
    if not gpus:
        raise PullError(
            f"no GPU detected (hardware is {settings.hardware!r}); pass "
            "--vram <size>, for example --vram 8GiB"
        )
    return gpus[0].vram_total_mb * MIB


def ram_bytes(ram_total_mb: int) -> int:
    """
    Turn the detected RAM into bytes for the fit check.

    :param int ram_total_mb: Total RAM in MiB; 0 means unreadable.
    :returns: Bytes.
    :rtype: int
    :raises PullError: If the RAM could not be read.
    """
    if ram_total_mb < 1:
        raise PullError(
            "system RAM could not be read; pass --vram <size> to say how "
            "much memory the model may use"
        )
    return ram_total_mb * MIB


def make_plan(
    store: ModelStore,
    spec: ModelSpec,
    shared: SharedSettings,
    available: int | None,
    force: bool,
    on_cpu: bool = False,
) -> PullPlan | None:
    """
    Plan the pull; with --force, an unreadable header skips the check.

    :param ModelStore store: Where the source is read.
    :param ModelSpec spec: The model.
    :param SharedSettings shared: The file's shared block.
    :param int | None available: The VRAM to check against, in bytes;
        None when --force skips the check without --vram.
    :param bool force: True when the user passed --force.
    :param bool on_cpu: True for the CPU backend: `available` is RAM.
    :returns: The plan, or None when --force skipped the check.
    :rtype: PullPlan | None
    :raises InvalidGguf: If the header is unreadable and force is off.
    """
    if available is None:
        typer.echo("fit check skipped (--force without --vram)")
        return None
    try:
        return plan_pull(
            store,
            build_header_parser(),
            spec,
            shared,
            available,
            on_cpu=on_cpu,
        )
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


def stop_unless_confirmed(yes: bool) -> None:
    """
    Ask whether to download, unless --yes was passed.

    :param bool yes: True when the user passed --yes.
    :returns: Nothing.
    :rtype: None
    :raises PullError: If the answer is no, or there is no answer because
        the input ended (typer raises Abort, which is caught here).
    """
    if yes:
        return
    try:
        agreed = typer.confirm("Continue with the download?", default=False)
    except typer.Abort:
        agreed = False
    if not agreed:
        raise PullError("stopped at the licence: nothing was downloaded")


def show_progress(updates: Iterator[Progress], source: ModelSource) -> None:
    """
    Print the download progress, then a summary.

    On a terminal one line is redrawn each time the whole percent changes.
    Otherwise (a pipe or a log) a line with a newline is printed each time
    the percent enters a new tenth.

    :param Iterator[Progress] updates: The download, read to its end.
    :param ModelSource source: What is being downloaded.
    :returns: Nothing.
    :rtype: None
    """
    on_terminal = sys.stdout.isatty()
    step = 1 if on_terminal else 10
    shown = -1
    for update in updates:
        bucket = percent_of(update) // step
        if bucket != shown:
            shown = bucket
            line = format_progress(update)
            if on_terminal:
                typer.echo(f"\r{line}", nl=False)
            else:
                typer.echo(line)
    lead = "\n" if on_terminal else ""
    typer.echo(f"{lead}downloaded {source.file}")
