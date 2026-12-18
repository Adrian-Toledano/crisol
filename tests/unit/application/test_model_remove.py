"""Tests for planning and running `model remove`.

The file work is replaced by in-memory functions; the text editing itself is
tested in `test_yaml_writer.py`.

The file is ordered constants, classes, functions, then tests.
"""

from dataclasses import dataclass, field, replace
from pathlib import Path

import pytest

from crisol.application.model_edit import (
    ConfigWrite,
    EditTools,
    ModelEditError,
)
from crisol.application.model_remove import (
    RemoveReport,
    RemoveRequest,
    RemoveScope,
    RemoveTools,
    render_remove_report,
    run_remove,
)
from crisol.domain.errors import (
    ModelFileNotFound,
    ModelStoreError,
    ProviderUnavailable,
)
from crisol.domain.model_ids import ModelId
from crisol.domain.models import (
    ModelRole,
    ModelSpec,
    Preset,
    SharedSettings,
)

BASE_ID = "qwen3-8b-q4_k_m"
OTHER_ID = "qwen3-14b-q4_k_m"
FILE = "a.gguf"
SHARED = SharedSettings(base="llama-server --port ${PORT}")
FILE_ONLY = RemoveScope(file=True)
PRESETS_ONLY = RemoveScope(presets=True)
EVERYTHING = RemoveScope(everything=True)
NO_SCOPE = RemoveScope()
CONFIG_FILE = Path("run/config.yaml")


@dataclass
class Disk:
    """
    A pretend disk the fake tools read and write.

    :ivar str models: The models file text.
    :ivar str | None config: The config text, once written.
    :ivar set[str] files: The model files on disk.
    :ivar list[str] events: The order of the writes.
    """

    models: str = "TEXT"
    config: str | None = None
    files: set[str] = field(default_factory=lambda: {FILE, "b.gguf"})
    events: list[str] = field(default_factory=list)


def make_spec(
    runtime_id: str, file: str | None, **changes: object
) -> ModelSpec:
    """
    Build a registered base model.

    :param str runtime_id: The id; the alias is the same.
    :param str | None file: The GGUF name.
    :param object changes: Fields to override.
    :returns: The base spec.
    :rtype: ModelSpec
    """
    values: dict[str, object] = {
        "alias": runtime_id,
        "runtime_id": runtime_id,
        "roles": frozenset({ModelRole.CHAT}),
        "context_length": 16384,
        "file": file,
    }
    values.update(changes)
    return ModelSpec(**values)  # type: ignore[arg-type]


def default_specs() -> tuple[ModelSpec, ...]:
    """
    Build the registered models: a base with two presets, and another.

    :returns: The base specs.
    :rtype: tuple[ModelSpec, ...]
    """
    presets = (
        Preset("long", ("--x",), 32768, 300),
        Preset("short", (), None, None),
    )
    return (
        make_spec(BASE_ID, FILE, presets=presets),
        make_spec(OTHER_ID, "b.gguf"),
    )


def make_edit_tools(
    disk: Disk, registered: tuple[ModelSpec, ...]
) -> EditTools:
    """
    Build the edit tools over a pretend disk.

    :param Disk disk: The disk.
    :param tuple[ModelSpec, ...] registered: The registered models.
    :returns: The tools. `splice` writes a marker with the preset names.
    :rtype: EditTools
    """

    def splice(text: str, spec: ModelSpec) -> str:
        names = ",".join(preset.name for preset in spec.presets)
        return f"{text}+{spec.runtime_id}[{names}]"

    def write_config(text: str) -> ConfigWrite:
        disk.config = text
        disk.events.append("config")
        return ConfigWrite(True, False)

    def write_models(text: str) -> None:
        disk.models = text
        disk.events.append("models")

    return EditTools(
        read_text=lambda: disk.models,
        parse=lambda _text: (registered, SHARED),
        splice=splice,
        write_config=write_config,
        write_models=write_models,
    )


def make_tools(
    disk: Disk,
    specs: tuple[ModelSpec, ...] | None = None,
    running: tuple[str, ...] = (),
    reachable: bool = True,
) -> RemoveTools:
    """
    Build tools over a pretend disk.

    :param Disk disk: The disk.
    :param tuple[ModelSpec, ...] | None specs: The registered models.
    :param tuple[str, ...] running: The ids llama-swap has loaded.
    :param bool reachable: False makes the runtime raise.
    :returns: The tools. `delete_entry` writes a marker.
    :rtype: RemoveTools
    """
    registered = specs if specs is not None else default_specs()

    def running_ids() -> list[str]:
        if not reachable:
            raise ProviderUnavailable("llama-swap is down")
        return list(running)

    def remove_file(name: str) -> None:
        if name not in disk.files:
            raise ModelFileNotFound(name)
        disk.files.discard(name)
        disk.events.append("file")

    return RemoveTools(
        edit=make_edit_tools(disk, registered),
        delete_entry=lambda text, runtime_id: f"{text}-{runtime_id}",
        running_ids=running_ids,
        file_names=lambda: tuple(sorted(disk.files)),
        remove_file=remove_file,
    )


def remove(
    disk: Disk, text: str, scope: RemoveScope, **tool_options: object
) -> RemoveReport:
    """
    Run a removal over a pretend disk.

    :param Disk disk: The disk.
    :param str text: The id.
    :param RemoveScope scope: The parts to remove.
    :param object tool_options: Passed to `make_tools`.
    :returns: The report.
    :rtype: RemoveReport
    """
    tools = make_tools(disk, **tool_options)  # type: ignore[arg-type]
    return run_remove(tools, RemoveRequest(ModelId.parse(text), scope))


def refused(text: str, scope: RemoveScope, **tool_options: object) -> str:
    """
    Run a removal that must be refused and check nothing changed.

    :param str text: The id.
    :param RemoveScope scope: The parts to remove.
    :param object tool_options: Passed to `make_tools`.
    :returns: The error message.
    :rtype: str
    """
    disk = Disk()
    with pytest.raises(ModelEditError) as caught:
        remove(disk, text, scope, **tool_options)
    assert disk == Disk()
    return str(caught.value)


def test_file_only_deletes_the_file_and_nothing_else() -> None:
    """
    `--file` leaves models.yaml and the llama-swap config alone.

    :returns: None; a pass means only the file went and no config was
        written.
    :rtype: None
    """
    disk = Disk()
    report = remove(disk, BASE_ID, FILE_ONLY)
    assert disk.events == ["file"]
    assert disk.files == {"b.gguf"}
    assert disk.models == "TEXT"
    assert report.config is None


def test_presets_only_drops_every_preset_and_keeps_the_file() -> None:
    """
    `--presets` rewrites the base without presets and regenerates.

    :returns: None; a pass means the entry has no presets, the config was
        written and the file is still there.
    :rtype: None
    """
    disk = Disk()
    remove(disk, BASE_ID, PRESETS_ONLY)
    assert disk.models == f"TEXT+{BASE_ID}[]"
    assert disk.config is not None
    assert disk.files == {FILE, "b.gguf"}


def test_all_removes_config_then_models_then_the_file() -> None:
    """
    `--all` writes in the order that leaves a consistent state on failure.

    :returns: None; a pass means config, models, then file, with the entry
        deleted.
    :rtype: None
    """
    disk = Disk()
    remove(disk, BASE_ID, EVERYTHING)
    assert disk.events == ["config", "models", "file"]
    assert disk.models == f"TEXT-{BASE_ID}"
    assert disk.files == {"b.gguf"}


def test_file_and_presets_can_be_combined() -> None:
    """
    `--file --presets` does both and keeps the base entry.

    :returns: None; a pass means presets dropped and file deleted.
    :rtype: None
    """
    disk = Disk()
    remove(disk, BASE_ID, RemoveScope(file=True, presets=True))
    assert disk.events == ["config", "models", "file"]
    assert disk.models == f"TEXT+{BASE_ID}[]"


def test_a_preset_id_removes_only_that_preset() -> None:
    """
    `base:preset` drops one preset and never touches a file.

    :returns: None; a pass means the other preset stays and no file went.
    :rtype: None
    """
    disk = Disk()
    remove(disk, f"{BASE_ID}:long", NO_SCOPE)
    assert disk.models == f"TEXT+{BASE_ID}[short]"
    assert disk.events == ["config", "models"]
    assert disk.files == {FILE, "b.gguf"}


def test_a_failing_config_write_leaves_everything_unchanged() -> None:
    """
    A config that cannot be written stops before models.yaml and the file.

    :returns: None; a pass means the error propagates and nothing else was
        written.
    :rtype: None
    """
    disk = Disk()
    tools = make_tools(disk)

    def reject(_text: str) -> ConfigWrite:
        raise ModelEditError("llama-swap rejected the generated config")

    broken = RemoveTools(
        edit=EditTools(
            tools.edit.read_text,
            tools.edit.parse,
            tools.edit.splice,
            reject,
            tools.edit.write_models,
        ),
        delete_entry=tools.delete_entry,
        running_ids=tools.running_ids,
        file_names=tools.file_names,
        remove_file=tools.remove_file,
    )
    request = RemoveRequest(ModelId.parse(BASE_ID), EVERYTHING)
    with pytest.raises(ModelEditError):
        run_remove(broken, request)
    assert disk == Disk()


@pytest.mark.parametrize("running", [BASE_ID, f"{BASE_ID}:long"])
@pytest.mark.parametrize("scope", [FILE_ONLY, PRESETS_ONLY, EVERYTHING])
def test_a_loaded_model_or_preset_blocks_every_base_form(
    running: str, scope: RemoveScope
) -> None:
    """
    The base or any of its presets being loaded refuses the removal.

    :param str running: The loaded id.
    :param RemoveScope scope: The parts asked for.
    :returns: None; a pass means a refusal naming the loaded id.
    :rtype: None
    """
    message = refused(BASE_ID, scope, running=(running,))
    assert running in message
    assert "loaded" in message


def test_a_loaded_preset_blocks_removing_that_preset() -> None:
    """
    The preset itself being loaded refuses its removal.

    :returns: None; a pass means a refusal naming it.
    :rtype: None
    """
    message = refused(
        f"{BASE_ID}:long", NO_SCOPE, running=(f"{BASE_ID}:long",)
    )
    assert f"{BASE_ID}:long" in message


def test_other_loaded_models_do_not_block() -> None:
    """
    A different model, or a base whose name only starts the same, is fine.

    :returns: None; a pass means the removal went through.
    :rtype: None
    """
    disk = Disk()
    running = (OTHER_ID, f"{BASE_ID}x", f"{BASE_ID}:short")
    remove(disk, f"{BASE_ID}:long", NO_SCOPE, running=running)
    assert disk.events == ["config", "models"]


def test_a_loaded_model_with_a_longer_name_does_not_block_a_base() -> None:
    """
    Only the base itself and `<base>:<preset>` count as loaded.

    :returns: None; a pass means a loaded id that starts with the base
        name, without a colon, did not stop the removal.
    :rtype: None
    """
    disk = Disk()
    remove(disk, BASE_ID, EVERYTHING, running=(f"{BASE_ID}2",))
    assert disk.events == ["config", "models", "file"]


def test_a_file_that_cannot_be_deleted_says_what_already_changed() -> None:
    """
    The file is deleted last; if that fails the entry is already gone.

    :returns: None; a pass means the error is a ModelEditError that says
        the entry and config changed and names the file to delete.
    :rtype: None
    """
    disk = Disk()
    tools = make_tools(disk)

    def fail(_name: str) -> None:
        raise ModelStoreError("permission denied")

    broken = replace(tools, remove_file=fail)
    request = RemoveRequest(ModelId.parse(BASE_ID), EVERYTHING)
    with pytest.raises(ModelEditError) as caught:
        run_remove(broken, request)
    message = str(caught.value)
    assert "permission denied" in message
    assert "already" in message
    assert f"Delete {FILE} by hand" in message
    assert disk.events == ["config", "models"]


def test_a_file_that_vanished_after_the_check_says_what_changed() -> None:
    """
    A file that disappears between the check and the delete is reported
    like any other delete failure.

    :returns: None; a pass means a ModelEditError that names the file and
        says the entry already changed.
    :rtype: None
    """
    disk = Disk()
    tools = make_tools(disk)

    def vanish(name: str) -> None:
        raise ModelFileNotFound(name)

    request = RemoveRequest(ModelId.parse(BASE_ID), EVERYTHING)
    with pytest.raises(ModelEditError, match="already"):
        run_remove(replace(tools, remove_file=vanish), request)


def test_a_file_only_failure_says_nothing_else_changed() -> None:
    """
    With `--file` alone no yaml was touched, and the message says so.

    :returns: None; a pass means the message does not claim the entry or
        the config changed.
    :rtype: None
    """
    disk = Disk()
    tools = make_tools(disk)

    def fail(_name: str) -> None:
        raise ModelStoreError("disk error")

    request = RemoveRequest(ModelId.parse(BASE_ID), FILE_ONLY)
    with pytest.raises(ModelEditError) as caught:
        run_remove(replace(tools, remove_file=fail), request)
    assert "nothing else was changed" in str(caught.value)


def test_a_models_file_that_cannot_be_written_says_the_config_changed() -> (
    None
):
    """
    The config is written first; if models.yaml then fails, the config is
    already new and the message says so.

    :returns: None; a pass means a ModelEditError that names the config
        and the OS error, and the file was not deleted.
    :rtype: None
    """
    disk = Disk()
    tools = make_tools(disk)

    def fail(_text: str) -> None:
        raise OSError("read-only file system")

    broken = replace(tools, edit=replace(tools.edit, write_models=fail))
    request = RemoveRequest(ModelId.parse(BASE_ID), EVERYTHING)
    with pytest.raises(ModelEditError) as caught:
        run_remove(broken, request)
    message = str(caught.value)
    assert "read-only file system" in message
    assert "llama-swap config was already written" in message
    assert disk.events == ["config"]
    assert disk.files == {FILE, "b.gguf"}


def test_a_layout_that_cannot_be_edited_is_an_edit_error() -> None:
    """
    A `ValueError` from the entry deletion becomes a ModelEditError, and
    nothing is written.

    :returns: None; a pass means ModelEditError with the reason and an
        untouched disk.
    :rtype: None
    """
    disk = Disk()
    tools = make_tools(disk)

    def cannot(_text: str, _runtime_id: str) -> str:
        raise ValueError("models is not a block list")

    request = RemoveRequest(ModelId.parse(BASE_ID), EVERYTHING)
    with pytest.raises(ModelEditError, match="block list"):
        run_remove(replace(tools, delete_entry=cannot), request)
    assert disk == Disk()


def test_an_unreachable_llama_swap_is_an_error_not_a_skip() -> None:
    """
    The loaded check is never skipped when llama-swap does not answer.

    :returns: None; a pass means a refusal saying it cannot tell.
    :rtype: None
    """
    message = refused(BASE_ID, EVERYTHING, reachable=False)
    assert "llama-swap is down" in message


def test_a_file_shared_with_another_entry_is_refused() -> None:
    """
    Deleting a file that another base uses is refused, naming that base.

    :returns: None; a pass means the other base's id is in the message.
    :rtype: None
    """
    specs = (*default_specs(), make_spec("qwen3-4b-q4_k_m", FILE))
    for scope in (FILE_ONLY, EVERYTHING):
        assert "qwen3-4b-q4_k_m" in refused(BASE_ID, scope, specs=specs)


def test_a_shared_file_does_not_block_removing_presets() -> None:
    """
    Only the file parts check sharing.

    :returns: None; a pass means `--presets` goes through.
    :rtype: None
    """
    disk = Disk()
    specs = (*default_specs(), make_spec("qwen3-4b-q4_k_m", FILE))
    remove(disk, BASE_ID, PRESETS_ONLY, specs=specs)
    assert disk.events == ["config", "models"]


def test_an_unknown_id_is_an_error() -> None:
    """
    A base or preset that is not registered fails and names the id.

    :returns: None; a pass means both refusals name the id.
    :rtype: None
    """
    assert "nope-1b-q4" in refused("nope-1b-q4", FILE_ONLY)
    assert f"{BASE_ID}:zzz" in refused(f"{BASE_ID}:zzz", NO_SCOPE)


def test_a_base_without_a_file_cannot_remove_a_file() -> None:
    """
    `--file` and `--all` need the base to name a file.

    :returns: None; a pass means a refusal saying there is no file.
    :rtype: None
    """
    specs = (make_spec(BASE_ID, None),)
    for scope in (FILE_ONLY, EVERYTHING):
        assert "no file" in refused(BASE_ID, scope, specs=specs)


def test_all_still_removes_the_entry_when_the_file_is_missing() -> None:
    """
    `--all` with the GGUF already gone removes the presets and the entry.

    :returns: None; a pass means the entry went, the report says the file
        was already missing, and no file deletion was attempted.
    :rtype: None
    """
    disk = Disk(files={"b.gguf"})
    report = remove(disk, BASE_ID, EVERYTHING)
    assert disk.events == ["config", "models"]
    assert report.parts == (
        f"file {FILE} (already missing)",
        "presets long, short",
        f"entry {BASE_ID}",
    )


def test_file_alone_is_still_refused_when_the_file_is_missing() -> None:
    """
    `--file` on a missing GGUF stays an error: there is nothing to do.

    :returns: None; a pass means a refusal naming the file.
    :rtype: None
    """
    disk = Disk(files={"b.gguf"})
    with pytest.raises(ModelEditError) as caught:
        remove(disk, BASE_ID, FILE_ONLY)
    assert "not on disk" in str(caught.value)
    assert disk == Disk(files={"b.gguf"})


def test_presets_without_any_is_an_error() -> None:
    """
    `--presets` on a base that has none says so.

    :returns: None; a pass means a refusal saying it has no presets.
    :rtype: None
    """
    specs = (make_spec(BASE_ID, FILE),)
    assert "no presets" in refused(BASE_ID, PRESETS_ONLY, specs=specs)


def test_a_bare_base_lists_the_flags() -> None:
    """
    `remove <base>` with no flag is an error that names the flags.

    :returns: None; a pass means all three flags are in the message.
    :rtype: None
    """
    message = refused(BASE_ID, NO_SCOPE)
    for flag in ("--file", "--presets", "--all"):
        assert flag in message


def test_flags_with_a_preset_id_are_an_error() -> None:
    """
    A preset id takes no flag, so a file is never deleted by mistake.

    :returns: None; a pass means each flag is refused.
    :rtype: None
    """
    for scope in (FILE_ONLY, PRESETS_ONLY, EVERYTHING):
        assert "preset" in refused(f"{BASE_ID}:long", scope)


def test_all_with_other_flags_is_an_error() -> None:
    """
    `--all` already includes the other parts; mixing is refused.

    :returns: None; a pass means a refusal.
    :rtype: None
    """
    scope = RemoveScope(file=True, everything=True)
    assert "--all" in refused(BASE_ID, scope)


def test_the_report_says_what_was_removed_and_the_config() -> None:
    """
    The text names the parts, the config outcome and the restart hint.

    :returns: None; a pass means the parts, the NOT validated line and the
        restart hint are there, and a file-only report has no config line.
    :rtype: None
    """
    disk = Disk()
    report = remove(disk, BASE_ID, EVERYTHING)
    text = render_remove_report(report, CONFIG_FILE)
    assert BASE_ID in text
    assert FILE in text
    assert "NOT validated" in text
    assert "up -d --force-recreate llama-swap" in text
    assert "-f run/compose.yaml" in text
    only = remove(Disk(), BASE_ID, FILE_ONLY)
    assert "run/config.yaml" not in render_remove_report(only, CONFIG_FILE)


def test_all_with_presets_is_an_error() -> None:
    """
    `--all --presets` is as much a conflict as `--all --file`.

    :returns: None; a pass means a refusal naming --all.
    :rtype: None
    """
    scope = RemoveScope(presets=True, everything=True)
    assert "--all" in refused(BASE_ID, scope)


def test_the_all_report_lists_file_presets_and_entry_in_order() -> None:
    """
    The parts read file, then the presets by name, then the entry.

    :returns: None; a pass means exactly those three phrases.
    :rtype: None
    """
    report = remove(Disk(), BASE_ID, EVERYTHING)
    assert report.parts == (
        f"file {FILE}",
        "presets long, short",
        f"entry {BASE_ID}",
    )


def test_no_restart_hint_when_the_config_was_not_written() -> None:
    """
    An unchanged config needs no recreate.

    :returns: None; a pass means the report says the config is up to date
        and has no recreate hint.
    :rtype: None
    """
    report = RemoveReport(BASE_ID, ("preset x",), ConfigWrite(False, False))
    text = render_remove_report(report, CONFIG_FILE)
    assert "already up to date" in text
    assert "recreate" not in text
