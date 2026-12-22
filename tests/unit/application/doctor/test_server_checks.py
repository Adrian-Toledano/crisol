"""Tests for the doctor server checks (plan section 7).

They run on `FakeRuntime` and `InMemoryRegistry`, so no server is needed.

The file is ordered constants, classes, functions, then tests.
"""

import pytest

from crisol.application.doctor.check import Status
from crisol.application.doctor.server_checks import (
    CpuImageCheck,
    DefaultModelCheck,
    ServerReachableCheck,
)
from crisol.domain.errors import ProviderUnavailable
from crisol.domain.models import ModelRole, ModelSpec
from crisol.infrastructure.fakes.registry import InMemoryRegistry
from crisol.infrastructure.fakes.runtime import FakeRuntime

START_HINT = "docker compose -f deploy/runtime/compose.yaml up -d"
ALIAS = "qwen3-8b-q4_k_m"
RUNTIME_ID = "qwen-dense"
SPEC = ModelSpec(ALIAS, RUNTIME_ID, frozenset({ModelRole.CHAT}), None)


class FlakyRuntime(FakeRuntime):
    """
    A runtime that answers `is_reachable()` True but fails on listing.
    """

    def available(self) -> list[str]:
        """
        Fail like an engine that went down between the two calls.

        :returns: Never.
        :rtype: list[str]
        :raises ProviderUnavailable: Always.
        """
        raise ProviderUnavailable("went down")


def make_check(runtime: FakeRuntime, alias: str = ALIAS) -> DefaultModelCheck:
    """
    Build the default-model check over a registry holding `SPEC`.

    :param FakeRuntime runtime: The runtime to ask.
    :param str alias: The default alias to verify.
    :returns: The check.
    :rtype: DefaultModelCheck
    """
    return DefaultModelCheck(runtime, InMemoryRegistry([SPEC]), alias)


def test_server_reachable_passes_when_runtime_answers() -> None:
    """
    A reachable runtime is a PASS.

    :returns: None. A pass means the status is PASS.
    :rtype: None
    """
    result = ServerReachableCheck(FakeRuntime()).run()

    assert result.status is Status.PASS


def test_server_unreachable_fails_with_start_hint() -> None:
    """
    An unreachable runtime is a FAIL that says how to start it.

    :returns: None. A pass means FAIL with the compose command as hint.
    :rtype: None
    """
    result = ServerReachableCheck(FakeRuntime(reachable=False)).run()

    assert result.status is Status.FAIL
    assert result.fix_hint == START_HINT


def test_check_names_match_the_plan() -> None:
    """
    The checks carry the names of the plan's decision table.

    :returns: None. A pass means both names match.
    :rtype: None
    """
    runtime = FakeRuntime()

    assert ServerReachableCheck(runtime).name == "Server reachable"
    assert make_check(runtime).name == "Default model configured"


def test_default_model_passes_when_server_lists_its_runtime_id() -> None:
    """
    The default alias resolves and its runtime id is served.

    :returns: None. A pass means PASS.
    :rtype: None
    """
    result = make_check(FakeRuntime([RUNTIME_ID])).run()

    assert result.status is Status.PASS


def test_default_model_fails_when_server_does_not_list_it() -> None:
    """
    A runtime id missing from the server is a FAIL with a hint.

    :returns: None. A pass means FAIL, naming the id, with the hint.
    :rtype: None
    """
    result = make_check(FakeRuntime(["other-model"])).run()

    assert result.status is Status.FAIL
    assert RUNTIME_ID in result.message
    assert result.fix_hint == "Add it to llama-swap.yaml"


def test_default_model_fails_when_alias_is_not_registered() -> None:
    """
    An alias the registry does not know is a FAIL naming the alias.

    :returns: None. A pass means FAIL, naming the alias, with a hint.
    :rtype: None
    """
    result = make_check(FakeRuntime([RUNTIME_ID]), "ghost").run()

    assert result.status is Status.FAIL
    assert "ghost" in result.message
    assert result.fix_hint is not None


def test_default_model_is_warned_as_skipped_when_unreachable() -> None:
    """
    With the server down the root cause is reported once, by the other
    check, so this one is a WARN that says it was skipped.

    :returns: None. A pass means WARN mentioning the skip.
    :rtype: None
    """
    result = make_check(FakeRuntime([RUNTIME_ID], reachable=False)).run()

    assert result.status is Status.WARN
    assert "skipped" in result.message


def test_default_model_fails_cleanly_when_listing_goes_down() -> None:
    """
    The server answers the ping but fails the listing: a FAIL, no raise.

    :returns: None. A pass means FAIL with a message, the start command
        as hint and no exception.
    :rtype: None
    """
    result = make_check(FlakyRuntime([RUNTIME_ID])).run()

    assert result.status is Status.FAIL
    assert result.message
    assert result.fix_hint == START_HINT


def test_the_start_hint_can_name_the_cpu_compose_file() -> None:
    """
    The hint of a down server follows the compose file of the backend.

    :returns: None. A pass means the hint is the one given, not the CUDA
        compose file.
    :rtype: None
    """
    hint = "docker compose -f deploy/runtime/compose.cpu.yaml up -d"
    result = ServerReachableCheck(
        FakeRuntime(reachable=False), start_hint=hint
    ).run()
    assert result.status is Status.FAIL
    assert result.fix_hint == hint


def test_the_cpu_image_check_passes_with_a_pinned_cpu_tag() -> None:
    """
    A pinned tag with a `cpu` part is the CPU image.

    :returns: None. A pass means PASS naming the tag.
    :rtype: None
    """
    tags = {"LLAMA_SWAP_CPU_TAG": "v280-cpu-b13119"}
    result = CpuImageCheck(lambda: tags).run()
    assert result.status is Status.PASS
    assert "v280-cpu-b13119" in result.message


@pytest.mark.parametrize(
    "tags",
    [
        {},
        {"LLAMA_SWAP_CPU_TAG": ""},
        {"LLAMA_SWAP_CPU_TAG": "cpu"},
        {"LLAMA_SWAP_CPU_TAG": "v280-cuda-b13119"},
        {"LLAMA_SWAP_CPU_TAG": "latest-cpu"},
        {"LLAMA_SWAP_CPU_TAG": "v280-cpu"},
        {"LLAMA_SWAP_CPU_TAG": "v280-cpu-b13119-rc1"},
    ],
)
def test_the_cpu_image_check_warns_on_a_missing_or_wrong_tag(
    tags: dict[str, str],
) -> None:
    """
    A missing, floating or CUDA tag is not the CPU image.

    :param dict[str, str] tags: The `.env` values.
    :returns: None. A pass means a WARN that names the variable and has a
        hint that points at `.env.example`.
    :rtype: None
    """
    result = CpuImageCheck(lambda: tags).run()
    assert result.status is Status.WARN
    assert "LLAMA_SWAP_CPU_TAG" in result.message
    assert result.fix_hint is not None
    assert ".env.example" in result.fix_hint


def test_the_cpu_image_check_warns_when_the_env_cannot_be_read() -> None:
    """
    No `.env` is a WARN, not a crash.

    :returns: None. A pass means a WARN with a hint.
    :rtype: None
    """
    result = CpuImageCheck(lambda: None).run()
    assert result.status is Status.WARN
    assert result.fix_hint is not None


def test_the_cpu_image_check_is_skipped_when_nothing_is_wired() -> None:
    """
    With no tag source (the fake runtime) the check says it is skipped.

    :returns: None. A pass means a WARN that says skipped.
    :rtype: None
    """
    result = CpuImageCheck(None).run()
    assert result.status is Status.WARN
    assert "skipped" in result.message


def test_a_down_server_and_an_unknown_alias_say_what_to_do() -> None:
    """
    The messages and hints carry the facts the user needs.

    :returns: None; a pass means the exact messages and hints.
    :rtype: None
    """
    down = ServerReachableCheck(FakeRuntime(reachable=False)).run()
    ghost = make_check(FakeRuntime([RUNTIME_ID]), "ghost").run()
    assert down.message == "the server is down"
    assert ghost.message == "default model alias 'ghost' is not registered"
    assert ghost.fix_hint == "Set default_model to a registered alias"


def test_the_cpu_image_check_names_the_env_file_it_cannot_read() -> None:
    """
    The WARN names the file and carries the pinning hint.

    :returns: None; a pass means the exact message.
    :rtype: None
    """
    result = CpuImageCheck(lambda: None).run()
    assert result.message == "cannot read deploy/runtime/.env"
