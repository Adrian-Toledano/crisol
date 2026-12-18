"""Tests for planning and running `model add` and `model set`.

The file work is replaced by in-memory functions; the text editing itself is
tested in `test_yaml_writer.py`.

The file is ordered constants, classes, functions, then tests.
"""

from dataclasses import dataclass, field, replace
from pathlib import Path

import pytest

from crisol.application.model_edit import (
    ConfigWrite,
    EditOptions,
    EditReport,
    EditRequest,
    EditTools,
    ModelEditError,
    plan_edit,
    render_report,
    run_edit,
)
from crisol.domain.model_files import ModelSource
from crisol.domain.model_ids import ModelId
from crisol.domain.models import (
    ModelRole,
    ModelSpec,
    Preset,
    SharedSettings,
)

BASE_ID = "qwen3-8b-q4_k_m"
NEW_ID = "qwen3-14b-q4_k_m"
SHARED = SharedSettings(base="llama-server --port ${PORT}")
HINT = "docker compose -f run/compose.yaml up -d --force-recreate llama-swap"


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

    def write_models(text: str) -> None:
        disk.models = text
        disk.events.append("models")

    return EditTools(
        read_text=lambda: disk.models,
        parse=lambda _text: ((make_base(),), SHARED),
        splice=splice,
        write_config=write_config,
        write_models=write_models,
    )


def run_edit_report(created: bool, outcome: ConfigWrite) -> EditReport:
    """
    Build a report.

    :param bool created: True for add.
    :param ConfigWrite outcome: The config write.
    :returns: The report.
    :rtype: EditReport
    """
    return EditReport(BASE_ID, created, outcome, True)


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


def test_the_config_is_written_before_models_yaml() -> None:
    """
    If llama-swap would reject the config, models.yaml is still untouched.

    :returns: None; a pass means config first, then models, new text kept.
    :rtype: None
    """
    disk = Disk()
    report = run_edit(make_tools(disk), request(BASE_ID, False, ctx_size=9))
    assert disk.events == ["config", "models"]
    assert disk.models == f"TEXT+{BASE_ID}:9"
    assert disk.config is not None
    assert f"{BASE_ID}:" in disk.config
    assert report.created is False
    assert report.model_id == BASE_ID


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
    assert "models" not in disk.events
    assert report.models_changed is False


def test_an_unchanged_edit_reports_that_nothing_changed() -> None:
    """
    No change to either file prints one line, not "updated".

    :returns: None; a pass means "nothing changed", no "updated", no
        recreate hint.
    :rtype: None
    """
    report = EditReport(BASE_ID, False, ConfigWrite(False, False), False)
    text = render_report(report, Path("m.yaml"), Path("run/c.yaml"))
    assert text == f"nothing changed: {BASE_ID} already has these values"


def test_a_rejected_config_changes_nothing() -> None:
    """
    A config error leaves models.yaml as it was.

    :returns: None; a pass means no write happened and the error escaped.
    :rtype: None
    """
    disk = Disk()
    tools = make_tools(disk, ModelEditError("llama-swap rejected it"))
    with pytest.raises(ModelEditError, match="rejected"):
        run_edit(tools, request(BASE_ID, False, ctx_size=9))
    assert (disk.events, disk.models) == ([], "TEXT")


def test_a_registry_without_a_launch_macro_cannot_generate() -> None:
    """
    A missing `shared.base` is an edit error and nothing is written.

    :returns: None; a pass means ModelEditError and no writes.
    :rtype: None
    """
    disk = Disk()
    tools = make_tools(disk)
    tools = EditTools(
        tools.read_text,
        lambda _text: ((make_base(),), SharedSettings()),
        tools.splice,
        tools.write_config,
        tools.write_models,
    )
    with pytest.raises(ModelEditError, match=r"shared\.base"):
        run_edit(tools, request(BASE_ID, False, ctx_size=9))
    assert disk.events == []


def test_the_report_says_whether_the_config_was_validated() -> None:
    """
    Not validated is stated, validated is stated, unchanged is stated.

    :returns: None; a pass means each case has its own wording.
    :rtype: None
    """
    models, config = Path("m.yaml"), Path("run/c.yaml")

    def text(created: bool, outcome: ConfigWrite) -> str:
        report = run_edit_report(created, outcome)
        return render_report(report, models, config)

    unchecked = text(True, ConfigWrite(True, False))
    checked = text(False, ConfigWrite(True, True))
    same = text(False, ConfigWrite(False, False))
    assert unchecked.startswith(f"added {BASE_ID} in m.yaml")
    assert "NOT validated" in unchecked
    assert HINT in unchecked
    assert "unloads the running model" in unchecked
    assert checked.startswith("updated")
    assert "(validated" in checked
    assert "NOT" not in checked
    assert "up to date" in same
    assert "recreate" not in same
