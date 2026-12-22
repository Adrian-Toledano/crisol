"""`crisol doctor`: check that the engine and the machine are healthy.

It prints one line per check, or a JSON document with `--json`, and exits
with 1 when a check is a FAIL.

The file is ordered constants, classes, then functions.
"""

import json
from collections.abc import Sequence
from typing import Annotated

import typer
from rich.console import Console
from rich.text import Text

from crisol.application.doctor.check import (
    Check,
    CheckResult,
    Status,
    exit_code,
    run_checks,
)
from crisol.application.doctor.config_checks import (
    CmdCommentCheck,
    UnlistedModelCheck,
)
from crisol.application.doctor.deep_checks import build_deep_checks
from crisol.application.doctor.editor_checks import (
    EditorAgentContextCheck,
    EditorContextCheck,
    EditorEndpointCheck,
    EditorKeyCheck,
    EditorModelsListedCheck,
    EditorToolCallingCheck,
)
from crisol.application.doctor.model_checks import (
    ModelFilesCheck,
    ModelsFolderCheck,
)
from crisol.application.doctor.residency_checks import (
    MultipleRunningCheck,
    OrphanedGpuProcessCheck,
    TtlPolicyCheck,
)
from crisol.application.doctor.server_checks import (
    CPU_START_HINT,
    START_HINT,
    CpuImageCheck,
    DefaultModelCheck,
    ServerReachableCheck,
)
from crisol.application.doctor.ui_checks import (
    ImagePinnedCheck,
    OpenWebUiReachableCheck,
)
from crisol.application.editor_entries import EditorSource
from crisol.bootstrap.container import Container, build_container
from crisol.config.settings import Settings, load_settings
from crisol.domain.errors import ConfigError
from crisol.domain.models import SharedSettings
from crisol.entrypoints.cli.common import (
    ProviderChoice,
    apply_provider,
    exit_with_error,
)

SERVER_GROUP = "server"
EDITOR_GROUP = "editor"
GROUP_HEADINGS = {EDITOR_GROUP: "Editor"}

Report = tuple[tuple[str, str, CheckResult], ...]
Groups = tuple[tuple[str, list[Check]], ...]


def doctor_command(
    provider: Annotated[
        ProviderChoice | None,
        typer.Option(
            "--provider",
            "-p",
            help="Provider for this run, instead of the settings.",
        ),
    ] = None,
    as_json: Annotated[
        bool,
        typer.Option(
            "--json",
            help="Print only a JSON document: ok and a list of checks "
            "(name, status in lowercase, message, fix_hint or null).",
        ),
    ] = False,
    deep: Annotated[
        bool,
        typer.Option(
            "--deep",
            help="Also send real requests the editors send (streamed "
            "chat, a tool call, /v1/completions, /infill, a preset id). "
            "This loads a model, can take a minute and can swap the "
            "model that is loaded now.",
        ),
    ] = False,
) -> None:
    """
    Run the doctor, print the report and exit with its code.

    :param ProviderChoice | None provider: Provider override, or None.
    :param bool as_json: Print JSON instead of text.
    :param bool deep: Also run the deep editor probes (loads a model).
    :returns: Nothing. Writes the report to standard output; on an
        invalid setting writes a message to standard error and exits with
        code 1.
    :rtype: None
    :raises typer.Exit: With code 1 on a FAIL or an invalid setting.
    """
    try:
        report = run_report(provider, deep)
    except ConfigError as error:
        exit_with_error(str(error))
    if as_json:
        typer.echo(json.dumps(report_to_dict(report), indent=2))
    else:
        print_report(Console(), report)
    code = exit_code([result for _, _, result in report])
    if code != 0:
        raise typer.Exit(code=code)


def run_report(provider: ProviderChoice | None, deep: bool = False) -> Report:
    """
    Load the settings, wire the checks and run them.

    :param ProviderChoice | None provider: Provider override, or None.
    :param bool deep: Add the deep editor probes.
    :returns: The group, name and result of each check, in order.
    :rtype: Report
    :raises ConfigError: If the settings are invalid.
    """
    settings = apply_provider(load_settings(), provider)
    container = build_container(settings)
    groups = build_groups(container, settings, deep)
    checks = [check for _, members in groups for check in members]
    check_groups = [group for group, members in groups for _ in members]
    results = run_checks(checks)
    rows = zip(check_groups, checks, results, strict=True)
    return tuple((group, check.name, result) for group, check, result in rows)


def build_groups(
    container: Container, settings: Settings, deep: bool = False
) -> Groups:
    """
    Make the checks of each group.

    :param Container container: The wired ports.
    :param Settings settings: Supplies the default model alias, the
        models folder and the llama-swap config file.
    :param bool deep: Add the deep probes to the editor group.
    :returns: The server group, then the editor group.
    :rtype: Groups
    """
    start_hint = CPU_START_HINT if settings.backend == "cpu" else START_HINT
    editor = build_editor_checks(container, start_hint)
    if deep:
        probes = container.deep_probes
        editor += build_deep_checks(probes, container.registry)
    return (
        (SERVER_GROUP, build_server_checks(container, settings, start_hint)),
        (EDITOR_GROUP, editor),
    )


def build_server_checks(
    container: Container, settings: Settings, start_hint: str = START_HINT
) -> list[Check]:
    """
    Make the server, model, residency, config and Open WebUI checks.

    :param Container container: The wired ports.
    :param Settings settings: Supplies the default model alias, the
        models folder and the llama-swap config file.
    :param str start_hint: The command that starts the server, for the
        backend in use.
    :returns: The checks, in the order they are shown.
    :rtype: list[Check]
    """
    runtime = container.runtime
    config_file = settings.llama_swap_config
    checks: list[Check] = [
        ServerReachableCheck(runtime, start_hint),
        DefaultModelCheck(
            runtime, container.registry, settings.default_model, start_hint
        ),
        ModelFilesCheck(container.registry, container.model_files),
        ModelsFolderCheck(
            settings.models_dir, container.compose_env, config_file.parent
        ),
        TtlPolicyCheck(container.model_config),
        MultipleRunningCheck(runtime),
        OrphanedGpuProcessCheck(
            runtime, container.hardware, config_file, settings.backend
        ),
        OpenWebUiReachableCheck(container.ui_probe),
        ImagePinnedCheck(container.image_tags, config_file.with_name(".env")),
        CmdCommentCheck(config_file),
        UnlistedModelCheck(config_file),
    ]
    if settings.backend == "cpu":
        checks.append(CpuImageCheck(container.image_tags))
    return checks


def build_editor_checks(
    container: Container, start_hint: str = START_HINT
) -> list[Check]:
    """
    Make the editor checks over the engine's `/v1/models` entries.

    :param Container container: The wired ports.
    :param str start_hint: The command that starts the server.
    :returns: The six checks, in the order they are shown.
    :rtype: list[Check]
    """
    served = container.served_models
    source = container.editor_source or EditorSource(
        container.registry, SharedSettings()
    )
    return [
        EditorEndpointCheck(served, start_hint),
        EditorKeyCheck(served),
        EditorModelsListedCheck(served, source),
        EditorToolCallingCheck(served, source),
        EditorContextCheck(served, source),
        EditorAgentContextCheck(served, source),
    ]


def report_to_dict(report: Report) -> dict[str, object]:
    """
    Describe the report for `--json`.

    :param Report report: The group, name and result of each check.
    :returns: `ok` (no FAIL) and the `checks`, each with `group`, `name`,
        `status` (lowercase), `message` and `fix_hint` (None when absent).
    :rtype: dict[str, object]
    """
    checks = [
        {
            "group": group,
            "name": name,
            "status": result.status.value,
            "message": result.message,
            "fix_hint": result.fix_hint,
        }
        for group, name, result in report
    ]
    return {"ok": exit_code([r for _, _, r in report]) == 0, "checks": checks}


def print_report(console: Console, report: Report) -> None:
    """
    Print one line per check, then the summary.

    A group with a heading in `GROUP_HEADINGS` gets it on its own line.

    :param Console console: Where output goes.
    :param Report report: The group, name and result of each check.
    :returns: Nothing.
    :rtype: None
    """
    shown: set[str] = set()
    for group, name, result in report:
        if group in GROUP_HEADINGS and group not in shown:
            console.print(GROUP_HEADINGS[group], markup=False)
        shown.add(group)
        print_result(console, name, result)
    summary = summarize([result for _, _, result in report])
    console.print(summary, markup=False, highlight=False, soft_wrap=True)


def print_result(console: Console, name: str, result: CheckResult) -> None:
    """
    Print a check's line, and its fix hint on the next line if it has one.

    :param Console console: Where output goes.
    :param str name: The check's label.
    :param CheckResult result: What it found.
    :returns: Nothing.
    :rtype: None
    """
    styles = {
        Status.PASS: "green",
        Status.WARN: "yellow",
        Status.FAIL: "bold red",
    }
    style = styles[result.status]
    marker = Text(result.status.name, style=style)
    line = Text.assemble(marker, f"  {name}: {result.message}")
    console.print(line, soft_wrap=True)
    if result.fix_hint is not None:
        hint = Text(f"    Fix: {result.fix_hint}", style="dim")
        console.print(hint, soft_wrap=True)


def summarize(results: Sequence[CheckResult]) -> str:
    """
    Count the results by status.

    :param Sequence[CheckResult] results: The results of a run.
    :returns: Text such as "3 pass, 1 warn, 1 fail".
    :rtype: str
    """
    counts = [
        f"{sum(r.status is status for r in results)} {status.value}"
        for status in Status
    ]
    return ", ".join(counts)
