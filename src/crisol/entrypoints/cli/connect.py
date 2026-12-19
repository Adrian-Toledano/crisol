"""`crisol connect`: settings that connect other programs.

`continue` prints a Continue (VS Code) `config.yaml` for the local models
to standard output and nothing else, so it can be redirected or piped; with
`--write` it merges the models into the Continue config file instead, after
a backup. `copilot` prints the Copilot Chat JSON group to standard output
and where to paste it to standard error; with `--write` it merges the group
into VS Code's `chatLanguageModels.json` through a backup, a checked temp
file and an atomic swap. Both read `models.yaml`.

The file is ordered constants, then functions.
"""

import importlib.metadata
import os
import sys
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Annotated

import typer
import yaml

from crisol.application.continue_config import render_continue_config
from crisol.application.continue_merge import (
    ContinueMerge,
    InvalidContinueConfig,
    merge_continue_config,
)
from crisol.application.copilot_config import (
    copilot_instructions,
    render_copilot_config,
)
from crisol.application.copilot_paths import (
    VsCodeEdition,
    copilot_config_path,
)
from crisol.application.editor_entries import (
    EditorEntry,
    EditorSource,
    editor_entries,
)
from crisol.bootstrap import build_editor_source
from crisol.config.settings import ConfigError, Settings, load_settings
from crisol.domain.errors import ModelNotFound
from crisol.entrypoints.cli.common import exit_with_error
from crisol.entrypoints.cli.copilot_write import write_copilot_config

CONNECT_HELP = (
    "Print the settings that connect other programs to the local models."
)
CONTINUE_HELP = (
    "Print a Continue config.yaml for the local models (VS Code). Nothing "
    "is written unless you pass --write: redirect or paste it. With --write "
    "the models are merged into ~/.continue/config.yaml (or --path): your "
    "other keys and models stay, models whose name already exists are "
    "skipped (--yes replaces them), and the old file is saved first as "
    "config.yaml.bak-<time>. Rewriting the file drops its YAML comments; the "
    "backup keeps them."
)
WRITE_HELP = (
    "Merge the models into the Continue config file instead of printing "
    "them. A backup of an existing file is made first."
)
PATH_HELP = (
    "With --write: the Continue config file to create or merge into. "
    "Default: ~/.continue/config.yaml."
)
YES_HELP = (
    "With --write: replace models whose name already exists in the file "
    "instead of skipping them."
)
DEFAULT_CONFIG = Path("~/.continue/config.yaml")
COPILOT_HELP = (
    "Print a Copilot Chat chatLanguageModels.json group for the local "
    "models (VS Code). The JSON goes to standard output; where to paste it "
    "goes to standard error. Nothing is written unless you pass --write. "
    "With --write the group is merged into VS Code's "
    "chatLanguageModels.json (see --editor and --path): other groups stay, "
    "models whose id already exists are skipped (--yes replaces them), "
    "empty placeholder models are dropped, and an existing file is saved "
    "first as chatLanguageModels.json.bak-<time>. The new file is checked "
    "before it replaces the old one; on any failure the old file stays. A "
    "file with comments or that is not a JSON array is refused. VS Code "
    "profiles are not detected: use --path."
)
COPILOT_WRITE_HELP = (
    "Merge the group into VS Code's chatLanguageModels.json instead of "
    "printing it. A backup of an existing file is made first."
)
COPILOT_PATH_HELP = (
    "With --write: the chatLanguageModels.json to create or merge into. "
    "Overrides --editor. Use it for a named VS Code profile "
    "(User/profiles/<id>/)."
)
COPILOT_YES_HELP = (
    "With --write: replace models whose id already exists in the file "
    "instead of skipping them."
)
EDITOR_HELP = (
    "With --write: which VS Code build's user folder to use: code, "
    "insiders or vscodium."
)
MODEL_HELP = (
    "Keep only this model (alias, runtime id or base:preset). Repeat for "
    "several. Without it, every model is listed."
)
PRESETS_HELP = "Also list each model's presets, after the model."
DUMMY_API_KEY = "unused"
PACKAGE_NAME = "crisol-ai"
UNKNOWN_VERSION = "0.0.0"
NOT_FOUND_HINT = "run 'crisol model list' to see the ids"
INVALID_HINT = (
    "add a model with 'crisol model add', or give each one a context "
    "length with 'crisol model set <id> --ctx-size N'"
)

Renderer = Callable[[tuple[EditorEntry, ...], str, str], str]

FAKE_REGISTRY_HINT = (
    "'connect' reads config/models.yaml: set CRISOL_REGISTRY=yaml (or "
    "'registry: yaml' in the settings file)"
)

connect_app = typer.Typer(no_args_is_help=True, help=CONNECT_HELP)

ModelOption = Annotated[
    list[str] | None,
    typer.Option("--model", "-m", help=MODEL_HELP),
]
PresetsOption = Annotated[bool, typer.Option("--presets", help=PRESETS_HELP)]
WriteOption = Annotated[bool, typer.Option("--write", help=WRITE_HELP)]
PathOption = Annotated[
    Path | None, typer.Option("--path", dir_okay=False, help=PATH_HELP)
]
YesOption = Annotated[bool, typer.Option("--yes", help=YES_HELP)]
CopilotWriteOption = Annotated[
    bool, typer.Option("--write", help=COPILOT_WRITE_HELP)
]
CopilotPathOption = Annotated[
    Path | None,
    typer.Option("--path", dir_okay=False, help=COPILOT_PATH_HELP),
]
CopilotYesOption = Annotated[
    bool, typer.Option("--yes", help=COPILOT_YES_HELP)
]
EditorOption = Annotated[
    VsCodeEdition, typer.Option("--editor", help=EDITOR_HELP)
]


@connect_app.command(name="continue", help=CONTINUE_HELP)
def continue_command(
    model: ModelOption = None,
    presets: PresetsOption = False,
    write: WriteOption = False,
    path: PathOption = None,
    yes: YesOption = False,
) -> None:
    """
    Print the Continue config for the local models, or merge it into a file.

    :param list[str] | None model: Names to keep; None keeps all.
    :param bool presets: Whether to list presets.
    :param bool write: Whether to merge into the config file.
    :param Path | None path: The file for `write`; None means the default.
    :param bool yes: Whether `write` replaces same-name models.
    :returns: Nothing. Prints the YAML text to standard output, or with
        `write` a summary of the names added, skipped and replaced and the
        backup path; on a problem writes a message to standard error.
    :rtype: None
    :raises typer.Exit: With code 1 on a bad setting, an unknown model, an
        empty registry, a model without a context length or an existing
        file that cannot be merged.
    """
    text = rendered(tuple(model or ()), presets, continue_renderer())
    if not write:
        typer.echo(text, nl=False)
        return
    target = (path or DEFAULT_CONFIG).expanduser()
    typer.echo(write_config(target, text, yes), nl=False)


@connect_app.command(name="copilot", help=COPILOT_HELP)
def copilot_command(
    model: ModelOption = None,
    presets: PresetsOption = False,
    write: CopilotWriteOption = False,
    path: CopilotPathOption = None,
    yes: CopilotYesOption = False,
    editor: EditorOption = VsCodeEdition.CODE,
) -> None:
    """
    Print the Copilot Chat group for the local models, or merge it.

    :param list[str] | None model: Names to keep; None keeps all.
    :param bool presets: Whether to list presets.
    :param bool write: Whether to merge into chatLanguageModels.json.
    :param Path | None path: The file for `write`; None means the default
        of `editor`.
    :param bool yes: Whether `write` replaces same-id models.
    :param VsCodeEdition editor: The VS Code build, for the default path.
    :returns: Nothing. Prints the JSON to standard output and the paste
        instructions to standard error; with `write` a summary of the names
        added, skipped and replaced and the backup path instead; on a
        problem writes a message and a hint to standard error only.
    :rtype: None
    :raises typer.Exit: With code 1 on a bad setting, an unknown model, an
        empty registry, a model without a context length or an existing
        file that cannot be merged.
    """
    text = rendered(tuple(model or ()), presets, copilot_renderer)
    if not write:
        typer.echo(text, nl=False)
        typer.echo(copilot_instructions(), nl=False, err=True)
        return
    target = path.expanduser() if path else default_copilot_path(editor)
    typer.echo(write_copilot_config(target, text, yes, backup_path), nl=False)


def default_copilot_path(editor: VsCodeEdition) -> Path:
    """
    Find the default chatLanguageModels.json of an edition.

    :param VsCodeEdition editor: The VS Code build.
    :returns: The path for this platform and environment.
    :rtype: Path
    """
    return copilot_config_path(editor, sys.platform, os.environ, Path.home())


def continue_renderer() -> Renderer:
    """
    Build the Continue renderer with Crisol's version filled in.

    :returns: A renderer of entries, the server URL and a key.
    :rtype: Renderer
    """
    version = package_version()

    def render(
        entries: tuple[EditorEntry, ...], base_url: str, api_key: str
    ) -> str:
        return render_continue_config(entries, base_url, api_key, version)

    return render


def copilot_renderer(
    entries: tuple[EditorEntry, ...], base_url: str, _api_key: str
) -> str:
    """
    Render the Copilot group; VS Code keeps the key, so it is not used.

    :param tuple[EditorEntry, ...] entries: The models.
    :param str base_url: The server URL.
    :param str _api_key: Ignored: the fragment carries no key.
    :returns: The JSON text.
    :rtype: str
    """
    return render_copilot_config(entries, base_url)


def package_version() -> str:
    """
    Read the installed Crisol version.

    :returns: The package version, or "0.0.0" when it is not installed.
    :rtype: str
    """
    try:
        return importlib.metadata.version(PACKAGE_NAME)
    except importlib.metadata.PackageNotFoundError:
        return UNKNOWN_VERSION


def rendered(
    models: tuple[str, ...], include_presets: bool, render: Renderer
) -> str:
    """
    Load the settings, build the entries and render them, or exit 1.

    :param tuple[str, ...] models: Names to keep; empty keeps all.
    :param bool include_presets: Whether to list presets.
    :param Renderer render: Turns entries, the server URL and a key into
        text.
    :returns: The document text.
    :rtype: str
    :raises typer.Exit: With code 1 on a bad setting, an unknown model, an
        empty registry or a model without a context length.
    """
    settings: Settings | None = None
    try:
        settings = load_settings()
        source = build_editor_source(settings)
        entries = build_entries(source, models, include_presets)
        return render(entries, settings.base_url, DUMMY_API_KEY)
    except ModelNotFound as error:
        exit_with_error(f"unknown model: {error.model}; {NOT_FOUND_HINT}")
    except ValueError as error:
        exit_with_error(f"{error}; {invalid_hint(settings)}")
    except (ConfigError, OSError) as error:
        exit_with_error(str(error))


def invalid_hint(settings: Settings | None) -> str:
    """
    Pick the hint for a registry that cannot give entries.

    :param Settings | None settings: The loaded settings, if any.
    :returns: How to switch to the yaml registry when it is not in use,
        else how to add a model or a context length.
    :rtype: str
    """
    if settings is not None and settings.registry != "yaml":
        return FAKE_REGISTRY_HINT
    return INVALID_HINT


def build_entries(
    source: EditorSource, models: tuple[str, ...], include_presets: bool
) -> tuple[EditorEntry, ...]:
    """
    Pick the entries both commands render.

    :param EditorSource source: The registry and shared settings.
    :param tuple[str, ...] models: Names to keep; empty keeps all.
    :param bool include_presets: Whether to list presets.
    :returns: The entries, in output order.
    :rtype: tuple[EditorEntry, ...]
    :raises ModelNotFound: If a name is unknown.
    :raises ValueError: If the registry is empty or a model has no context
        length.
    """
    return editor_entries(
        source.registry, source.shared, models, include_presets
    )


def write_config(target: Path, text: str, replace: bool) -> str:
    """
    Create the file or merge into it, with a backup, or exit 1.

    :param Path target: The Continue config file.
    :param str text: The rendered document.
    :param bool replace: Whether same-name models are replaced.
    :returns: The summary to print.
    :rtype: str
    :raises typer.Exit: With code 1 if the existing file cannot be merged
        or a file operation fails; nothing is changed then.
    """
    try:
        if not target.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")
            names = [str(i["name"]) for i in loaded_models(text)]
            return summary(target, ContinueMerge(text, tuple(names), (), ()))
        old = target.read_text(encoding="utf-8")
        merge = merge_continue_config(old, text, replace)
        if not (merge.added or merge.replaced):
            return summary(target, merge)
        backup = backup_path(target)
        backup.write_text(old, encoding="utf-8")
        target.write_text(merge.text, encoding="utf-8")
        return summary(target, merge, backup)
    except InvalidContinueConfig as error:
        exit_with_error(f"{target}: {error}; the file was not changed")
    except OSError as error:
        exit_with_error(f"{target}: {error}")


def loaded_models(text: str) -> list[dict[str, str]]:
    """
    Read the model items of a rendered document.

    :param str text: The rendered document.
    :returns: The items.
    :rtype: list[dict[str, str]]
    """
    return list(yaml.safe_load(text)["models"])


def backup_path(target: Path) -> Path:
    """
    Pick a backup name that does not exist yet.

    :param Path target: The config file.
    :returns: `<name>.bak-<time>`, with `-1`, `-2`... added when taken.
    :rtype: Path
    """
    base = f"{target.name}.bak-{backup_stamp()}"
    candidate = target.with_name(base)
    number = 0
    while candidate.exists():
        number += 1
        candidate = target.with_name(f"{base}-{number}")
    return candidate


def backup_stamp() -> str:
    """
    Name the current time for a backup file.

    :returns: The local time as `YYYYMMDD-HHMMSS`.
    :rtype: str
    """
    return datetime.now().strftime("%Y%m%d-%H%M%S")


def summary(
    target: Path, merge: ContinueMerge, backup: Path | None = None
) -> str:
    """
    Describe what a write did.

    :param Path target: The file written.
    :param ContinueMerge merge: The names added, skipped and replaced.
    :param Path | None backup: The backup made, if any.
    :returns: Lines ending in a newline.
    :rtype: str
    """
    changed = bool(merge.added or merge.replaced)
    verb = "wrote" if changed else "unchanged"
    lines = [f"{verb} {target}"]
    labelled = (
        ("added", merge.added),
        ("skipped (name exists; --yes replaces)", merge.skipped),
        ("replaced", merge.replaced),
    )
    for label, names in labelled:
        if names:
            lines.append(f"{label}: " + ", ".join(names))
    if backup is not None:
        lines.append(f"backup: {backup}")
    return "\n".join(lines) + "\n"
