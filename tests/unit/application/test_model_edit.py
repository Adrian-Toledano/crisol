"""Tests for planning and running `model add` and `model set`.

The file work is replaced by in-memory functions; the text editing itself is
tested in `test_yaml_writer.py`.

The file is ordered constants, classes, functions, then tests.
"""

from dataclasses import dataclass, field, replace
from pathlib import Path

import pytest

from crisol.application.model_edit import (
    APPLY_HINT,
    ConfigWrite,
    EditOptions,
    EditReport,
    EditRequest,
    EditTools,
    ModelEditError,
    Parsed,
    generate_checked,
    plan_edit,
    reload_hint,
    render_report,
    run_edit,
)
from crisol.domain.model_files import MODELSCOPE, Mirror, ModelSource
from crisol.domain.model_ids import ModelId
from crisol.domain.models import (
    ModelRole,
    ModelSpec,
    Preset,
    SharedSettings,
)
from tests.unit.application.model_disk_support import models_writer

BASE_ID = "qwen3-8b-q4_k_m"
NEW_ID = "qwen3-14b-q4_k_m"
SHARED = SharedSettings(base="llama-server --port ${PORT}")


@dataclass
class Disk:
    """
    A pretend disk the fake tools read and write.

    :ivar str models: The models file text.
    :ivar str | None config: The config text, once written.
    :ivar list[str] events: The order of the writes.
    """

    models: str = "TEXT"
    config: str | None = None
    events: list[str] = field(default_factory=list)


def make_base(**changes: object) -> ModelSpec:
    """
    Build the registered base model.

    :param object changes: Fields to override.
    :returns: A base with a source and one preset.
    :rtype: ModelSpec
    """
    values: dict[str, object] = {
        "alias": BASE_ID,
        "runtime_id": BASE_ID,
        "roles": frozenset({ModelRole.CHAT}),
        "context_length": 16384,
        "file": "a.gguf",
        "source": ModelSource("org/repo", "a.gguf", "main"),
        "flags": ("--no-mmap",),
        "presets": (Preset("long", ("--x",), 32768, 300),),
    }
    values.update(changes)
    return ModelSpec(**values)  # type: ignore[arg-type]


def request(text: str, create: bool, **options: object) -> EditRequest:
    """
    Build a request.

    :param str text: The id.
    :param bool create: True for add.
    :param object options: The `EditOptions` fields.
    :returns: The request.
    :rtype: EditRequest
    """
    parsed = EditOptions(**options)  # type: ignore[arg-type]
    return EditRequest(ModelId.parse(text), parsed, create)


def plan(text: str, create: bool, **options: object) -> ModelSpec:
    """
    Plan a request against the registered base.

    :param str text: The id.
    :param bool create: True for add.
    :param object options: The `EditOptions` fields.
    :returns: The planned base spec.
    :rtype: ModelSpec
    """
    return plan_edit((make_base(),), request(text, create, **options))


def make_tools(
    disk: Disk, config_error: ModelEditError | None = None
) -> EditTools:
    """
    Build tools over a pretend disk.

    :param Disk disk: The disk.
    :param ModelEditError | None config_error: Raised by `write_config`.
    :returns: The tools. `splice` stores the new base id in the text.
    :rtype: EditTools
    """

    def splice(text: str, spec: ModelSpec) -> str:
        return f"{text}+{spec.runtime_id}:{spec.context_length}"

    def write_config(text: str) -> ConfigWrite:
        if config_error is not None:
            raise config_error
        disk.config = text
        disk.events.append("config")
        return ConfigWrite(True, False)

    return EditTools(
        read_text=lambda: disk.models,
        parse=lambda _text: ((make_base(),), SHARED),
        splice=splice,
        write_config=write_config,
        write_models=models_writer(disk),
    )


def test_a_new_base_gets_the_id_as_alias_and_chat_as_role() -> None:
    """
    `add` of a canonical id builds a base from the options.

    :returns: None; a pass means every option landed in the spec.
    :rtype: None
    """
    spec = plan(NEW_ID, True, ctx_size=4096, file="b.gguf", ttl=60)
    assert (spec.alias, spec.runtime_id) == (NEW_ID, NEW_ID)
    assert spec.roles == frozenset({ModelRole.CHAT})
    assert (spec.context_length, spec.file, spec.ttl) == (4096, "b.gguf", 60)


def test_set_changes_the_alias_of_a_base() -> None:
    """
    `set --alias` replaces the alias and leaves the id alone.

    :returns: Nothing. Passes when the alias is new and the id the same.
    :rtype: None
    """
    changed = plan(BASE_ID, False, alias="short")
    assert changed.alias == "short"
    assert changed.runtime_id == BASE_ID


def test_a_new_base_takes_roles_flags_alias_and_source() -> None:
    """
    The repeatable and source options are stored.

    :returns: None; a pass means roles, flags, alias and source are set.
    :rtype: None
    """
    spec = plan(
        NEW_ID,
        True,
        ctx_size=1,
        file="b.gguf",
        alias="big",
        roles=(ModelRole.CODE, ModelRole.CHAT),
        flags=("--a", "--b"),
        repo="org/r",
        revision="v2",
    )
    assert spec.alias == "big"
    assert spec.roles == {ModelRole.CODE, ModelRole.CHAT}
    assert spec.flags == ("--a", "--b")
    assert spec.source == ModelSource("org/r", "b.gguf", "v2")


def test_the_file_defaults_to_the_source_file() -> None:
    """
    With only `--repo` and `--source-file`, the file is the source file.

    :returns: None; a pass means file and source file match.
    :rtype: None
    """
    spec = plan(NEW_ID, True, ctx_size=1, repo="o/r", source_file="s.gguf")
    assert spec.file == "s.gguf"
    assert spec.source == ModelSource("o/r", "s.gguf", "main")


@pytest.mark.parametrize(
    ("new_id", "options", "message"),
    [
        ("Qwen-Coder", {"ctx_size": 1, "file": "a"}, "not a canonical id"),
        (NEW_ID, {"file": "a"}, "--ctx-size"),
        (NEW_ID, {"ctx_size": 1}, "--file"),
        (NEW_ID, {"ctx_size": 1, "source_file": "a"}, "--repo"),
        (NEW_ID, {"ctx_size": 1, "file": "a", "ttl": 0}, "ttl"),
        (BASE_ID, {"ctx_size": 1, "file": "a"}, "already registered"),
        (NEW_ID, {}, "nothing to set"),
    ],
)
def test_a_bad_add_of_a_base_is_an_error(
    new_id: str, options: dict[str, object], message: str
) -> None:
    """
    A non-canonical or existing id, or a missing option, is refused.

    :param str new_id: The id given.
    :param dict[str, object] options: The options given.
    :param str message: Text the error must contain.
    :returns: None; a pass means ModelEditError with that text.
    :rtype: None
    """
    with pytest.raises(ModelEditError, match=message):
        plan(new_id, True, **options)


def test_an_existing_id_that_is_not_canonical_can_still_be_set() -> None:
    """
    Strictness applies to new ids only; `set` keeps lenient ids.

    :returns: None; a pass means `code-moe` is changed.
    :rtype: None
    """
    legacy = make_base(alias="code-moe", runtime_id="code-moe")
    new = plan_edit((legacy,), request("code-moe", False, ttl=5))
    assert new.ttl == 5


def test_a_new_preset_is_added_after_the_others() -> None:
    """
    `add base:preset` appends a preset holding only what was given.

    :returns: None; a pass means two presets and the base is unchanged.
    :rtype: None
    """
    spec = plan(f"{BASE_ID}:fast", True, flags=("--y",), ttl=10)
    assert [p.name for p in spec.presets] == ["long", "fast"]
    assert spec.presets[1] == Preset("fast", ("--y",), None, 10)
    assert spec.context_length == 16384


def test_a_preset_on_an_unregistered_base_is_an_error() -> None:
    """
    `add` of a preset needs its base to exist.

    :returns: None; a pass means the error names the base.
    :rtype: None
    """
    with pytest.raises(ModelEditError, match="not registered"):
        plan(f"{NEW_ID}:long", True, ctx_size=1)


def test_an_existing_preset_cannot_be_added_again() -> None:
    """
    `add` of a preset that exists points to `set`.

    :returns: None; a pass means the error says it already exists.
    :rtype: None
    """
    with pytest.raises(ModelEditError, match="already exists"):
        plan(f"{BASE_ID}:long", True, ctx_size=1)


def test_a_preset_refuses_base_only_options() -> None:
    """
    `--file` on a preset names the option and what presets take.

    :returns: None; a pass means ModelEditError names `--file`.
    :rtype: None
    """
    with pytest.raises(ModelEditError, match="--file does not apply"):
        plan(f"{BASE_ID}:fast", True, file="x.gguf", ctx_size=1)


def test_set_changes_only_the_options_given_on_a_base() -> None:
    """
    Unnamed fields keep their value, flags are replaced as a list.

    :returns: None; a pass means ctx and flags changed, the rest did not.
    :rtype: None
    """
    spec = plan(BASE_ID, False, ctx_size=8192, flags=("--a",))
    old = make_base()
    assert (spec.context_length, spec.flags) == (8192, ("--a",))
    assert (spec.file, spec.source, spec.roles, spec.presets) == (
        old.file,
        old.source,
        old.roles,
        old.presets,
    )


def test_set_merges_a_source_option_into_the_current_source() -> None:
    """
    `--revision` alone keeps the repository and file.

    :returns: None; a pass means only the revision changed.
    :rtype: None
    """
    spec = plan(BASE_ID, False, revision="v9")
    assert spec.source == ModelSource("org/repo", "a.gguf", "v9")


def test_set_changes_a_preset_and_keeps_its_place() -> None:
    """
    `set base:preset` changes the given fields of that preset only.

    :returns: None; a pass means ctx changed and flags and ttl kept.
    :rtype: None
    """
    spec = plan(f"{BASE_ID}:long", False, ctx_size=65536)
    assert spec.presets == (Preset("long", ("--x",), 65536, 300),)


@pytest.mark.parametrize(
    "target", [NEW_ID, f"{BASE_ID}:typo", f"{NEW_ID}:long"]
)
def test_set_of_an_unknown_id_is_an_error(target: str) -> None:
    """
    A typo never creates anything; the error points to `list` and `add`.

    :param str target: An id that is not registered.
    :returns: None; a pass means ModelEditError mentions both commands.
    :rtype: None
    """
    with pytest.raises(ModelEditError, match=r"model list.*model add"):
        plan(target, False, ttl=1)


def test_set_without_options_is_an_error() -> None:
    """
    `set` with nothing to change says so.

    :returns: None; a pass means ModelEditError.
    :rtype: None
    """
    with pytest.raises(ModelEditError, match="nothing to set"):
        plan(BASE_ID, False)


def test_an_edit_writes_models_yaml_and_never_the_config() -> None:
    """
    Editing the registry must not touch llama-swap's config file.

    :returns: None; a pass means only models.yaml was written, with the
        new text, and the config writer was never called.
    :rtype: None
    """
    disk = Disk()
    report = run_edit(make_tools(disk), request(BASE_ID, False, ctx_size=9))
    assert disk.events == ["models"]
    assert disk.models == f"TEXT+{BASE_ID}:9"
    assert disk.config is None
    assert report.created is False
    assert report.model_id == BASE_ID
    assert report.models_changed is True


def test_a_set_that_changes_nothing_does_not_write_models_yaml() -> None:
    """
    When the new text equals the old one, models.yaml is not written.

    :returns: None; a pass means no models write and the report says the
        file did not change.
    :rtype: None
    """
    disk = Disk()
    tools = replace(make_tools(disk), splice=lambda text, _spec: text)
    report = run_edit(tools, request(BASE_ID, False, ctx_size=9))
    assert disk.events == []
    assert report.models_changed is False


def test_an_unchanged_edit_reports_that_nothing_changed() -> None:
    """
    No change to the file prints one line, not "updated".

    :returns: None; a pass means "nothing changed", no "updated", no
        apply hint.
    :rtype: None
    """
    report = EditReport(BASE_ID, False, False)
    text = render_report(report, Path("m.yaml"))
    assert text == f"nothing changed: {BASE_ID} already has these values"


def test_a_new_text_that_does_not_parse_is_never_written() -> None:
    """
    The spliced text goes through the registry parser before any write.

    :returns: None; a pass means the parse error escapes and nothing was
        written.
    :rtype: None
    """
    disk = Disk()
    good = make_tools(disk)

    def parse(text: str) -> Parsed:
        if "+" in text:
            raise ModelEditError("models.yaml would be invalid")
        return good.parse(text)

    with pytest.raises(ModelEditError, match="invalid"):
        run_edit(
            replace(good, parse=parse),
            request(BASE_ID, False, ctx_size=9),
        )
    assert (disk.events, disk.models) == ([], "TEXT")


def test_the_report_points_to_apply_instead_of_a_restart() -> None:
    """
    Added and updated both say the config is not loaded until `apply`.

    :returns: None; a pass means each verb, the file, and the apply line,
        with no word about the config file or docker.
    :rtype: None
    """
    models = Path("m.yaml")
    added = render_report(EditReport(BASE_ID, True, True), models)
    updated = render_report(EditReport(BASE_ID, False, True), models)
    assert added.splitlines()[0] == f"added {BASE_ID} in m.yaml"
    assert updated.splitlines()[0] == f"updated {BASE_ID} in m.yaml"
    for text in (added, updated):
        assert text.splitlines()[1] == APPLY_HINT
        assert "docker" not in text
        assert "NOT validated" not in text


def test_a_layout_the_splice_refuses_is_an_error_untouched() -> None:
    """
    A `ValueError` from the splice becomes a `ModelEditError` and the
    files on disk stay as they were.

    :returns: None. A pass means ModelEditError and an untouched disk.
    :rtype: None
    """
    disk = Disk()

    def splice(_text: str, _spec: ModelSpec) -> str:
        raise ValueError("flow style")

    tools = replace(make_tools(disk), splice=splice)
    with pytest.raises(ModelEditError, match=r"cannot edit models\.yaml"):
        run_edit(tools, request(BASE_ID, False, ctx_size=9))
    assert (disk.events, disk.models, disk.config) == ([], "TEXT", None)


def test_an_invalid_value_keeps_the_id_and_the_original_error() -> None:
    """
    The planner's `ValueError` becomes an edit error with a fixed prefix.

    :returns: None; a pass means the exact message and the original
        `ValueError` as the cause.
    :rtype: None
    """
    with pytest.raises(ModelEditError) as caught:
        plan(NEW_ID, True, ctx_size=1, file="a", ttl=0)
    cause = caught.value.__cause__
    assert isinstance(cause, ValueError)
    assert str(cause) == "ttl must be at least 1"
    assert str(caught.value) == (
        f"invalid value for '{NEW_ID}': ttl must be at least 1"
    )


def test_a_splice_error_keeps_the_original_message_as_the_cause() -> None:
    """
    The splice's `ValueError` is reported after `cannot edit models.yaml`.

    :returns: None; a pass means the exact message and the original
        `ValueError` as the cause.
    :rtype: None
    """

    def splice(_text: str, _spec: ModelSpec) -> str:
        raise ValueError("flow style")

    tools = replace(make_tools(Disk()), splice=splice)
    with pytest.raises(ModelEditError) as caught:
        run_edit(tools, request(BASE_ID, False, ctx_size=9))
    assert str(caught.value) == "cannot edit models.yaml: flow style"
    cause = caught.value.__cause__
    assert isinstance(cause, ValueError)
    assert str(cause) == "flow style"


def test_a_config_that_cannot_be_generated_is_an_edit_error() -> None:
    """
    A shared block without a base command fails with a fixed prefix.

    :returns: None; a pass means the exact message and the original
        `ValueError` as the cause.
    :rtype: None
    """
    with pytest.raises(ModelEditError) as caught:
        generate_checked((make_base(),), SharedSettings())
    cause = caught.value.__cause__
    assert isinstance(cause, ValueError)
    assert str(caught.value) == (
        "cannot generate the llama-swap config: "
        "shared.base is required to generate the config"
    )


def test_set_keeps_the_fields_it_was_not_given() -> None:
    """
    A base with a ttl keeps ctx, ttl and roles when only the alias is set.

    :returns: None; a pass means those three values are unchanged.
    :rtype: None
    """
    base = make_base(ttl=120, roles=frozenset({ModelRole.CODE}))
    spec = plan_edit((base,), request(BASE_ID, False, alias="x"))
    assert (spec.context_length, spec.ttl) == (16384, 120)
    assert spec.roles == frozenset({ModelRole.CODE})


def test_set_replaces_the_roles_when_given() -> None:
    """
    `--role` on `set` replaces the roles of the base.

    :returns: None; a pass means the new roles are the only ones.
    :rtype: None
    """
    spec = plan(BASE_ID, False, roles=(ModelRole.CODE,))
    assert spec.roles == frozenset({ModelRole.CODE})


def test_set_repo_on_a_base_without_source_uses_its_file() -> None:
    """
    `--repo` alone builds a source with the base file and branch `main`.

    :returns: None; a pass means the source file is the model file.
    :rtype: None
    """
    base = make_base(source=None, file="own.gguf")
    spec = plan_edit((base,), request(BASE_ID, False, repo="o/r"))
    assert spec.source == ModelSource("o/r", "own.gguf", "main")


def test_set_repo_keeps_the_current_source_file_and_revision() -> None:
    """
    A new repository keeps the file and revision of the current source.

    :returns: None; a pass means only the repository changed.
    :rtype: None
    """
    source = ModelSource("org/repo", "src.gguf", "v1")
    base = make_base(source=source, file="other.gguf")
    spec = plan_edit((base,), request(BASE_ID, False, repo="o/r"))
    assert spec.source == ModelSource("o/r", "src.gguf", "v1")


def test_set_repo_without_any_file_is_an_invalid_value() -> None:
    """
    No source file and no model file: the source is refused as blank.

    :returns: None; a pass means ModelEditError naming the blank file.
    :rtype: None
    """
    base = make_base(source=None, file=None)
    with pytest.raises(ModelEditError, match="file must not be blank"):
        plan_edit((base,), request(BASE_ID, False, repo="o/r"))


def test_a_source_option_without_a_repository_says_to_pass_repo() -> None:
    """
    `--revision` on a base with no source names the fix.

    :returns: None; a pass means the exact message.
    :rtype: None
    """
    base = make_base(source=None)
    with pytest.raises(ModelEditError) as caught:
        plan_edit((base,), request(BASE_ID, False, revision="v2"))
    assert str(caught.value) == (
        "--source-file and --revision need a source repository: pass --repo"
    )


def test_set_of_one_preset_leaves_the_other_presets_alone() -> None:
    """
    Only the named preset changes among several.

    :returns: None; a pass means the other preset is identical.
    :rtype: None
    """
    other = Preset("fast", ("--y",), 2048, 10)
    base = make_base(presets=(Preset("long", ("--x",), 4096, 300), other))
    spec = plan_edit((base,), request(f"{BASE_ID}:long", False, ttl=5))
    assert spec.presets[1] == other
    assert spec.presets[0] == Preset("long", ("--x",), 4096, 5)


def test_set_of_a_preset_ttl_keeps_its_ctx_size() -> None:
    """
    `--ttl` alone does not clear the context length of the preset.

    :returns: None; a pass means ctx and flags are kept.
    :rtype: None
    """
    spec = plan(f"{BASE_ID}:long", False, ttl=7)
    assert spec.presets == (Preset("long", ("--x",), 32768, 7),)


def test_a_base_only_option_on_a_preset_is_named_with_dashes() -> None:
    """
    `--source-file` is shown as typed and the message says what to use.

    :returns: None; a pass means the exact message.
    :rtype: None
    """
    with pytest.raises(ModelEditError) as caught:
        plan(f"{BASE_ID}:fast", True, source_file="x.gguf")
    assert str(caught.value) == (
        f"--source-file does not apply to the preset '{BASE_ID}:fast': a "
        "preset only takes --flag, --ctx-size and --ttl"
    )


def test_a_non_canonical_id_message_gives_format_and_examples() -> None:
    """
    The user learns the id format from the error.

    :returns: None; a pass means the exact message.
    :rtype: None
    """
    with pytest.raises(ModelEditError) as caught:
        plan("Qwen-Coder", True, ctx_size=1, file="a")
    assert str(caught.value) == (
        "'Qwen-Coder' is not a canonical id: use <family>-<size>-<quant> "
        "in lowercase, for example qwen3-8b-q4_k_m or "
        "qwen3-30b-a3b-q4_k_m"
    )


def test_missing_options_on_add_name_the_flags_to_pass() -> None:
    """
    A new model without ctx or file says which flag to add.

    :returns: None; a pass means both exact messages.
    :rtype: None
    """
    with pytest.raises(ModelEditError) as no_ctx:
        plan(NEW_ID, True, file="a")
    with pytest.raises(ModelEditError) as no_file:
        plan(NEW_ID, True, ctx_size=1)
    assert str(no_ctx.value) == "a new model needs --ctx-size"
    assert str(no_file.value) == (
        "a new model needs --file (or --repo with --source-file)"
    )


@pytest.mark.parametrize(
    "target", [NEW_ID, f"{BASE_ID}:typo", f"{NEW_ID}:long"]
)
def test_set_of_an_unknown_id_names_the_id_and_the_commands(
    target: str,
) -> None:
    """
    The unknown-id error repeats the id and lists the two commands.

    :param str target: An id that is not registered.
    :returns: None; a pass means the exact message.
    :rtype: None
    """
    with pytest.raises(ModelEditError) as caught:
        plan(target, False, ttl=1)
    assert str(caught.value) == (
        f"unknown model '{target}': 'set' changes an existing model or "
        "preset. Run 'crisol model list' to see the ids, or use "
        "'crisol model add' to create one"
    )


def test_a_preset_option_error_names_the_preset_id() -> None:
    """
    The base-only option error repeats the preset id.

    :returns: None; a pass means the id is in the message.
    :rtype: None
    """
    with pytest.raises(ModelEditError, match=f"'{BASE_ID}:fast'"):
        plan(f"{BASE_ID}:fast", True, file="x.gguf")


def test_the_reload_hint_says_whether_the_running_model_unloads() -> None:
    """
    The default hint warns about the unload; `unloads=False` does not.

    :returns: None; a pass means the two exact hints.
    :rtype: None
    """
    hint = "llama-swap reloads it within about 2 seconds"
    assert reload_hint() == f"{hint}; this unloads the running model"
    assert reload_hint(False) == hint


PIN = "ab" * 32
NEW_PIN = "cd" * 32
PINNED = ModelSource(
    "org/repo",
    "a.gguf",
    "main",
    PIN,
    (Mirror(MODELSCOPE, "mirror/repo", "master"),),
)


def test_a_new_base_can_pin_the_sha256_of_its_source() -> None:
    """
    `add --repo ... --sha256 ...` stores the pin on the new source.

    :returns: None; a pass means the source carries the digest.
    :rtype: None
    """
    spec = plan(
        NEW_ID, True, ctx_size=1, repo="o/r", file="b.gguf", sha256=PIN
    )
    assert spec.source is not None
    assert spec.source.sha256 == PIN


def test_set_sha256_pins_the_current_source_and_keeps_its_mirrors() -> None:
    """
    `set --sha256` changes only the pin.

    :returns: None; a pass means repo, file, revision and mirrors are kept.
    :rtype: None
    """
    base = make_base(source=PINNED)
    spec = plan_edit((base,), request(BASE_ID, False, sha256=NEW_PIN))
    assert spec.source is not None
    assert spec.source.sha256 == NEW_PIN
    assert spec.source.mirrors == PINNED.mirrors
    assert spec.source == PINNED


def test_set_revision_keeps_the_pin_and_the_mirrors() -> None:
    """
    A new revision of the same repository and file keeps its pin.

    :returns: None; a pass means the pin and the mirrors survive.
    :rtype: None
    """
    base = make_base(source=PINNED)
    spec = plan_edit((base,), request(BASE_ID, False, revision="v2"))
    assert spec.source is not None
    assert spec.source.revision == "v2"
    assert spec.source.sha256 == PIN
    assert spec.source.mirrors == PINNED.mirrors


def test_set_repo_of_a_pinned_source_needs_a_new_pin() -> None:
    """
    A pin belongs to one file: another repository without a new pin is
    refused and nothing changes.

    :returns: None; a pass means the message names --sha256.
    :rtype: None
    """
    base = make_base(source=PINNED)
    with pytest.raises(ModelEditError, match="--sha256"):
        plan_edit((base,), request(BASE_ID, False, repo="o/other"))


def test_set_source_file_of_a_pinned_source_needs_a_new_pin() -> None:
    """
    Another file in the same repository is another digest.

    :returns: None; a pass means the message names --sha256.
    :rtype: None
    """
    base = make_base(source=PINNED)
    with pytest.raises(ModelEditError, match="--sha256"):
        plan_edit((base,), request(BASE_ID, False, source_file="x.gguf"))


def test_set_repo_with_a_new_pin_drops_the_old_mirrors() -> None:
    """
    The mirrors of the old repository do not follow the new one.

    :returns: None; a pass means the new pin is set and mirrors are empty.
    :rtype: None
    """
    base = make_base(source=PINNED)
    spec = plan_edit(
        (base,), request(BASE_ID, False, repo="o/other", sha256=NEW_PIN)
    )
    assert spec.source is not None
    assert (spec.source.repo, spec.source.sha256) == ("o/other", NEW_PIN)
    assert spec.source.mirrors == ()


def test_a_bad_sha256_is_an_edit_error() -> None:
    """
    A digest that is not 64 lowercase hex characters is refused.

    :returns: None; a pass means ModelEditError names sha256.
    :rtype: None
    """
    with pytest.raises(ModelEditError, match="sha256"):
        plan_edit((make_base(),), request(BASE_ID, False, sha256="abc"))


def test_sha256_without_a_source_says_to_pass_repo() -> None:
    """
    `--sha256` on a base with no source names the fix.

    :returns: None; a pass means the exact message.
    :rtype: None
    """
    base = make_base(source=None)
    with pytest.raises(ModelEditError) as caught:
        plan_edit((base,), request(BASE_ID, False, sha256=PIN))
    assert str(caught.value) == (
        "--sha256 needs a source repository: pass --repo"
    )


def test_sha256_does_not_apply_to_a_preset() -> None:
    """
    A preset has no source, so the pin is a base-only option.

    :returns: None; a pass means the message names --sha256.
    :rtype: None
    """
    with pytest.raises(ModelEditError, match="--sha256 does not apply"):
        plan(f"{BASE_ID}:fast", True, sha256=PIN)
