"""Tests for `crisol doctor`.

They run the command through Typer's `CliRunner`, on the all-fake defaults
or on a container that the tests put in place of `build_container`.

The file is ordered constants, classes, functions, then tests.
"""

import json
from dataclasses import replace
from pathlib import Path

import pytest
from typer.testing import CliRunner

from crisol.application.doctor.check import Check, Status
from crisol.application.doctor.ui_checks import TagSource
from crisol.application.editor_entries import EditorSource
from crisol.bootstrap import Container
from crisol.config.settings import Settings
from crisol.domain.errors import ProviderUnavailable
from crisol.domain.hardware import GpuInfo, HardwareProfile
from crisol.domain.models import (
    ModelRole,
    ModelSpec,
    Preset,
    ProbeOutcome,
    RunningModel,
    ServedModel,
    SharedSettings,
)
from crisol.entrypoints.cli import doctor as doctor_module
from crisol.entrypoints.cli.main import app
from crisol.infrastructure.fakes import (
    FakeHardware,
    FakeLLMProvider,
    FakeModelConfigSource,
    FakeRuntime,
    InMemoryRegistry,
    RecordingProbe,
    fake_pinned_tags,
)
from crisol.infrastructure.fakes.deep_probes import FakeDeepProbes
from crisol.infrastructure.fakes.served_models import FakeServedModels
from tests.unit.entrypoints.cli.cli_support import plain

RUNNER = CliRunner()
CHECK_NAMES = [
    "Server reachable",
    "Default model configured",
    "Model files present",
    "Models folder matches the .env",
    "TTL policy",
    "Multiple models running",
    "Orphaned GPU process",
    "Open WebUI reachable",
    "Image pinned",
    "No # in cmd blocks",
    "No unlisted models",
    "Editor endpoint answers",
    "Editor key consistent",
    "Editor models listed",
    "Editor tool calling advertised",
    "Editor context length",
    "Editor agent context",
]
JSON_KEYS = {"group", "name", "status", "message", "fix_hint"}
NOT_CHECKED_FAKE = "not checked: fake runtime"
CONFIG_UNREADABLE = (
    "deploy/runtime/llama-swap.yaml: cannot read: [Errno 2] No such file "
    "or directory: 'deploy/runtime/llama-swap.yaml'"
)
FAKE_DEFAULT_REPORT = [
    ("Server reachable", "pass", "the server answers"),
    ("Default model configured", "pass", "'fake-model' is served"),
    ("Model files present", "warn", "skipped: fake runtime"),
    ("Models folder matches the .env", "warn", NOT_CHECKED_FAKE),
    ("TTL policy", "pass", "every model has a ttl"),
    ("Multiple models running", "pass", "at most one model is running"),
    ("Orphaned GPU process", "warn", "skipped: no GPU detected"),
    ("Open WebUI reachable", "warn", "skipped: fake runtime"),
    ("Image pinned", "warn", "skipped: fake runtime"),
    ("No # in cmd blocks", "warn", CONFIG_UNREADABLE),
    ("No unlisted models", "warn", CONFIG_UNREADABLE),
    ("Editor endpoint answers", "warn", "skipped: fake runtime"),
    ("Editor key consistent", "warn", "skipped: fake runtime"),
    ("Editor models listed", "warn", "skipped: fake runtime"),
    ("Editor tool calling advertised", "warn", "skipped: fake runtime"),
    ("Editor context length", "warn", "skipped: fake runtime"),
    ("Editor agent context", "warn", "skipped: fake runtime"),
]
LONG_ALIAS = "x" * 120


class ListFailsRuntime(FakeRuntime):
    """
    A runtime that answers the ping but fails when it lists its models.
    """

    def available(self) -> list[str]:
        """
        Fail like an engine that went down after the ping.

        :returns: Never.
        :rtype: list[str]
        :raises ProviderUnavailable: Always.
        """
        raise ProviderUnavailable("went down")


def make_container(
    runtime: FakeRuntime,
    alias: str = "qwen3-1.7b-q8_0",
    ui_probe: RecordingProbe | None = None,
    image_tags: TagSource = fake_pinned_tags,
) -> Container:
    """
    Build a container whose registry holds one model, `alias`.

    :param FakeRuntime runtime: The runtime to wire in.
    :param str alias: The registered alias.
    :param RecordingProbe | None ui_probe: The UI probe; None answers 200.
    :param TagSource image_tags: Where the image tags come from.
    :returns: The container.
    :rtype: Container
    """
    spec = ModelSpec(alias, "id-a", frozenset(ModelRole), None)
    return Container(
        provider=FakeLLMProvider(known_models=["id-a"]),
        registry=InMemoryRegistry([spec]),
        runtime=runtime,
        hardware=FakeHardware(HardwareProfile((), 0)),
        model_config=FakeModelConfigSource(),
        ui_probe=ui_probe or RecordingProbe(),
        image_tags=image_tags,
    )


def install(
    monkeypatch: pytest.MonkeyPatch, container: Container
) -> list[Settings]:
    """
    Make the command use `container`, recording the settings it got.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Container container: The container to hand over.
    :returns: A list that receives each Settings object.
    :rtype: list[Settings]
    """
    seen: list[Settings] = []

    def build(settings: Settings) -> Container:
        seen.append(settings)
        return container

    monkeypatch.setattr(doctor_module, "build_container", build)
    return seen


def failing() -> Container:
    """
    Build a container whose server is down (FAIL), with a WARN as well.

    :returns: The container.
    :rtype: Container
    """
    return make_container(FakeRuntime(available=["id-a"], reachable=False))


def warning_only() -> Container:
    """
    Build a container with a WARN and no FAIL (two models running).

    :returns: The container.
    :rtype: Container
    """
    running = [
        RunningModel("id-a", "ready", None),
        RunningModel("id-b", "ready", None),
    ]
    runtime = FakeRuntime(available=["id-a", "id-b"], running=running)
    return make_container(runtime)


def all_checks(container: Container, settings: Settings) -> list[Check]:
    """
    Flatten the checks of every group, in the order they are shown.

    :param Container container: The wired ports.
    :param Settings settings: The settings.
    :returns: The checks.
    :rtype: list[Check]
    """
    groups = doctor_module.build_groups(container, settings)
    return [check for _, members in groups for check in members]


def hint_of(container: Container, settings: Settings, name: str) -> str:
    """
    Run the checks and give the fix hint of one.

    :param Container container: The wired ports.
    :param Settings settings: The settings.
    :param str name: The check name.
    :returns: Its fix hint.
    :rtype: str
    """
    results = {c.name: c.run() for c in all_checks(container, settings)}
    hint = results[name].fix_hint
    assert hint is not None
    return hint


def _boom() -> list[RunningModel]:
    """
    Raise an unexpected error.

    :returns: Nothing.
    :rtype: list[RunningModel]
    :raises RuntimeError: Always.
    """
    raise RuntimeError("boom")


@pytest.fixture(autouse=True)
def clean_settings(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """
    Keep the user's own config and CRISOL_* variables out of the tests, and
    run in an empty folder so no real llama-swap config is read.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: An empty directory used as the config home.
    :returns: Nothing.
    :rtype: None
    """
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    for name in (
        "CRISOL_CONFIG",
        "CRISOL_PROVIDER",
        "CRISOL_RUNTIME",
        "CRISOL_BASE_URL",
        "CRISOL_DEFAULT_MODEL",
        "CRISOL_HARDWARE",
        "CRISOL_LLAMA_SWAP_CONFIG",
    ):
        monkeypatch.delenv(name, raising=False)


def test_fake_defaults_run_without_a_server() -> None:
    """
    The all-fake setup gives a clean report and exit 0.

    :returns: Nothing. Passes when exit is 0 and no check is a FAIL.
    :rtype: None
    """
    result = RUNNER.invoke(app, ["doctor"])
    assert result.exit_code == 0
    assert "FAIL" not in result.stdout


def test_human_output_lists_checks_in_order() -> None:
    """
    Each check has one line, in the order the doctor runs them.

    :returns: Nothing. Passes when the names appear in order.
    :rtype: None
    """
    result = RUNNER.invoke(app, ["doctor"])
    positions = [result.stdout.index(name) for name in CHECK_NAMES]
    assert positions == sorted(positions)


def test_human_output_has_no_colour_when_not_a_terminal() -> None:
    """
    Piped output carries no escape codes.

    :returns: Nothing. Passes when stdout has no escape character.
    :rtype: None
    """
    result = RUNNER.invoke(app, ["doctor"])
    assert "\x1b" not in result.stdout


def test_fail_exits_1_and_shows_marker_and_hint(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    A FAIL exits 1 and prints its marker and its fix hint.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. Passes when exit is 1 and FAIL and the hint show.
    :rtype: None
    """
    install(monkeypatch, failing())
    result = RUNNER.invoke(app, ["doctor"])
    assert result.exit_code == 1
    assert "FAIL" in result.stdout
    assert "Fix: docker compose" in result.stdout


def test_warn_only_exits_0(monkeypatch: pytest.MonkeyPatch) -> None:
    """
    A WARN without a FAIL still exits 0 and prints the marker.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. Passes when exit is 0, WARN shows and FAIL does not.
    :rtype: None
    """
    install(monkeypatch, warning_only())
    result = RUNNER.invoke(app, ["doctor"])
    assert result.exit_code == 0
    assert "WARN" in result.stdout
    assert "FAIL" not in result.stdout


def test_hint_only_for_results_that_have_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    Fix lines appear once per result with a hint and never for a PASS.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. Passes when the fix lines equal the hinted results.
    :rtype: None
    """
    install(monkeypatch, warning_only())
    result = RUNNER.invoke(app, ["doctor", "--json"])
    hinted = [c for c in json.loads(result.stdout)["checks"] if c["fix_hint"]]
    human = RUNNER.invoke(app, ["doctor"])
    assert human.stdout.count("Fix: ") == len(hinted) == 1


def test_summary_counts(monkeypatch: pytest.MonkeyPatch) -> None:
    """
    The last line counts passes, warnings and failures.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. Passes when the counts match the checks.
    :rtype: None
    """
    install(monkeypatch, failing())
    result = RUNNER.invoke(app, ["doctor"])
    last = plain(result.stdout).strip().splitlines()[-1]
    checks = json.loads(RUNNER.invoke(app, ["doctor", "--json"]).stdout)
    counts = {"pass": 0, "warn": 0, "fail": 0}
    for check in checks["checks"]:
        counts[check["status"]] += 1
    expected = f"{counts['pass']} pass, {counts['warn']} warn, "
    assert last == expected + f"{counts['fail']} fail"


def test_json_is_pure_and_has_the_fields(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    --json prints one JSON document with the documented fields.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. Passes when stdout parses and has the keys, names
        in order, lowercase statuses and a null hint for a PASS.
    :rtype: None
    """
    install(monkeypatch, failing())
    result = RUNNER.invoke(app, ["doctor", "--json"])
    document = json.loads(result.stdout)
    checks = document["checks"]
    assert set(document) == {"ok", "checks"}
    assert [c["name"] for c in checks] == CHECK_NAMES
    assert all(set(c) == JSON_KEYS for c in checks)
    assert checks[0]["status"] == "fail"
    assert checks[0]["fix_hint"] is not None
    assert checks[4]["status"] == "pass"
    assert checks[4]["fix_hint"] is None


def test_json_ok_and_exit_follow_the_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    `ok` is false with exit 1 on a FAIL, and true with exit 0 on a WARN.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. Passes when both cases match.
    :rtype: None
    """
    install(monkeypatch, failing())
    bad = RUNNER.invoke(app, ["doctor", "--json"])
    install(monkeypatch, warning_only())
    warn = RUNNER.invoke(app, ["doctor", "--json"])
    assert (json.loads(bad.stdout)["ok"], bad.exit_code) == (False, 1)
    assert (json.loads(warn.stdout)["ok"], warn.exit_code) == (True, 0)
    statuses = [c["status"] for c in json.loads(warn.stdout)["checks"]]
    assert "warn" in statuses


def test_provider_option_reaches_the_container(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    --provider overrides the setting handed to the container builder.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. Passes when the builder saw the override, for the
        long and the short flag.
    :rtype: None
    """
    seen = install(monkeypatch, make_container(FakeRuntime(["id-a"])))
    RUNNER.invoke(app, ["doctor", "--provider", "openai_compat"])
    RUNNER.invoke(app, ["doctor", "-p", "fake"])
    assert [s.provider for s in seen] == ["openai_compat", "fake"]


def test_crashing_check_is_a_fail_without_traceback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    A check that raises becomes a FAIL line, not a traceback.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. Passes when exit is 1 and the output names the crash.
    :rtype: None
    """
    runtime = FakeRuntime(available=["id-a"])
    monkeypatch.setattr(runtime, "running", _boom)
    install(monkeypatch, make_container(runtime))
    result = RUNNER.invoke(app, ["doctor"])
    assert result.exit_code == 1
    assert "crashed" in result.stdout
    assert "Traceback" not in result.output


@pytest.mark.parametrize("flags", [[], ["--json"]])
def test_config_error_goes_to_stderr(
    monkeypatch: pytest.MonkeyPatch, flags: list[str]
) -> None:
    """
    A broken setting prints a short message on stderr and exits 1.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param list[str] flags: Extra arguments.
    :returns: Nothing. Passes when stderr names the field, stdout is empty
        and there is no traceback.
    :rtype: None
    """
    monkeypatch.setenv("CRISOL_PROVIDER", "magic")
    result = RUNNER.invoke(app, ["doctor", *flags])
    assert result.exit_code == 1
    assert "provider" in result.stderr
    assert result.stdout == ""
    assert "Traceback" not in result.output


def test_help_lists_the_options() -> None:
    """
    `doctor --help` documents --json and --provider.

    :returns: Nothing. Passes when both options show.
    :rtype: None
    """
    text = plain(RUNNER.invoke(app, ["doctor", "--help"]).stdout)
    assert "--json" in text
    assert "--provider" in text


def test_json_has_the_exact_message_of_each_check() -> None:
    """
    On the all-fake defaults each check reports a known name, status, text.

    :returns: Nothing. Passes when name, status and message of every check
        equal the expected table and no check has a hint.
    :rtype: None
    """
    result = RUNNER.invoke(app, ["doctor", "--json"])
    checks = json.loads(result.stdout)["checks"]
    got = [(c["name"], c["status"], c["message"]) for c in checks]
    assert got == FAKE_DEFAULT_REPORT
    assert [c["fix_hint"] for c in checks] == [None] * len(checks)


def test_json_is_indented() -> None:
    """
    The JSON document spans several lines, indented by two spaces.

    :returns: Nothing. Passes when the output has many lines and the second
        one starts with two spaces.
    :rtype: None
    """
    lines = RUNNER.invoke(app, ["doctor", "--json"]).stdout.splitlines()
    assert len(lines) > 5
    assert lines[1].startswith('  "')


def test_default_model_check_uses_the_configured_alias(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    The default-model check verifies `default_model` from the settings.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. Passes when the alias "other" from the environment is
        the one found in the registry, so the check passes.
    :rtype: None
    """
    monkeypatch.setenv("CRISOL_DEFAULT_MODEL", "other")
    runtime = FakeRuntime(available=["id-a"])
    install(monkeypatch, make_container(runtime, alias="other"))
    result = RUNNER.invoke(app, ["doctor", "--json"])
    check = json.loads(result.stdout)["checks"][1]
    assert (check["status"], check["message"]) == ("pass", "'id-a' is served")


def test_a_long_message_is_not_wrapped_in_text_mode(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    A message wider than the terminal stays on one line.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. Passes when the check's line is longer than 80
        columns and holds the whole alias.
    :rtype: None
    """
    monkeypatch.setenv("CRISOL_DEFAULT_MODEL", LONG_ALIAS)
    install(monkeypatch, make_container(FakeRuntime(available=["id-a"])))
    result = RUNNER.invoke(app, ["doctor"])
    lines = [line for line in result.stdout.splitlines() if LONG_ALIAS in line]
    assert len(lines) == 1
    assert len(lines[0]) > 80


def test_ui_warns_do_not_change_the_exit_code(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    An unreachable UI and a floating tag are WARNs with hints, exit 0.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. Passes when exit is 0, both checks are warn with a
        hint, and `ok` is true in the JSON.
    :rtype: None
    """
    container = make_container(
        FakeRuntime(available=["id-a"]),
        ui_probe=RecordingProbe(None),
        image_tags=lambda: {"LLAMA_SWAP_TAG": "latest"},
    )
    install(monkeypatch, container)
    result = RUNNER.invoke(app, ["doctor", "--json"])
    document = json.loads(result.stdout)
    ui_names = ("Open WebUI reachable", "Image pinned")
    last_two = [c for c in document["checks"] if c["name"] in ui_names]
    assert result.exit_code == 0
    assert document["ok"] is True
    assert [c["status"] for c in last_two] == ["warn", "warn"]
    assert all(c["fix_hint"] for c in last_two)


def test_ui_hint_is_printed_in_text_mode(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    The text report shows the UI check's fix line.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. Passes when the `crisol ui start` hint shows.
    :rtype: None
    """
    container = make_container(
        FakeRuntime(available=["id-a"]), ui_probe=RecordingProbe(503)
    )
    install(monkeypatch, container)
    result = RUNNER.invoke(app, ["doctor"])
    assert "Fix: crisol ui start" in result.stdout


def test_build_checks_wires_the_settings_paths(tmp_path: Path) -> None:
    """
    The folder check, the `.env` message and the orphan hint use the
    configured folders, each the right one.

    :param Path tmp_path: A folder used for the configured paths.
    :returns: None; a pass means the folder check compares with
        `models_dir`, the missing-MODELS_DIR message names the `.env` and
        the orphan hint names the compose file, both next to the
        llama-swap config.
    :rtype: None
    """
    config_dir = tmp_path / "config"
    models = tmp_path / "models"
    settings = Settings(
        models_dir=models, llama_swap_config=config_dir / "llama-swap.yaml"
    )
    gpu = GpuInfo(0, "RTX", 8000, 4000, None, ("42:python",))
    base = make_container(FakeRuntime(available=["id-a"]))
    hardware = FakeHardware(HardwareProfile((gpu,), 0))
    container = replace(base, hardware=hardware, compose_env=lambda: {})
    by_name = {
        check.name: check.run() for check in all_checks(container, settings)
    }
    folder = by_name["Models folder matches the .env"]
    assert str(config_dir / ".env") in folder.message
    orphan = by_name["Orphaned GPU process"]
    assert orphan.fix_hint is not None
    assert str(config_dir / "compose.yaml") in orphan.fix_hint
    other = replace(container, compose_env=lambda: {"MODELS_DIR": "/else"})
    checks = all_checks(other, settings)
    message = {c.name: c.run() for c in checks}[
        "Models folder matches the .env"
    ].message
    assert str(models) in message
    assert "/else" in message


def test_image_pinned_names_the_env_next_to_the_config(
    tmp_path: Path,
) -> None:
    """
    An unreadable `.env` is reported with the path that was read.

    :param Path tmp_path: A folder used for the configured paths.
    :returns: None; a pass means the message holds the `.env` beside the
        llama-swap config.
    :rtype: None
    """
    config = tmp_path / "config" / "llama-swap.yaml"
    settings = Settings(llama_swap_config=config)
    base = make_container(FakeRuntime(available=["id-a"]))
    container = replace(base, image_tags=lambda: None)
    checks = all_checks(container, settings)
    result = {c.name: c.run() for c in checks}["Image pinned"]
    assert str(config.with_name(".env")) in result.message


def test_editor_group_runs_on_the_served_entries(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    With a reader wired, the editor checks judge the served entries.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None; a pass means the six editor lines are PASS or WARN
        as the entries dictate: ids listed, no capability, no context,
        no window of agent size.
    :rtype: None
    """
    spec = ModelSpec("qwen3-1.7b-q8_0", "id-a", frozenset(ModelRole), 8192)
    base = make_container(FakeRuntime(available=["id-a"]))
    container = replace(
        base,
        registry=InMemoryRegistry([spec]),
        served_models=FakeServedModels(
            [ServedModel("id-a", frozenset(), None)]
        ),
        editor_source=EditorSource(
            InMemoryRegistry([spec]),
            SharedSettings(base="llama-server --jinja"),
        ),
    )
    install(monkeypatch, container)
    result = RUNNER.invoke(app, ["doctor", "--json"])
    report = {
        c["name"]: c["status"] for c in json.loads(result.stdout)["checks"]
    }
    assert result.exit_code == 0
    assert report["Editor endpoint answers"] == "pass"
    assert report["Editor key consistent"] == "pass"
    assert report["Editor models listed"] == "pass"
    assert report["Editor tool calling advertised"] == "warn"
    assert report["Editor context length"] == "warn"
    assert report["Editor agent context"] == "warn"


def test_editor_fail_sets_the_exit_code(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    A 401 from the model list is a FAIL and the doctor exits 1.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None; a pass means exit 1 and the key line is printed.
    :rtype: None
    """
    base = make_container(FakeRuntime(available=["id-a"]))
    container = replace(
        base, served_models=FakeServedModels(unauthorized=True)
    )
    install(monkeypatch, container)
    result = RUNNER.invoke(app, ["doctor"])
    assert result.exit_code == 1
    assert "Editor key consistent" in plain(result.stdout)


def deep_container(probes: FakeDeepProbes) -> Container:
    """
    Build a container with a registry that has a preset and `probes`.

    :param FakeDeepProbes probes: The fake probe runner.
    :returns: The container.
    :rtype: Container
    """
    preset = Preset("long", ("--temp 0.1",), 8192)
    spec = ModelSpec(
        "qwen3-1.7b-q8_0",
        "id-a",
        frozenset(ModelRole),
        4096,
        presets=(preset,),
    )
    base = make_container(FakeRuntime(available=["id-a"]))
    return replace(base, registry=InMemoryRegistry([spec]), deep_probes=probes)


def test_json_groups_the_checks() -> None:
    """
    Every check names its group; the six editor checks are "editor".

    :returns: None; a pass means 11 "server" then 6 "editor" groups.
    :rtype: None
    """
    result = RUNNER.invoke(app, ["doctor", "--json"])
    groups = [c["group"] for c in json.loads(result.stdout)["checks"]]
    assert groups == ["server"] * 11 + ["editor"] * 6


def test_human_output_has_an_editor_heading() -> None:
    """
    The editor checks are introduced by a heading.

    :returns: None; a pass means "Editor" on its own line before them.
    :rtype: None
    """
    lines = plain(RUNNER.invoke(app, ["doctor"]).stdout).splitlines()
    heading = lines.index("Editor")
    assert lines[heading + 1].endswith(
        "Editor endpoint answers: skipped: fake runtime"
    )


def test_the_editor_heading_is_printed_once() -> None:
    """
    Several editor checks follow one heading.

    :returns: None; a pass means "Editor" is on its own line exactly once
        and every editor check comes after it.
    :rtype: None
    """
    lines = plain(RUNNER.invoke(app, ["doctor"]).stdout).splitlines()
    assert lines.count("Editor") == 1
    heading = lines.index("Editor")
    after = lines[heading + 1 :]
    assert sum("Editor " in line for line in after) == 6


def test_without_deep_nothing_is_sent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    No --deep: the probes are not called and no deep line is shown.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None; a pass means no call and every check.
    :rtype: None
    """
    probes = FakeDeepProbes()
    install(monkeypatch, deep_container(probes))
    result = RUNNER.invoke(app, ["doctor", "--json"])
    assert probes.calls == []
    assert len(json.loads(result.stdout)["checks"]) == len(CHECK_NAMES)


def test_deep_adds_the_probe_checks_to_the_editor_group(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    --deep runs the probes once and lists five more editor checks.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None; a pass means one call with the picked ids and five
        extra "editor" checks, the infill one a WARN.
    :rtype: None
    """
    probes = FakeDeepProbes({"infill": ProbeOutcome.UNSUPPORTED})
    install(monkeypatch, deep_container(probes))
    result = RUNNER.invoke(app, ["doctor", "--deep", "--json"])
    checks = json.loads(result.stdout)["checks"]
    deep = checks[len(CHECK_NAMES) :]
    assert probes.calls == [("id-a", "id-a:long")]
    assert [c["group"] for c in deep] == ["editor"] * 5
    assert [c["status"] for c in deep] == [
        "pass",
        "pass",
        "pass",
        "warn",
        "pass",
    ]
    assert result.exit_code == 0


def test_deep_fail_sets_the_exit_code(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    A failing probe is a FAIL and the doctor exits 1.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None; a pass means exit 1 and the tool-call check is the
        only one that failed.
    :rtype: None
    """
    probes = FakeDeepProbes({"tool-call": ProbeOutcome.FAIL})
    install(monkeypatch, deep_container(probes))
    result = RUNNER.invoke(app, ["doctor", "--deep", "--json"])
    checks = json.loads(result.stdout)["checks"]
    failed = [c["name"] for c in checks if c["status"] == "fail"]
    assert failed == ["Editor deep: tool call"]
    assert result.exit_code == 1


def test_deep_on_the_fake_runtime_is_a_skipped_warn() -> None:
    """
    With nothing wired --deep adds one skipped WARN and exits 0.

    :returns: None; a pass means one extra WARN.
    :rtype: None
    """
    result = RUNNER.invoke(app, ["doctor", "--deep", "--json"])
    checks = json.loads(result.stdout)["checks"]
    assert len(checks) == len(CHECK_NAMES) + 1
    assert checks[-1]["status"] == "warn"
    assert result.exit_code == 0


def test_help_lists_deep() -> None:
    """
    `doctor --help` documents --deep.

    :returns: None; a pass means the option shows.
    :rtype: None
    """
    text = " ".join(
        plain(RUNNER.invoke(app, ["doctor", "--help"]).stdout).split()
    )
    assert "--deep" in text
    assert "swap" in text


def test_the_cpu_backend_adds_the_image_check_and_the_cpu_hint(
    tmp_path: Path,
) -> None:
    """
    On `backend: cpu` the doctor checks the CPU image, starts with the CPU
    compose file and skips the GPU check; on CUDA none of that happens.

    :param Path tmp_path: A folder used for the configured paths.
    :returns: None; a pass means the CPU settings list the image check,
        the down-server hint names `compose.cpu.yaml` and the GPU check is
        skipped, while the default settings have no image check.
    :rtype: None
    """
    config = tmp_path / "llama-swap.yaml"
    base = make_container(FakeRuntime(reachable=False))
    container = replace(base, image_tags=lambda: {})
    cpu = Settings(llama_swap_config=config, backend="cpu")
    by_name = {c.name: c.run() for c in all_checks(container, cpu)}
    assert by_name["CPU image pinned"].status is Status.WARN
    reach = by_name["Server reachable"]
    assert reach.fix_hint is not None
    assert "compose.cpu.yaml" in reach.fix_hint
    assert "skipped" in by_name["Orphaned GPU process"].message
    cuda = Settings(llama_swap_config=config)
    names = [c.name for c in all_checks(container, cuda)]
    assert "CPU image pinned" not in names


def test_the_cpu_backend_points_the_editor_hint_at_the_cpu_compose(
    tmp_path: Path,
) -> None:
    """
    When the editor endpoint is down, its hint starts the stack the
    backend runs: the CPU compose file on `backend: cpu`, else the CUDA one.

    :param Path tmp_path: A folder used for the configured paths.
    :returns: None; a pass means the hint names `compose.cpu.yaml` on the
        CPU backend and `compose.yaml` only on CUDA.
    :rtype: None
    """
    config = tmp_path / "llama-swap.yaml"
    base = make_container(FakeRuntime(reachable=False))
    container = replace(base, served_models=FakeServedModels(reachable=False))
    name = "Editor endpoint answers"
    cpu = Settings(llama_swap_config=config, backend="cpu")
    cuda = Settings(llama_swap_config=config)
    cpu_hint = hint_of(container, cpu, name)
    cuda_hint = hint_of(container, cuda, name)
    assert "compose.cpu.yaml" in cpu_hint
    assert "compose.cpu.yaml" not in cuda_hint
    assert "compose.yaml" in cuda_hint


def test_the_cuda_backend_default_model_hint_names_the_cuda_compose(
    tmp_path: Path,
) -> None:
    """
    On the CUDA backend a failed model listing says to start the CUDA stack.

    :param Path tmp_path: A folder used for the configured paths.
    :returns: None; a pass means the hint names `compose.yaml` and not
        `compose.cpu.yaml`.
    :rtype: None
    """
    config = tmp_path / "llama-swap.yaml"
    container = make_container(ListFailsRuntime())
    cuda = Settings(llama_swap_config=config)
    hint = hint_of(container, cuda, "Default model configured")
    assert hint == "docker compose -f deploy/runtime/compose.yaml up -d"


def test_the_cpu_backend_default_model_hint_names_the_cpu_compose(
    tmp_path: Path,
) -> None:
    """
    On the CPU backend a failed model listing says to start the CPU stack.

    :param Path tmp_path: A folder used for the configured paths.
    :returns: None; a pass means the hint is the CPU start command.
    :rtype: None
    """
    config = tmp_path / "llama-swap.yaml"
    container = make_container(ListFailsRuntime())
    cpu = Settings(llama_swap_config=config, backend="cpu")
    hint = hint_of(container, cpu, "Default model configured")
    assert hint == "docker compose -f deploy/runtime/compose.cpu.yaml up -d"
