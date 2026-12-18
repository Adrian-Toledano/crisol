"""`crisol model list|show`: describe the models of `models.yaml`.

`list` prints one row per base model and per preset, with whether its file
is on disk. `show <id>` prints one model's effective parameters and the
numbers `crisol bench` saved for it. Both only read.

The file is ordered constants, then functions.
"""

from typing import Annotated

import typer

from crisol.application.bench.results_csv import BenchCsvError, read_results
from crisol.application.model_catalog import file_state, find_entry
from crisol.application.model_list import render_list
from crisol.application.model_show import render_show
from crisol.bootstrap import build_model_catalog, build_model_store
from crisol.config.settings import ConfigError, load_settings
from crisol.domain.errors import ModelNotFound
from crisol.domain.model_ids import ModelId
from crisol.entrypoints.cli.common import exit_with_error

MODEL_HELP = "List and show the models of config/models.yaml."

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
