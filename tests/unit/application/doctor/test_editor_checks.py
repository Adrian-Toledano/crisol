"""Tests for the editor doctor checks over `/v1/models` entries.

They run on `FakeServedModels` and an in-memory registry, so no server is
touched and no model is loaded.

The file is ordered constants, functions, then tests.
"""

import pytest

from crisol.application.agent_context import AGENT_HINT
from crisol.application.doctor.check import Check, Status
from crisol.application.doctor.editor_checks import (
    CONTEXT_HINT,
    EditorAgentContextCheck,
    EditorContextCheck,
    EditorEndpointCheck,
    EditorKeyCheck,
    EditorModelsListedCheck,
    EditorToolCallingCheck,
)
from crisol.application.editor_entries import EditorSource
from crisol.domain.models import (
    ModelRole,
    ModelSpec,
    Preset,
    ServedModel,
    SharedSettings,
)
from crisol.infrastructure.fakes.registry import InMemoryRegistry
from crisol.infrastructure.fakes.served_models import FakeServedModels

CHAT = frozenset({ModelRole.CHAT})
TOOLS = frozenset({"function_calling"})
SHARED = SharedSettings(base="/app/llama-server --jinja")
BASE_ID = "qwen3-8b-q4_k_m"
PRESET_ID = f"{BASE_ID}:long"
SPEC = ModelSpec(
    BASE_ID,
    BASE_ID,
    CHAT,
    context_length=8192,
    presets=(Preset("long", ("--temp 0.1",), 32768),),
)
CHECK_TYPES = (
    EditorEndpointCheck,
    EditorModelsListedCheck,
    EditorToolCallingCheck,
    EditorContextCheck,
    EditorAgentContextCheck,
    EditorKeyCheck,
)
AGENT_SPEC = ModelSpec(
    BASE_ID,
    BASE_ID,
    CHAT,
    context_length=16384,
    presets=(Preset("agent", (), 40960),),
)


def source(*specs: ModelSpec, shared: SharedSettings = SHARED) -> EditorSource:
    """
    Build the editor source of some specs.

    :param ModelSpec specs: The registry specs.
    :param SharedSettings shared: The shared settings.
    :returns: The source.
    :rtype: EditorSource
    """
    return EditorSource(InMemoryRegistry(list(specs)), shared)


def served(
    model_id: str,
    capabilities: frozenset[str] = TOOLS,
    context_length: int | None = 8192,
) -> ServedModel:
    """
    Build one served entry.

    :param str model_id: The id.
    :param frozenset[str] capabilities: The advertised capabilities.
    :param int | None context_length: The advertised window.
    :returns: The entry.
    :rtype: ServedModel
    """
    return ServedModel(model_id, capabilities, context_length)


def healthy() -> list[ServedModel]:
    """
    Entries that satisfy every check for `SPEC`.

    :returns: The base and its preset, with tools and enough context.
    :rtype: list[ServedModel]
    """
    return [served(BASE_ID), served(PRESET_ID, context_length=32768)]


def checks_over(fake: FakeServedModels) -> list[Check]:
    """
    Build every check over one fake and `SPEC`.

    :param FakeServedModels fake: The fake reader.
    :returns: The checks except the endpoint and key ones, which take no
        registry.
    :rtype: list[Check]
    """
    registry = source(SPEC)
    return [
        EditorModelsListedCheck(fake, registry),
        EditorToolCallingCheck(fake, registry),
        EditorContextCheck(fake, registry),
    ]


def test_endpoint_passes_when_entries_are_read() -> None:
    """
    A readable list is a PASS.

    :returns: Nothing. Passes when PASS with no hint.
    :rtype: None
    """
    result = EditorEndpointCheck(FakeServedModels(healthy())).run()
    assert result.status is Status.PASS
    assert result.fix_hint is None


def test_endpoint_fails_when_the_server_is_down() -> None:
    """
    No answer is a FAIL with a hint.

    :returns: Nothing. Passes when FAIL and a hint exists.
    :rtype: None
    """
    fake = FakeServedModels(reachable=False)
    result = EditorEndpointCheck(fake).run()
    assert result.status is Status.FAIL
    assert result.fix_hint is not None


def test_endpoint_with_a_401_still_answers() -> None:
    """
    A 401 means the endpoint answers; the key check owns the problem.

    :returns: Nothing. Passes when PASS.
    :rtype: None
    """
    fake = FakeServedModels(unauthorized=True)
    assert EditorEndpointCheck(fake).run().status is Status.PASS


def test_endpoint_is_skipped_without_a_reader() -> None:
    """
    No reader wired (fake runtime) is a skipped WARN, never a PASS.

    :returns: Nothing. Passes when WARN says skipped.
    :rtype: None
    """
    result = EditorEndpointCheck(None).run()
    assert result.status is Status.WARN
    assert "skipped" in result.message


def test_listed_passes_when_every_generated_id_is_served() -> None:
    """
    The base and its preset are both listed.

    :returns: Nothing. Passes when PASS.
    :rtype: None
    """
    fake = FakeServedModels(healthy())
    result = EditorModelsListedCheck(fake, source(SPEC)).run()
    assert result.status is Status.PASS


def test_listed_fails_naming_the_missing_preset() -> None:
    """
    A generated preset id that the server does not list is a FAIL.

    :returns: Nothing. Passes when FAIL names the id and has a hint.
    :rtype: None
    """
    fake = FakeServedModels([served(BASE_ID)])
    result = EditorModelsListedCheck(fake, source(SPEC)).run()
    assert result.status is Status.FAIL
    assert PRESET_ID in result.message
    assert result.fix_hint is not None


def test_listed_warns_when_the_config_cannot_be_read() -> None:
    """
    A registry that cannot make entries is a WARN, not a crash.

    :returns: Nothing. Passes when WARN.
    :rtype: None
    """
    no_context = ModelSpec("a", "a", CHAT, context_length=None)
    fake = FakeServedModels(healthy())
    result = EditorModelsListedCheck(fake, source(no_context)).run()
    assert result.status is Status.WARN


@pytest.mark.parametrize("index", range(3))
def test_dependent_checks_warn_when_the_endpoint_is_down(index: int) -> None:
    """
    Checks that need the list say so instead of guessing.

    :param int index: Which of the three dependent checks.
    :returns: Nothing. Passes when WARN says the list was not read.
    :rtype: None
    """
    check = checks_over(FakeServedModels(reachable=False))[index]
    result = check.run()
    assert result.status is Status.WARN
    assert "not read" in result.message


def test_dependent_checks_are_skipped_without_a_reader() -> None:
    """
    No reader wired is a skipped WARN for every dependent check.

    :returns: Nothing. Passes when each says skipped.
    :rtype: None
    """
    registry = source(SPEC)
    dependents = (
        EditorModelsListedCheck(None, registry),
        EditorToolCallingCheck(None, registry),
        EditorContextCheck(None, registry),
        EditorAgentContextCheck(None, registry),
        EditorKeyCheck(None),
    )
    for check in dependents:
        result = check.run()
        assert result.status is Status.WARN
        assert "skipped" in result.message


def test_tool_calling_passes_when_advertised() -> None:
    """
    Tool-use models advertise function_calling.

    :returns: Nothing. Passes when PASS.
    :rtype: None
    """
    fake = FakeServedModels(healthy())
    result = EditorToolCallingCheck(fake, source(SPEC)).run()
    assert result.status is Status.PASS


def test_tool_calling_warns_naming_the_model_and_the_key() -> None:
    """
    A missing capability is a WARN, since the key name is unverified.

    :returns: Nothing. Passes when WARN names the model and a hint exists.
    :rtype: None
    """
    bare = [served(BASE_ID, frozenset()), served(PRESET_ID, TOOLS)]
    result = EditorToolCallingCheck(FakeServedModels(bare), source(SPEC)).run()
    assert result.status is Status.WARN
    assert BASE_ID in result.message
    assert PRESET_ID not in result.message
    assert result.fix_hint is not None


def test_tool_calling_ignores_models_without_tool_use() -> None:
    """
    A model not generated with tool_use is not asked for the capability.

    :returns: Nothing. Passes when PASS.
    :rtype: None
    """
    plain = source(SPEC, shared=SharedSettings(base="/app/llama-server"))
    fake = FakeServedModels([served(BASE_ID, frozenset()), served(PRESET_ID)])
    assert EditorToolCallingCheck(fake, plain).run().status is Status.PASS


def test_context_passes_at_or_above_the_window() -> None:
    """
    An advertised window equal to or above the configured one is a PASS.

    :returns: Nothing. Passes when PASS.
    :rtype: None
    """
    entries = [
        served(BASE_ID, context_length=9000),
        served(PRESET_ID, context_length=32768),
    ]
    result = EditorContextCheck(FakeServedModels(entries), source(SPEC)).run()
    assert result.status is Status.PASS


def test_context_warns_when_not_advertised() -> None:
    """
    A missing context_length is a WARN.

    :returns: Nothing. Passes when WARN names the model.
    :rtype: None
    """
    entries = [served(BASE_ID, context_length=None), *healthy()[1:]]
    result = EditorContextCheck(FakeServedModels(entries), source(SPEC)).run()
    assert result.status is Status.WARN
    assert BASE_ID in result.message


def test_context_fails_below_the_window() -> None:
    """
    An advertised window below the configured one is a FAIL.

    :returns: Nothing. Passes when FAIL names the model with a hint.
    :rtype: None
    """
    entries = [served(BASE_ID, context_length=4096), *healthy()[1:]]
    result = EditorContextCheck(FakeServedModels(entries), source(SPEC)).run()
    assert result.status is Status.FAIL
    assert BASE_ID in result.message
    assert result.fix_hint is not None


def test_context_fail_wins_over_a_missing_value() -> None:
    """
    When one model is below and another has none, the worse one is shown.

    :returns: Nothing. Passes when FAIL.
    :rtype: None
    """
    entries = [
        served(BASE_ID, context_length=4096),
        served(PRESET_ID, context_length=None),
    ]
    result = EditorContextCheck(FakeServedModels(entries), source(SPEC)).run()
    assert result.status is Status.FAIL


def test_key_passes_when_the_server_needs_none() -> None:
    """
    No key configured and a 200 reply is consistent.

    :returns: Nothing. Passes when PASS.
    :rtype: None
    """
    assert EditorKeyCheck(FakeServedModels(healthy())).run().status is (
        Status.PASS
    )


def test_key_fails_on_a_401() -> None:
    """
    A 401 is reported as a key problem.

    :returns: Nothing. Passes when FAIL mentions the key and has a hint.
    :rtype: None
    """
    result = EditorKeyCheck(FakeServedModels(unauthorized=True)).run()
    assert result.status is Status.FAIL
    assert "key" in result.message
    assert result.fix_hint is not None


def test_key_warns_when_the_server_is_down() -> None:
    """
    With no answer the key cannot be judged: a WARN, not a FAIL.

    :returns: Nothing. Passes when WARN.
    :rtype: None
    """
    result = EditorKeyCheck(FakeServedModels(reachable=False)).run()
    assert result.status is Status.WARN


def test_every_check_has_a_distinct_editor_name() -> None:
    """
    The names are stable labels that start with "Editor".

    :returns: Nothing. Passes when six distinct names start with Editor.
    :rtype: None
    """
    names = {check.name for check in CHECK_TYPES}
    assert len(names) == len(CHECK_TYPES)
    assert all(name.startswith("Editor") for name in names)


def test_context_and_tools_skip_an_id_the_server_does_not_list() -> None:
    """
    The config expects ids the server lacks: the listed check owns that.

    :returns: None. A pass means the context and tool checks are PASS,
        neither a WARN nor a raise, while the listed check is a FAIL.
    :rtype: None
    """
    fake = FakeServedModels([served("something-else", frozenset(), None)])
    listed, tools, context = checks_over(fake)
    assert listed.run().status is Status.FAIL
    assert tools.run().status is Status.PASS
    assert context.run().status is Status.PASS


def test_agent_context_warns_when_no_entry_reaches_the_window() -> None:
    """
    A tool-capable model with no large window is a WARN that names it.

    :returns: Nothing. Passes when WARN names the model and the largest
        window, and the hint is the agent-context hint.
    :rtype: None
    """
    fake = FakeServedModels(healthy())
    result = EditorAgentContextCheck(fake, source(SPEC)).run()
    assert result.status is Status.WARN
    assert BASE_ID in result.message
    assert "32768" in result.message
    assert result.fix_hint == AGENT_HINT


def test_agent_context_passes_when_a_preset_reaches_the_window() -> None:
    """
    A base below the window is fine when its preset reaches it.

    :returns: Nothing. Passes when PASS with no hint.
    :rtype: None
    """
    fake = FakeServedModels(healthy())
    result = EditorAgentContextCheck(fake, source(AGENT_SPEC)).run()
    assert result.status is Status.PASS
    assert result.fix_hint is None


def test_agent_context_passes_when_no_model_has_tool_use() -> None:
    """
    Without tool use there is no agent to size for.

    :returns: Nothing. Passes when PASS.
    :rtype: None
    """
    plain_shared = SharedSettings(base="/app/llama-server")
    fake = FakeServedModels(healthy())
    registry = source(SPEC, shared=plain_shared)
    result = EditorAgentContextCheck(fake, registry).run()
    assert result.status is Status.PASS


def test_agent_context_never_fails() -> None:
    """
    The check is advice: even with the server down it is not a FAIL.

    :returns: Nothing. Passes when the status is WARN.
    :rtype: None
    """
    fake = FakeServedModels(reachable=False)
    result = EditorAgentContextCheck(fake, source(SPEC)).run()
    assert result.status is Status.WARN


def test_agent_context_survives_a_model_without_a_context_length() -> None:
    """
    A model with no window cannot be listed: the check says so, no raise.

    :returns: None. A pass means a WARN saying the generated models cannot
        be listed, and the message names the model.
    :rtype: None
    """
    spec = ModelSpec(BASE_ID, BASE_ID, CHAT, context_length=None)
    fake = FakeServedModels(healthy())
    result = EditorAgentContextCheck(fake, source(spec)).run()
    assert result.status is Status.WARN
    assert "cannot list the generated models" in result.message
    assert BASE_ID in result.message


def test_endpoint_messages_carry_the_count_and_the_cause() -> None:
    """
    The endpoint check says how many models it read, or why it failed.

    :returns: None; a pass means the exact messages of the three outcomes.
    :rtype: None
    """
    up = EditorEndpointCheck(FakeServedModels(healthy())).run()
    down = EditorEndpointCheck(FakeServedModels(reachable=False)).run()
    key = EditorEndpointCheck(FakeServedModels(unauthorized=True)).run()
    assert up.message == "/v1/models lists 2 models"
    assert down.message == "fake llama-swap is down"
    assert key.message == "answers (HTTP 401)"


def test_key_messages_carry_the_http_status() -> None:
    """
    The key check names the status it saw and the hint on a 401.

    :returns: None; a pass means the exact messages.
    :rtype: None
    """
    ok = EditorKeyCheck(FakeServedModels(healthy())).run()
    refused = EditorKeyCheck(FakeServedModels(unauthorized=True)).run()
    assert ok.message == "no key needed: HTTP 200"
    assert refused.message == "the server answered 401: it requires a key"


def test_an_unlistable_config_warns_with_the_reason() -> None:
    """
    The WARN keeps the reason the entries cannot be generated.

    :returns: None; a pass means the message starts with the fixed text
        and carries a reason, with no hint.
    :rtype: None
    """
    no_context = ModelSpec("a", "a", CHAT, context_length=None)
    fake = FakeServedModels(healthy())
    result = EditorModelsListedCheck(fake, source(no_context)).run()
    prefix = "cannot list the generated models: "
    assert result.message.startswith(prefix)
    assert len(result.message) > len(prefix)
    assert result.fix_hint is None


def test_listed_messages_count_and_name_the_ids() -> None:
    """
    A pass counts the ids; a fail lists every missing id with commas.

    :returns: None; a pass means the exact messages.
    :rtype: None
    """
    ok = EditorModelsListedCheck(
        FakeServedModels(healthy()), source(SPEC)
    ).run()
    none = EditorModelsListedCheck(FakeServedModels(), source(SPEC)).run()
    assert ok.message == "all 2 generated ids are listed"
    assert none.message == (
        f"not listed by /v1/models: {BASE_ID}, {PRESET_ID}"
    )


def test_tool_calling_messages_list_every_model_with_commas() -> None:
    """
    Both models lacking the capability are named, comma separated.

    :returns: None; a pass means the exact warning and a non-empty pass.
    :rtype: None
    """
    bare = [served(BASE_ID, frozenset()), served(PRESET_ID, frozenset())]
    warn = EditorToolCallingCheck(FakeServedModels(bare), source(SPEC)).run()
    ok = EditorToolCallingCheck(FakeServedModels(healthy()), source(SPEC))
    assert warn.message == (
        f"function_calling not advertised: {BASE_ID}, {PRESET_ID}"
    )
    assert ok.run().message


def test_context_messages_list_models_and_keep_the_hint() -> None:
    """
    Below and unknown windows list every model; both carry the hint.

    :returns: None; a pass means the exact messages and the shared hint.
    :rtype: None
    """
    low = [
        served(BASE_ID, context_length=1),
        served(PRESET_ID, context_length=1),
    ]
    none = [
        served(BASE_ID, context_length=None),
        served(PRESET_ID, context_length=None),
    ]
    below = EditorContextCheck(FakeServedModels(low), source(SPEC)).run()
    unknown = EditorContextCheck(FakeServedModels(none), source(SPEC)).run()
    ok = EditorContextCheck(FakeServedModels(healthy()), source(SPEC)).run()
    assert below.message == (
        f"context_length below the window: {BASE_ID}, {PRESET_ID}"
    )
    assert unknown.message == (
        f"context_length not advertised: {BASE_ID}, {PRESET_ID}"
    )
    assert unknown.fix_hint == below.fix_hint == CONTEXT_HINT
    assert ok.message
