"""Tests for planning and running `model remove`.

The file work is replaced by in-memory functions; the text editing itself is
tested in `test_yaml_writer.py`.

The file is ordered constants, classes, functions, then tests.
"""

from dataclasses import dataclass, field, replace

import pytest

from crisol.application.model_edit import (
    APPLY_HINT,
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
    ConfigError,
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
from tests.unit.application.model_disk_support import models_writer

BASE_ID = "qwen3-8b-q4_k_m"
OTHER_ID = "qwen3-14b-q4_k_m"
FILE = "a.gguf"
SHARED = SharedSettings(base="llama-server --port ${PORT}")
FILE_ONLY = RemoveScope(file=True)
PRESETS_ONLY = RemoveScope(presets=True)
EVERYTHING = RemoveScope(everything=True)
NO_SCOPE = RemoveScope()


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

    return EditTools(
        read_text=lambda: disk.models,
        parse=lambda _text: (registered, SHARED),
        splice=splice,
        write_config=write_config,
        write_models=models_writer(disk),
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
    assert report.models_changed is False


def test_presets_only_drops_every_preset_and_keeps_the_file() -> None:
    """
    `--presets` rewrites the base without presets, not the config.

    :returns: None; a pass means the entry has no presets, the config was
        not written and the file is still there.
    :rtype: None
    """
    disk = Disk()
    remove(disk, BASE_ID, PRESETS_ONLY)
    assert disk.models == f"TEXT+{BASE_ID}[]"
    assert disk.config is None
    assert disk.files == {FILE, "b.gguf"}


def test_all_removes_models_then_the_file_and_never_the_config() -> None:
    """
    `--all` writes models.yaml, then deletes the file last.

    :returns: None; a pass means models, then file, the entry deleted and
        the llama-swap config untouched.
    :rtype: None
    """
    disk = Disk()
    remove(disk, BASE_ID, EVERYTHING)
    assert disk.events == ["models", "file"]
    assert disk.config is None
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
    assert disk.events == ["models", "file"]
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
    assert disk.events == ["models"]
    assert disk.files == {FILE, "b.gguf"}


def test_a_new_models_text_that_does_not_parse_changes_nothing() -> None:
    """
    The edited text goes through the registry parser before any write.

    :returns: None; a pass means the error propagates and nothing was
        written or deleted.
    :rtype: None
    """
    disk = Disk()
    tools = make_tools(disk)

    def parse(text: str) -> tuple[tuple[ModelSpec, ...], SharedSettings]:
        if text != "TEXT":
            raise ConfigError("models.yaml would be invalid")
        return tools.edit.parse(text)

    broken = replace(tools, edit=replace(tools.edit, parse=parse))
    request = RemoveRequest(ModelId.parse(BASE_ID), EVERYTHING)
    with pytest.raises(ConfigError):
        run_remove(broken, request)
    assert disk == Disk()


@pytest.mark.parametrize("running", [BASE_ID, f"{BASE_ID}:long"])
@pytest.mark.parametrize("scope", [FILE_ONLY, EVERYTHING])
def test_a_loaded_model_or_preset_blocks_deleting_its_file(
    running: str, scope: RemoveScope
) -> None:
    """
    The base or any of its presets being loaded refuses a file deletion.

    :param str running: The loaded id.
    :param RemoveScope scope: The parts asked for.
    :returns: None; a pass means a refusal naming the loaded id.
    :rtype: None
    """
    message = refused(BASE_ID, scope, running=(running,))
    assert running in message
    assert "loaded" in message


def test_removing_presets_does_not_ask_the_runtime() -> None:
    """
    Presets are only in models.yaml, so nothing is reloaded and nothing
    needs to be unloaded first.

    :returns: None; a pass means `--presets` and a preset id go through
        although the base is loaded and llama-swap cannot even be asked.
    :rtype: None
    """
    for scope, text in (
        (PRESETS_ONLY, BASE_ID),
        (NO_SCOPE, f"{BASE_ID}:long"),
    ):
        disk = Disk()
        remove(disk, text, scope, running=(BASE_ID,), reachable=False)
        assert disk.events == ["models"]


def test_other_loaded_models_do_not_block() -> None:
    """
    A different model, or a base whose name only starts the same, is fine.

    :returns: None; a pass means the removal went through.
    :rtype: None
    """
    disk = Disk()
    running = (OTHER_ID, f"{BASE_ID}x")
    remove(disk, BASE_ID, EVERYTHING, running=running)
    assert disk.events == ["models", "file"]


def test_a_loaded_model_with_a_longer_name_does_not_block_a_base() -> None:
    """
    Only the base itself and `<base>:<preset>` count as loaded.

    :returns: None; a pass means a loaded id that starts with the base
        name, without a colon, did not stop the removal.
    :rtype: None
    """
    disk = Disk()
    remove(disk, BASE_ID, EVERYTHING, running=(f"{BASE_ID}2",))
    assert disk.events == ["models", "file"]


def test_a_file_that_cannot_be_deleted_says_what_already_changed() -> None:
    """
    The file is deleted last; if that fails the entry is already gone.

    :returns: None; a pass means the error is a ModelEditError that says
        models.yaml changed and names the file to delete.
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
    assert "models.yaml was already changed" in message
    assert disk.events == ["models"]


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

    :returns: None; a pass means the message does not claim the entry
        changed.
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


def test_a_models_file_that_cannot_be_written_says_nothing_changed() -> None:
    """
    models.yaml is written before the file is deleted; if it fails, the
    file stays and the message says nothing was changed.

    :returns: None; a pass means a ModelEditError that names the OS error
        and says nothing was changed, and the file was not deleted.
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
    assert "nothing was changed" in message
    assert disk.events == []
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

    :returns: None; a pass means a refusal saying it cannot tell, for
        both forms that delete a file.
    :rtype: None
    """
    for scope in (FILE_ONLY, EVERYTHING):
        message = refused(BASE_ID, scope, reachable=False)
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
    assert disk.events == ["models"]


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
    assert disk.events == ["models"]
    assert report.parts == (
        f"file {FILE} (already missing)",
        "presets long, short",
        f"the entry {BASE_ID}",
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


def test_the_report_names_the_parts_and_points_to_apply() -> None:
    """
    A removal that changed models.yaml says to run `model apply`; one that
    only deleted a file does not.

    :returns: None; a pass means the parts and the apply line are there
        for the entry removal, and a file-only report has neither the
        apply line nor anything about the config.
    :rtype: None
    """
    report = remove(Disk(), BASE_ID, EVERYTHING)
    text = render_remove_report(report)
    assert BASE_ID in text
    assert FILE in text
    assert text.splitlines()[1] == APPLY_HINT
    assert "docker" not in text
    only = remove(Disk(), BASE_ID, FILE_ONLY)
    assert render_remove_report(only) == (f"removed file {FILE} of {BASE_ID}")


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
        f"the entry {BASE_ID}",
    )


def test_the_report_does_not_repeat_the_id_for_a_preset() -> None:
    """
    A preset removal reads "removed preset 'x' from <base>".

    :returns: None; a pass means the first line is exactly that.
    :rtype: None
    """
    report = remove(Disk(), f"{BASE_ID}:long", RemoveScope())
    first = render_remove_report(report).splitlines()[0]
    assert first == f"removed preset 'long' from {BASE_ID}"


def test_the_report_does_not_repeat_the_id_for_the_entry() -> None:
    """
    An entry removal says "the entry <id>" with no " of <id>" after it.

    :returns: None; a pass means the id appears once on the first line.
    :rtype: None
    """
    report = remove(Disk(), BASE_ID, EVERYTHING)
    first = render_remove_report(report).splitlines()[0]
    assert first.endswith(f"the entry {BASE_ID}")
    assert first.count(BASE_ID) == 1


def test_the_report_joins_two_parts_with_a_comma_and_a_space() -> None:
    """
    Two removed parts are listed on one line separated by ", ".

    :returns: None; a pass means the first line is exactly the two parts
        joined by a comma and a space, then the owner.
    :rtype: None
    """
    report = RemoveReport("m", ("file a.gguf", "preset 'x'"), False)
    assert render_remove_report(report) == "removed file a.gguf, preset 'x'"


def test_flags_with_a_preset_id_say_to_remove_it_with_no_flag() -> None:
    """
    The refusal ends with what to do instead.

    :returns: None; a pass means the exact message.
    :rtype: None
    """
    message = refused(f"{BASE_ID}:long", FILE_ONLY)
    assert message == (
        f"'{BASE_ID}:long' is a preset: --file, --presets and --all apply "
        "to a base model only. Remove the preset with no flag"
    )


def test_all_with_other_flags_says_which_flags_to_drop() -> None:
    """
    The refusal names the two flags that `--all` makes redundant.

    :returns: None; a pass means the exact message.
    :rtype: None
    """
    scope = RemoveScope(file=True, everything=True)
    assert refused(BASE_ID, scope) == (
        "--all already removes the file and the presets: drop "
        "--file and --presets"
    )


def test_a_shared_file_message_names_the_other_entry() -> None:
    """
    The refusal says which entry uses the file and that nothing is deleted.

    :returns: None; a pass means the exact message.
    :rtype: None
    """
    specs = (*default_specs(), make_spec("qwen3-4b-q4_k_m", FILE))
    assert refused(BASE_ID, FILE_ONLY, specs=specs) == (
        f"{FILE} is also used by 'qwen3-4b-q4_k_m': not deleting it"
    )


def test_a_loaded_model_message_gives_the_unload_command() -> None:
    """
    The refusal names the loaded id and the command that unloads it.

    :returns: None; a pass means the exact message.
    :rtype: None
    """
    message = refused(BASE_ID, FILE_ONLY, running=(f"{BASE_ID}:long",))
    assert message == (
        f"'{BASE_ID}:long' is loaded in llama-swap: unload it first with "
        "'crisol runtime unload <id>' (or '--all') and try again"
    )


def test_an_unreachable_runtime_message_says_to_start_llama_swap() -> None:
    """
    The refusal gives the reason and what to do.

    :returns: None; a pass means the exact message.
    :rtype: None
    """
    message = refused(BASE_ID, FILE_ONLY, reachable=False)
    assert message == (
        f"cannot tell whether '{BASE_ID}' is loaded: llama-swap is down. "
        "Start llama-swap and try again"
    )


def test_an_unwritable_models_file_message_says_what_to_do() -> None:
    """
    The message gives the OS error and says to fix it and run again.

    :returns: None; a pass means the exact message.
    :rtype: None
    """
    tools = make_tools(Disk())

    def fail(_text: str) -> None:
        raise OSError("read-only file system")

    broken = replace(tools, edit=replace(tools.edit, write_models=fail))
    request = RemoveRequest(ModelId.parse(BASE_ID), EVERYTHING)
    with pytest.raises(ModelEditError) as caught:
        run_remove(broken, request)
    assert str(caught.value) == (
        "cannot write models.yaml: read-only file system; nothing was "
        "changed. Fix the problem and run the command again"
    )


def test_an_entry_layout_error_keeps_the_prefix_and_the_reason() -> None:
    """
    The `ValueError` text follows `cannot edit models.yaml`.

    :returns: None; a pass means the exact message.
    :rtype: None
    """
    tools = make_tools(Disk())

    def cannot(_text: str, _runtime_id: str) -> str:
        raise ValueError("models is not a block list")

    request = RemoveRequest(ModelId.parse(BASE_ID), EVERYTHING)
    with pytest.raises(ModelEditError) as caught:
        run_remove(replace(tools, delete_entry=cannot), request)
    assert str(caught.value) == (
        "cannot edit models.yaml: models is not a block list"
    )


@pytest.mark.parametrize(
    ("scope", "done"),
    [
        (EVERYTHING, "models.yaml was already changed"),
        (FILE_ONLY, "nothing else was changed"),
    ],
)
def test_a_delete_failure_message_is_complete(
    scope: RemoveScope, done: str
) -> None:
    """
    The delete failure names the file, the cause, what changed and the fix.

    :param RemoveScope scope: What was asked.
    :param str done: What the message says already happened.
    :returns: None; a pass means the exact message.
    :rtype: None
    """
    tools = make_tools(Disk())

    def fail(_name: str) -> None:
        raise ModelStoreError("disk error")

    request = RemoveRequest(ModelId.parse(BASE_ID), scope)
    with pytest.raises(ModelEditError) as caught:
        run_remove(replace(tools, remove_file=fail), request)
    assert str(caught.value) == (
        f"cannot delete {FILE}: disk error; {done}. Delete {FILE} by hand"
    )
