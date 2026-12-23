"""`crisol model pin`: write the sha256 a provider declares into a source.

`pin <id>` asks the provider (the `model_provider` setting or `--provider`)
for the digest of the model's file, without downloading it, and writes it
as `sha256` under `source` in `models.yaml`. From then on every download of
that file is refused unless the server declares the same digest. The digest
is what the provider says, so compare it with the model card once. The
command is registered on `model_app` by `model.py`.

The file is ordered constants, then functions.
"""

from typing import Annotated

import typer

from crisol.application.model_catalog import find_entry
from crisol.application.model_edit import (
    EditOptions,
    EditRequest,
    ModelEditError,
    render_report,
    run_edit,
)
from crisol.application.model_pull import (
    PullError,
    provider_spec,
    pullable_source,
)
from crisol.bootstrap.models import (
    build_edit_tools,
    build_model_catalog,
    build_model_store,
)
from crisol.config.settings import load_settings
from crisol.domain.errors import ConfigError, ModelNotFound, ModelStoreError
from crisol.domain.model_ids import ModelId
from crisol.entrypoints.cli.common import exit_with_error
from crisol.entrypoints.cli.completion import complete_model
from crisol.entrypoints.cli.model_pull import chosen_provider

PIN_ERRORS = (
    PullError,
    ModelEditError,
    ModelStoreError,
    ValueError,
    ConfigError,
    OSError,
)


def pin_command(
    model: Annotated[
        str,
        typer.Argument(
            autocompletion=complete_model,
            help="Full id of a base model with a `source`.",
        ),
    ],
    provider: Annotated[
        str | None,
        typer.Option(
            "--provider",
            help="Ask this provider for the digest: huggingface or "
            "modelscope. Defaults to the `model_provider` setting.",
        ),
    ] = None,
    force: Annotated[
        bool,
        typer.Option(
            "--force",
            help="Overwrite a pin that differs from the digest the "
            "provider declares. Without it the command refuses.",
        ),
    ] = False,
) -> None:
    """
    Pin the sha256 a provider declares for the model's file.

    :param str model: The full id.
    :param str | None provider: `huggingface` or `modelscope`, or None for
        the `model_provider` setting.
    :param bool force: Overwrite a pin that differs from the declared one.
    :returns: Nothing. Prints the digest and what to compare it with; on a
        problem writes a message to standard error, changes nothing and
        exits with code 1.
    :rtype: None
    :raises typer.Exit: With code 1 for an unknown id, a model without a
        source, an unknown provider, an unreachable provider, an invalid
        models file, or an existing pin that differs without --force.
    """
    try:
        run_pin(model, provider, force)
    except ModelNotFound:
        exit_with_error(
            f"unknown model {model!r}. Run 'crisol model list' to see the ids."
        )
    except PIN_ERRORS as error:
        exit_with_error(str(error))


def run_pin(model: str, provider: str | None, force: bool) -> None:
    """
    Read the declared digest, write it, and print what was done.

    :param str model: The full id.
    :param str | None provider: The `--provider` text, or None.
    :param bool force: True when the user passed --force.
    :returns: Nothing.
    :rtype: None
    :raises ModelNotFound: If the id is not registered.
    :raises PullError: If the model has no source or the provider is
        unknown.
    :raises ModelStoreError: If the provider cannot be reached or declares
        no digest.
    :raises PullError: Also when the source already pins another digest
        and force is off; the message shows both.
    :raises ModelEditError: If the models file cannot be edited.
    """
    settings = load_settings()
    chosen = chosen_provider(settings, provider)
    model_id = ModelId.parse(model)
    spec = find_entry(build_model_catalog(settings), model_id)
    source = pullable_source(provider_spec(spec, chosen))
    digest = build_model_store(settings, chosen).inspect(source).sha256
    replaced = require_force_to_replace(source.sha256, digest, force)
    options = EditOptions(sha256=digest)
    report = run_edit(
        build_edit_tools(settings), EditRequest(model_id, options, False)
    )
    typer.echo(f"{chosen} declares sha256 {digest} for {source.file}")
    typer.echo("compare it with the model card once; this pins it")
    if replaced is not None:
        typer.echo(f"replaced the pin {replaced} (--force)")
    typer.echo(render_report(report, settings.models_file))


def require_force_to_replace(
    pinned: str | None, declared: str, force: bool
) -> str | None:
    """
    Refuse to overwrite a different pin unless force is on.

    :param str | None pinned: The pin in the models file, or None.
    :param str declared: The digest the provider declares.
    :param bool force: True when the user passed --force.
    :returns: The old pin when it differs and force allows replacing it,
        else None.
    :rtype: str | None
    :raises PullError: If the pin differs and force is off; the message
        shows both digests.
    """
    if pinned is None or pinned == declared:
        return None
    if not force:
        raise PullError(
            f"the source is already pinned to {pinned} but the provider "
            f"declares {declared}; compare them with the model card, then "
            "use --force to replace the pin"
        )
    return pinned
