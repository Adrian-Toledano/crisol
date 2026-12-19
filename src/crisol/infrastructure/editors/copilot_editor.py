"""The Copilot Chat adapter of `EditorIntegration` (plan, Phase 5a).

It knows the outside format: VS Code's `chatLanguageModels.json`, a strict
JSON array of provider groups. It renders one customendpoint group named
Crisol, says where the file lives for each VS Code build, merges the group
into an existing file and checks a written one. The functions are pure: no
file is read or written (the safe write does that). A file with comments or
that is not an array is refused, so the caller leaves it alone. Named VS Code
profiles live under `User/profiles/<id>/` and are not detected.

The file is ordered constants, classes, then functions.
"""

import json
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from crisol.domain.editors import (
    EditorEntry,
    InvalidEditorConfig,
    MergeResult,
    VsCodeEdition,
)
from crisol.domain.models import ModelCapability
from crisol.domain.server_url import normalise_base_url

NAME = "copilot"
GROUP_NAME = "Crisol"
VENDOR = "customendpoint"
API_TYPE = "chat-completions"
MODELS_KEY = "models"
ID_KEY = "id"
NAME_KEY = "name"
EMPTY_ARRAY = "[]"
FILE_NAME = "chatLanguageModels.json"


class CopilotIntegration:
    """
    The Copilot Chat custom endpoint: VS Code's `chatLanguageModels.json`.

    A thin adapter over the functions below. It satisfies
    `domain.ports.EditorIntegration` by shape.
    """

    @property
    def name(self) -> str:
        """
        Give the id that selects this editor.

        :returns: "copilot".
        :rtype: str
        """
        return NAME

    def render(
        self, entries: tuple[EditorEntry, ...], base_url: str, version: str
    ) -> str:
        """
        Render the chatLanguageModels.json group.

        :param tuple[EditorEntry, ...] entries: The models, in output order.
        :param str base_url: The server URL.
        :param str version: Ignored: the group has no version.
        :returns: The JSON text, an array with one group.
        :rtype: str
        """
        del version
        return render_copilot_config(entries, base_url)

    def locate(
        self,
        edition: VsCodeEdition,
        platform: str,
        env: Mapping[str, str],
        home: Path,
    ) -> Path:
        """
        Give the default file of a VS Code build.

        :param VsCodeEdition edition: Which build.
        :param str platform: `sys.platform`.
        :param Mapping[str, str] env: The environment.
        :param Path home: The home directory.
        :returns: `<config dir>/<folder>/User/chatLanguageModels.json`.
        :rtype: Path
        """
        return copilot_config_path(edition, platform, env, home)

    def merge(
        self, existing_text: str, rendered: str, replace: bool
    ) -> MergeResult:
        """
        Merge the rendered group into the file.

        :param str existing_text: The file text; empty or blank for a new
            file.
        :param str rendered: The text from `render`.
        :param bool replace: Whether a same-id model is replaced.
        :returns: The new text and the names touched.
        :rtype: MergeResult
        :raises InvalidEditorConfig: If the file cannot take a merge.
        """
        base = blank_as_empty_array(existing_text)
        return merge_copilot_config(base, rendered, replace)

    def check(self, written: str, original: str, rendered: str) -> None:
        """
        Check a written file before it replaces the original.

        :param str written: What was read back from the temp file.
        :param str original: The text before the merge; blank for none.
        :param str rendered: The rendered text that was merged.
        :returns: Nothing.
        :rtype: None
        :raises InvalidEditorConfig: If the written file is not usable.
        """
        base = blank_as_empty_array(original)
        validate_copilot_write(written, base, rendered)


@dataclass(slots=True)
class ModelTally:
    """
    The names touched while merging the models of one group.

    :ivar list[str] added: Names appended.
    :ivar list[str] skipped: Names left as they were.
    :ivar list[str] replaced: Names swapped.
    :ivar int dropped: Placeholders removed.
    """

    added: list[str]
    skipped: list[str]
    replaced: list[str]
    dropped: int


def blank_as_empty_array(text: str) -> str:
    """
    Stand a blank file for a new one: an empty array.

    :param str text: The file text.
    :returns: `text`, or `[]` when it is empty or only whitespace.
    :rtype: str
    """
    return text if text.strip() else EMPTY_ARRAY


def render_copilot_config(
    entries: tuple[EditorEntry, ...], base_url: str
) -> str:
    """
    Render the chatLanguageModels.json group.

    :param tuple[EditorEntry, ...] entries: The models, in output order.
    :param str base_url: The server URL, with or without `/v1` or a
        trailing slash.
    :returns: The JSON text (an array with one customendpoint group,
        tab-indented like VS Code), ending in a newline. Same input, same
        text.
    :rtype: str
    """
    url = normalise_base_url(base_url)
    models = [model_item(entry, url) for entry in entries]
    group = {
        "name": GROUP_NAME,
        "vendor": VENDOR,
        "apiType": API_TYPE,
        "models": models,
    }
    return json.dumps([group], indent="\t", ensure_ascii=False) + "\n"


def model_item(entry: EditorEntry, url: str) -> dict[str, Any]:
    """
    Build the item of one entry.

    :param EditorEntry entry: The entry.
    :param str url: The normalised server URL.
    :returns: The item.
    :rtype: dict[str, Any]
    """
    return {
        "id": entry.model_id,
        "name": entry.name,
        "url": url,
        "toolCalling": ModelCapability.TOOL_USE in entry.capabilities,
        "vision": False,
        "maxInputTokens": entry.context_length,
    }


def merge_copilot_config(
    existing_text: str, rendered_group: str, replace: bool
) -> MergeResult:
    """
    Merge the rendered group into an existing file.

    :param str existing_text: The current file text.
    :param str rendered_group: The text from `render_copilot_config` (an
        array with one group).
    :param bool replace: Whether a same-id model is replaced; otherwise it
        is skipped.
    :returns: The new text (tab-indented) and the names added, skipped and
        replaced, the placeholders dropped and whether anything changed.
        Groups other than ours stay equal; our group keeps its other
        fields; its placeholder models (empty id) are dropped.
    :rtype: MergeResult
    :raises InvalidEditorConfig: If `existing_text` is not strict JSON, is
        not an array of objects, or our group has a `models` that is not a
        list.
    """
    original = load_array(existing_text)
    incoming = incoming_group(rendered_group)
    document = list(original)
    position = find_group(document)
    tally = ModelTally([], [], [], 0)
    if position is None:
        document.append(incoming)
        tally.added = [str(m[NAME_KEY]) for m in incoming[MODELS_KEY]]
    else:
        document[position] = merged_group(
            document[position], incoming, replace, tally
        )
    return MergeResult(
        dump(document),
        tuple(tally.added),
        tuple(tally.skipped),
        tuple(tally.replaced),
        tally.dropped,
        document != original,
    )


def validate_copilot_write(
    written_text: str, original_text: str, rendered_group: str
) -> None:
    """
    Check a written file before it replaces the original.

    :param str written_text: What was read back from the temp file.
    :param str original_text: The text of the file before the merge.
    :param str rendered_group: The rendered group that was merged.
    :returns: Nothing; a pass means the text is a strict JSON array, holds
        our group with every rendered model id, and every other group
        equals the original.
    :rtype: None
    :raises InvalidEditorConfig: On any of those failing.
    """
    written = load_array(written_text)
    original = load_array(original_text)
    incoming = incoming_group(rendered_group)
    ours = find_group(written)
    if ours is None:
        raise InvalidEditorConfig("the Crisol group is missing")
    wanted = [m[ID_KEY] for m in incoming[MODELS_KEY]]
    present = written_ids(written[ours])
    if not all(model_id in present for model_id in wanted):
        raise InvalidEditorConfig("some Crisol models are missing")
    if others(written) != others(original):
        raise InvalidEditorConfig("another group differs from the original")


def written_ids(group: dict[str, Any]) -> list[Any]:
    """
    List the ids of the object models of a group.

    :param dict[str, Any] group: The group.
    :returns: The `id` of each object item, in order.
    :rtype: list[Any]
    """
    models = group.get(MODELS_KEY, [])
    return [m.get(ID_KEY) for m in models if isinstance(m, dict)]


def load_array(text: str) -> list[dict[str, Any]]:
    """
    Parse strict JSON that must be an array of objects.

    :param str text: The file text.
    :returns: The groups.
    :rtype: list[dict[str, Any]]
    :raises InvalidEditorConfig: On bad JSON (comments, trailing commas,
        NaN), a non-array root or an item that is not an object.
    """
    try:
        loaded = json.loads(text, parse_constant=reject_constant)
    except ValueError as error:
        raise InvalidEditorConfig(f"not strict JSON ({error})") from error
    if not isinstance(loaded, list):
        raise InvalidEditorConfig("the top level is not an array")
    if not all(isinstance(item, dict) for item in loaded):
        raise InvalidEditorConfig("an item of the array is not an object")
    return loaded


def reject_constant(name: str) -> None:
    """
    Refuse the NaN and Infinity constants Python's parser accepts.

    :param str name: The constant.
    :returns: Never.
    :rtype: None
    :raises ValueError: Always.
    """
    raise ValueError(f"{name} is not valid JSON")


def incoming_group(rendered_group: str) -> dict[str, Any]:
    """
    Read the group of the rendered text.

    :param str rendered_group: The rendered array.
    :returns: Its first group.
    :rtype: dict[str, Any]
    """
    return dict(json.loads(rendered_group)[0])


def find_group(document: list[dict[str, Any]]) -> int | None:
    """
    Find our group.

    :param list[dict[str, Any]] document: The groups.
    :returns: The index of the first customendpoint group named Crisol, or
        None.
    :rtype: int | None
    """
    for index, group in enumerate(document):
        if group.get("vendor") == VENDOR and group.get(NAME_KEY) == GROUP_NAME:
            return index
    return None


def merged_group(
    group: dict[str, Any],
    incoming: dict[str, Any],
    replace: bool,
    tally: ModelTally,
) -> dict[str, Any]:
    """
    Merge the incoming models into our existing group.

    :param dict[str, Any] group: The existing group.
    :param dict[str, Any] incoming: The rendered group.
    :param bool replace: Whether same-id models are replaced.
    :param ModelTally tally: Filled with the names touched.
    :returns: A copy of the group with the merged `models`.
    :rtype: dict[str, Any]
    :raises InvalidEditorConfig: If `models` is not a list.
    """
    models = existing_models(group)
    kept = [m for m in models if not is_placeholder(m)]
    tally.dropped = len(models) - len(kept)
    for item in incoming[MODELS_KEY]:
        merge_model(kept, item, replace, tally)
    return {**group, MODELS_KEY: kept}


def existing_models(group: dict[str, Any]) -> list[Any]:
    """
    Read the `models` of a group.

    :param dict[str, Any] group: The group.
    :returns: A copy of the list; empty when missing.
    :rtype: list[Any]
    :raises InvalidEditorConfig: If `models` is not a list.
    """
    models = group.get(MODELS_KEY, [])
    if not isinstance(models, list):
        raise InvalidEditorConfig("'models' of the Crisol group is not a list")
    return list(models)


def is_placeholder(model: Any) -> bool:
    """
    Tell if a model is the empty one VS Code adds for a new group.

    :param Any model: An item of `models`.
    :returns: True when it is an object whose `id` is the empty string.
    :rtype: bool
    """
    return isinstance(model, dict) and model.get(ID_KEY) == ""


def merge_model(
    models: list[Any], item: dict[str, Any], replace: bool, tally: ModelTally
) -> None:
    """
    Add, replace or skip one incoming model, by id.

    :param list[Any] models: The group's models; changed in place.
    :param dict[str, Any] item: The incoming model.
    :param bool replace: Whether a same-id model is replaced.
    :param ModelTally tally: Receives the name.
    :returns: Nothing.
    :rtype: None
    """
    name = str(item[NAME_KEY])
    position = find_model(models, item[ID_KEY])
    if position is None:
        models.append(item)
        tally.added.append(name)
    elif replace:
        models[position] = item
        tally.replaced.append(name)
    else:
        tally.skipped.append(name)


def find_model(models: list[Any], model_id: str) -> int | None:
    """
    Find the model with an id.

    :param list[Any] models: The existing models.
    :param str model_id: The id.
    :returns: The index of the first one with that id, or None.
    :rtype: int | None
    """
    for index, model in enumerate(models):
        if isinstance(model, dict) and model.get(ID_KEY) == model_id:
            return index
    return None


def others(document: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """
    List the groups that are not ours.

    :param list[dict[str, Any]] document: The groups.
    :returns: Every group but the first customendpoint one named Crisol.
    :rtype: list[dict[str, Any]]
    """
    ours = find_group(document)
    return [g for index, g in enumerate(document) if index != ours]


def dump(document: list[dict[str, Any]]) -> str:
    """
    Write the groups as VS Code does.

    :param list[dict[str, Any]] document: The merged groups.
    :returns: Tab-indented JSON ending in a newline.
    :rtype: str
    """
    return json.dumps(document, indent="\t", ensure_ascii=False) + "\n"


def copilot_config_path(
    edition: VsCodeEdition,
    platform: str,
    env: Mapping[str, str],
    home: Path,
) -> Path:
    """
    Build the default location of the file.

    :param VsCodeEdition edition: Which build.
    :param str platform: `sys.platform`: "win32", "darwin" or other.
    :param Mapping[str, str] env: The environment (`XDG_CONFIG_HOME`,
        `APPDATA`).
    :param Path home: The home directory.
    :returns: `<config dir>/<folder>/User/chatLanguageModels.json`.
    :rtype: Path
    """
    folders = {
        VsCodeEdition.CODE: "Code",
        VsCodeEdition.INSIDERS: "Code - Insiders",
        VsCodeEdition.VSCODIUM: "VSCodium",
    }
    base = config_dir(platform, env, home)
    return base / folders[edition] / "User" / FILE_NAME


def config_dir(platform: str, env: Mapping[str, str], home: Path) -> Path:
    """
    Pick the per-user config directory of a platform.

    :param str platform: `sys.platform`.
    :param Mapping[str, str] env: The environment.
    :param Path home: The home directory.
    :returns: `%APPDATA%` on Windows, `~/Library/Application Support` on
        macOS, else `$XDG_CONFIG_HOME` or `~/.config`.
    :rtype: Path
    """
    if platform.startswith("win"):
        appdata = env.get("APPDATA")
        return Path(appdata) if appdata else home / "AppData" / "Roaming"
    if platform == "darwin":
        return home / "Library" / "Application Support"
    xdg = env.get("XDG_CONFIG_HOME")
    return Path(xdg) if xdg else home / ".config"
