"""`crisol model list|show|pull|add|set|remove|apply`: the registry.

`list` prints one row per base model and per preset, with whether its file
is on disk, and says when the llama-swap config is out of date. `show <id>`
prints one model's effective parameters and the numbers `crisol bench`
saved for it. Both only read. `pull <id>` checks
that the model fits the VRAM, then downloads its file. `add <id>`, `set
<id>` and `remove <id>` edit `models.yaml` only (remove can also delete a
model's file, and refuses to while the model is loaded); none of them
touches the llama-swap config, because writing it unloads the running
model (ADR-0024). `apply` generates the llama-swap config from `models.yaml`
and asks first when that would unload a running model.

The file is ordered constants, then functions.
"""

import sys
from collections.abc import Iterator
from typing import Annotated

import typer

from crisol.application.bench.results_csv import BenchCsvError, read_results
from crisol.application.model_apply import (
    config_state,
    render_apply_report,
    render_config_state,
    run_apply,
)
from crisol.application.model_catalog import file_state, find_entry
from crisol.application.model_edit import (
    EditOptions,
    EditRequest,
    ModelEditError,
    render_report,
    run_edit,
)
from crisol.application.model_list import render_list
from crisol.application.model_pull import (
    PullError,
    PullPlan,
    format_progress,
    parse_size,
    percent_of,
    plan_pull,
    pullable_source,
    read_licence,
    refusal,
    render_licence_notice,
    render_plan,
)
from crisol.application.model_remove import (
    RemoveRequest,
    RemoveScope,
    render_remove_report,
    run_remove,
)
from crisol.application.model_show import render_show
from crisol.bootstrap.models import (
    build_apply_tools,
    build_edit_tools,
    build_header_parser,
    build_model_catalog,
    build_model_store,
    build_remove_tools,
)
from crisol.bootstrap.ports import build_hardware
from crisol.config.settings import Settings, load_settings
from crisol.domain.errors import (
    ConfigError,
    InvalidGguf,
    ModelNotFound,
    ModelStoreError,
)
from crisol.domain.model_files import ModelSource, Progress
from crisol.domain.model_ids import ModelId
from crisol.domain.models import ModelRole, ModelSpec, SharedSettings
from crisol.domain.ports import ModelStore
from crisol.domain.sizes import MIB
from crisol.entrypoints.cli.common import exit_with_error
from crisol.entrypoints.cli.completion import complete_model
from crisol.entrypoints.cli.help_texts import MODEL_HELP
from crisol.entrypoints.cli.model_route import route_command

model_app = typer.Typer(no_args_is_help=True, help=MODEL_HELP)
model_app.command(
    name="route",
    help="Show which model the routing rules pick, without sending anything.",
)(route_command)


AliasOption = Annotated[
    str | None,
    typer.Option("--alias", help="Short name (base model only)."),
]
FileOption = Annotated[
    str | None,
    typer.Option(
        "--file",
        help="GGUF path under the models dir (base model only). Defaults "
        "to --source-file when adding.",
    ),
]
RepoOption = Annotated[
    str | None,
    typer.Option(
        "--repo", help="Source repository for 'model pull' (base only)."
    ),
]
SourceFileOption = Annotated[
    str | None,
    typer.Option(
        "--source-file",
        help="File name inside the source repository (defaults to --file).",
    ),
]
RevisionOption = Annotated[
    str | None,
    typer.Option("--revision", help="Source branch, tag or commit."),
]
CtxSizeOption = Annotated[
    int | None,
    typer.Option("--ctx-size", min=1, help="Context length in tokens."),
]
FlagOption = Annotated[
    list[str] | None,
    typer.Option(
        "--flag",
        help="A raw llama-server flag, for example --flag '--n-cpu-moe 28'. "
        "Repeat it for several. When given, it replaces the current flags.",
    ),
]
RoleOption = Annotated[
    list[ModelRole] | None,
    typer.Option(
        "--role",
        help="A role (chat, code, critic); repeat for several. Base "
        "only; a new model is chat by default.",
    ),
]
TtlOption = Annotated[
    int | None,
    typer.Option("--ttl", min=1, help="Idle seconds before unloading."),
]


@model_app.command(name="list")
def list_command() -> None:
    """
    List every model and preset, and whether its file is on disk.

    The `default_model` is listed first and marked `(default)`.

    :returns: Nothing. Prints a table, then a line when the llama-swap
        config is out of date or missing; on a problem writes a message to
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
    typer.echo(render_list(catalog, files, settings.default_model))
    report_config_state(settings)


def report_config_state(settings: Settings) -> None:
    """
    Say when the llama-swap config does not match `models.yaml`.

    A config that cannot be checked is reported on standard error and does
    not change the exit code: the table above is still right.

    :param Settings settings: Supplies the files.
    :returns: Nothing. Prints a line, or nothing when the config is up to
        date.
    :rtype: None
    """
    try:
        state = config_state(build_apply_tools(settings))
    except (ModelEditError, ValueError, ConfigError, OSError) as error:
        typer.echo(f"llama-swap config not checked: {error}", err=True)
        return
    line = render_config_state(state, settings.llama_swap_config)
    if line is not None:
        typer.echo(line)


@model_app.command(name="show")
def show_command(
    model: Annotated[
        str,
        typer.Argument(
            autocompletion=complete_model,
            help="Full model id: a base such as qwen3-8b-q4_k_m, or "
            "base:preset such as qwen3-8b-q4_k_m:long.",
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
) -> None:
    """
    Check that a model fits the VRAM, show its licence, then download it.

    :param str model: The full id.
    :param bool force: Download although the model does not fit.
    :param bool dry_run: Check only; download nothing.
    :param str | None vram: A size such as `8GiB`, or None to detect it.
    :param bool yes: Do not ask to continue after the licence.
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
        run_pull(model, force, dry_run, vram, yes)
    except ModelNotFound:
        exit_with_error(
            f"unknown model {model!r}. Run 'crisol model list' to see the ids."
        )
    except (PullError, ValueError, ConfigError, ModelStoreError, OSError) as e:
        exit_with_error(str(e))


def run_pull(
    model: str, force: bool, dry_run: bool, vram: str | None, yes: bool
) -> None:
    """
    Check the fit, print it, show the licence, then refuse or download.

    :param str model: The full id.
    :param bool force: Download although the model does not fit.
    :param bool dry_run: Check only; download nothing.
    :param str | None vram: A size such as `8GiB`, or None to detect it.
    :param bool yes: Do not ask to continue after the licence.
    :returns: Nothing.
    :rtype: None
    :raises ModelNotFound: If the id is not registered.
    :raises PullError: If the pull cannot or must not go on, or the user
        answered no to the question.
    :raises ValueError: For a malformed id, size or cache type.
    :raises ConfigError: If the settings or the models file are invalid.
    :raises ModelStoreError: For any store failure.
    """
    settings = load_settings()
    catalog = build_model_catalog(settings)
    spec = find_entry(catalog, ModelId.parse(model))
    store = build_model_store(settings)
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
    typer.echo(render_licence_notice(read_licence(store, source)))
    if dry_run:
        return
    stop_unless_confirmed(yes)
    show_progress(store.download(source), source)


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


@model_app.command(name="add")
def add_command(
    model: Annotated[
        str,
        typer.Argument(
            help="A new base id (qwen3-8b-q4_k_m, canonical lowercase) or "
            "a new preset id (qwen3-8b-q4_k_m:long) on a registered base."
        ),
    ],
    alias: AliasOption = None,
    file: FileOption = None,
    repo: RepoOption = None,
    source_file: SourceFileOption = None,
    revision: RevisionOption = None,
    ctx_size: CtxSizeOption = None,
    flag: FlagOption = None,
    role: RoleOption = None,
    ttl: TtlOption = None,
) -> None:
    """
    Register a new base model or preset in models.yaml (not the config).

    :param str model: The new id.
    :param str | None alias: The short name.
    :param str | None file: The GGUF under the models dir.
    :param str | None repo: The source repository.
    :param str | None source_file: The file in the repository.
    :param str | None revision: The source revision.
    :param int | None ctx_size: The context length.
    :param list[str] | None flag: Raw llama-server flags.
    :param list[ModelRole] | None role: The roles.
    :param int | None ttl: Idle seconds before unloading.
    :returns: Nothing. Prints what changed and says to run `crisol model
        apply`; on a problem writes a message to standard error, changes
        nothing on disk and exits with code 1.
    :rtype: None
    :raises typer.Exit: With code 1 when the id exists, is not canonical
        (a new base), the base is not registered (a preset), an option is
        missing or invalid, or the models file would become invalid.
    """
    options = build_options(
        (alias, file, repo, source_file, revision, ctx_size, ttl),
        flag,
        role,
    )
    edit_models(model, options, create=True)


@model_app.command(name="set")
def set_command(
    model: Annotated[
        str,
        typer.Argument(
            autocompletion=complete_model,
            help="Full id of an existing base model or preset, "
            "`<base>` or `<base>:<preset>`.",
        ),
    ],
    alias: AliasOption = None,
    file: FileOption = None,
    repo: RepoOption = None,
    source_file: SourceFileOption = None,
    revision: RevisionOption = None,
    ctx_size: CtxSizeOption = None,
    flag: FlagOption = None,
    role: RoleOption = None,
    ttl: TtlOption = None,
) -> None:
    """
    Change an existing base model or preset in models.yaml (not the
    config).

    :param str model: The full id; it must exist.
    :param str | None alias: The short name.
    :param str | None file: The GGUF under the models dir.
    :param str | None repo: The source repository.
    :param str | None source_file: The file in the repository.
    :param str | None revision: The source revision.
    :param int | None ctx_size: The context length.
    :param list[str] | None flag: Raw llama-server flags.
    :param list[ModelRole] | None role: The roles.
    :param int | None ttl: Idle seconds before unloading.
    :returns: Nothing. Prints what changed and says to run `crisol model
        apply`; on a problem writes a message to standard error, changes
        nothing on disk and exits with code 1.
    :rtype: None
    :raises typer.Exit: With code 1 when the id is not found, no option is
        given, an option does not apply (base-only options on a preset) or
        the models file would become invalid.
    """
    options = build_options(
        (alias, file, repo, source_file, revision, ctx_size, ttl),
        flag,
        role,
    )
    edit_models(model, options, create=False)


def build_options(
    values: tuple[
        str | None,
        str | None,
        str | None,
        str | None,
        str | None,
        int | None,
        int | None,
    ],
    flag: list[str] | None,
    role: list[ModelRole] | None,
) -> EditOptions:
    """
    Turn the command-line values of `add` and `set` into options.

    :param tuple values: The alias, file, repo, source file, revision,
        context size and ttl, in that order; None when not given.
    :param list[str] | None flag: The raw flags, or None.
    :param list[ModelRole] | None role: The roles, or None.
    :returns: The options.
    :rtype: EditOptions
    """
    alias, file, repo, source_file, revision, ctx_size, ttl = values
    return EditOptions(
        alias,
        file,
        repo,
        source_file,
        revision,
        ctx_size,
        tuple(flag or ()),
        tuple(role or ()),
        ttl,
    )


def edit_models(model: str, options: EditOptions, create: bool) -> None:
    """
    Run `add` or `set`: edit `models.yaml`, report.

    :param str model: The id as typed.
    :param EditOptions options: The options.
    :param bool create: True for `add`, False for `set`.
    :returns: Nothing.
    :rtype: None
    :raises typer.Exit: With code 1 on any failure.
    """
    try:
        settings = load_settings()
        request = EditRequest(ModelId.parse(model), options, create)
        report = run_edit(build_edit_tools(settings), request)
    except (ModelEditError, ValueError, ConfigError, OSError) as error:
        exit_with_error(str(error))
    typer.echo(render_report(report, settings.models_file))


@model_app.command(name="remove")
def remove_command(
    model: Annotated[
        str,
        typer.Argument(
            autocompletion=complete_model,
            help="A base id (needs --file, --presets or --all) or a "
            "preset id `<base>:<preset>` (takes no flag).",
        ),
    ],
    file: Annotated[
        bool, typer.Option("--file", help="Delete the GGUF file only.")
    ] = False,
    presets: Annotated[
        bool,
        typer.Option(
            "--presets",
            help="Delete every preset of the base.",
        ),
    ] = False,
    everything: Annotated[
        bool,
        typer.Option(
            "--all",
            help="Delete the file, the presets and the base entry.",
        ),
    ] = False,
) -> None:
    """
    Remove a model's file, presets or entry; no file while it is loaded.

    :param str model: The full id, `<base>` or `<base>:<preset>`.
    :param bool file: Delete the GGUF file.
    :param bool presets: Delete the presets of the base.
    :param bool everything: Delete the file, the presets and the entry.
    :returns: Nothing. Prints what was removed; on a problem writes a
        message to standard error and exits with code 1. models.yaml is
        written first, then the file is deleted; the llama-swap config is
        not touched (run `crisol model apply`).
    :rtype: None
    :raises typer.Exit: With code 1 for an unknown id, no flag on a base,
        a flag on a preset, a loaded model or preset when a file is to be
        deleted, a runtime that cannot be asked then, a file used by
        another entry, a missing file or an invalid models file.
    """
    scope = RemoveScope(file, presets, everything)
    try:
        settings = load_settings()
        request = RemoveRequest(ModelId.parse(model), scope)
        report = run_remove(build_remove_tools(settings), request)
    except (
        ModelEditError,
        ValueError,
        ConfigError,
        ModelStoreError,
        OSError,
    ) as error:
        exit_with_error(str(error))
    typer.echo(render_remove_report(report))


@model_app.command(name="apply")
def apply_command(
    yes: Annotated[
        bool,
        typer.Option(
            "--yes",
            "-y",
            help="Do not ask before a change that unloads a running model.",
        ),
    ] = False,
) -> None:
    """
    Generate the llama-swap config from models.yaml and write it.

    :param bool yes: Skip the question when a model is running or when
        llama-swap cannot be asked which one is.
    :returns: Nothing. Prints what happened to the config; on a problem,
        or when the user declines, writes a message to standard error,
        changes nothing and exits with code 1. models.yaml is never
        written.
    :rtype: None
    :raises typer.Exit: With code 1 when the models file is invalid, the
        config cannot be generated, llama-swap rejects it or the user
        declines.
    """
    try:
        settings = load_settings()
        report = run_apply(build_apply_tools(settings), ask_user, yes)
    except (ModelEditError, ValueError, ConfigError, OSError) as error:
        exit_with_error(str(error))
    typer.echo(render_apply_report(report, settings.llama_swap_config))


def ask_user(question: str) -> bool:
    """
    Ask a yes/no question on the terminal; the default is no.

    :param str question: The question, without the `[y/N]` hint.
    :returns: True when the user answered yes.
    :rtype: bool
    """
    return typer.confirm(question, default=False)
