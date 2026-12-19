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
from crisol.application.doctor.editor_checks import (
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
    DefaultModelCheck,
    ServerReachableCheck,
)
from crisol.application.doctor.ui_checks import (
    ImagePinnedCheck,
    OpenWebUiReachableCheck,
)
from crisol.application.editor_entries import EditorSource
from crisol.bootstrap import Container, build_container
from crisol.config.settings import ConfigError, Settings, load_settings
from crisol.domain.models import SharedSettings
from crisol.entrypoints.cli.common import (
    ProviderChoice,
    apply_provider,
    exit_with_error,
)

DOCTOR_HELP = "Check the server, the default model, the GPU and Open WebUI."

Report = tuple[tuple[str, CheckResult], ...]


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
) -> None:
    """
    Run the doctor, print the report and exit with its code.

    :param ProviderChoice | None provider: Provider override, or None.
    :param bool as_json: Print JSON instead of text.
    :returns: Nothing. Writes the report to standard output; on an
        invalid setting writes a message to standard error and exits with
        code 1.
    :rtype: None
    :raises typer.Exit: With code 1 on a FAIL or an invalid setting.
    """
    try:
        report = run_report(provider)
    except ConfigError as error:
        exit_with_error(str(error))
    if as_json:
        typer.echo(json.dumps(report_to_dict(report), indent=2))
    else:
        print_report(Console(), report)
    code = exit_code([result for _, result in report])
    if code != 0:
        raise typer.Exit(code=code)


def run_report(provider: ProviderChoice | None) -> Report:
    """
    Load the settings, wire the checks and run them.

    :param ProviderChoice | None provider: Provider override, or None.
    :returns: The name and result of each check, in order.
    :rtype: Report
    :raises ConfigError: If the settings are invalid.
    """
    settings = apply_provider(load_settings(), provider)
    container = build_container(settings)
    checks = build_checks(container, settings)
    results = run_checks(checks)
    return tuple(
        (check.name, result)
        for check, result in zip(checks, results, strict=True)
    )


def build_checks(container: Container, settings: Settings) -> list[Check]:
    """
    Make the checks, each with only the ports it needs.

    :param Container container: The wired ports.
    :param Settings settings: Supplies the default model alias, the
        models folder and the llama-swap config file.
    :returns: The checks, in the order they are shown.
    :rtype: list[Check]
    """
    return [
        *build_server_checks(container, settings),
        *build_editor_checks(container),
    ]


def build_server_checks(
    container: Container, settings: Settings
) -> list[Check]:
    """
    Make the server, model, residency and Open WebUI checks.

    :param Container container: The wired ports.
    :param Settings settings: Supplies the default model alias, the
        models folder and the llama-swap config file.
    :returns: The checks, in the order they are shown.
    :rtype: list[Check]
    """
    runtime = container.runtime
    config_file = settings.llama_swap_config
    return [
        ServerReachableCheck(runtime),
        DefaultModelCheck(runtime, container.registry, settings.default_model),
        ModelFilesCheck(container.registry, container.model_files),
        ModelsFolderCheck(
            settings.models_dir, container.compose_env, config_file.parent
        ),
        TtlPolicyCheck(container.model_config),
        MultipleRunningCheck(runtime),
        OrphanedGpuProcessCheck(runtime, container.hardware, config_file),
        OpenWebUiReachableCheck(container.ui_probe),
        ImagePinnedCheck(container.image_tags, config_file.with_name(".env")),
    ]


def build_editor_checks(container: Container) -> list[Check]:
    """
    Make the editor checks over the engine's `/v1/models` entries.

    :param Container container: The wired ports.
    :returns: The five checks, in the order they are shown.
    :rtype: list[Check]
    """
    served = container.served_models
    source = container.editor_source or EditorSource(
        container.registry, SharedSettings()
    )
    return [
        EditorEndpointCheck(served),
        EditorKeyCheck(served),
        EditorModelsListedCheck(served, source),
        EditorToolCallingCheck(served, source),
        EditorContextCheck(served, source),
    ]


def report_to_dict(report: Report) -> dict[str, object]:
    """
    Describe the report for `--json`.

    :param Report report: The name and result of each check.
    :returns: `ok` (no FAIL) and the `checks`, each with `name`, `status`
        (lowercase), `message` and `fix_hint` (None when absent).
    :rtype: dict[str, object]
    """
    checks = [
        {
            "name": name,
            "status": result.status.value,
            "message": result.message,
            "fix_hint": result.fix_hint,
        }
        for name, result in report
    ]
    return {"ok": exit_code([r for _, r in report]) == 0, "checks": checks}


def print_report(console: Console, report: Report) -> None:
    """
    Print one line per check, then the summary.

    :param Console console: Where output goes.
    :param Report report: The name and result of each check.
    :returns: Nothing.
    :rtype: None
    """
    for name, result in report:
        print_result(console, name, result)
    summary = summarize([result for _, result in report])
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
