"""Tests for `crisol chat`.

They run the command through Typer's `CliRunner` on the fake provider, or on
a recording provider that the tests put in place of `build_container`.

The file is ordered constants, classes, functions, then tests.
"""

import re
from collections.abc import Callable, Iterator
from datetime import timedelta
from pathlib import Path

import pytest
from typer.testing import CliRunner

from crisol.bootstrap import Container
from crisol.domain.chat import (
    ChatChunk,
    ChatRequest,
    Role,
    Timings,
    Usage,
)
from crisol.domain.hardware import HardwareProfile
from crisol.domain.models import ModelRole, ModelSpec
from crisol.entrypoints.cli import chat as chat_module
from crisol.entrypoints.cli.chat import format_footer
from crisol.entrypoints.cli.main import app
from crisol.infrastructure.fakes import (
    FakeHardware,
    FakeModelConfigSource,
    FakeRuntime,
    InMemoryRegistry,
)

RUNNER = CliRunner()
ANSI_ESCAPE = re.compile(r"\x1b\[[0-9;]*m")
UNUSED_LOCAL_URL = "http://127.0.0.1:1/v1"
ALL_ROLES = frozenset(ModelRole)
DEFAULT_SPEC = ModelSpec("chat-dense", "id-dense", ALL_ROLES, None)
OTHER_SPEC = ModelSpec("other", "id-other", ALL_ROLES, None)
FINAL_USAGE = Usage(prompt_tokens=7, completion_tokens=3)

ChunkScript = Callable[[], Iterator[ChatChunk]]


class RecordingProvider:
    """
    A provider that records every request and streams a scripted answer.

    :ivar list[ChatRequest] requests: The requests it received, in order.
    """

    def __init__(self, script: ChunkScript) -> None:
        """
        Build the provider.

        :param ChunkScript script: Makes the chunks for a request.
        :returns: Nothing.
        :rtype: None
        """
        self._script = script
        self.requests: list[ChatRequest] = []

    def stream_chat(self, request: ChatRequest) -> Iterator[ChatChunk]:
        """
        Record the request and return the scripted chunks.

        :param ChatRequest request: The request.
        :returns: The chunks of the script.
        :rtype: Iterator[ChatChunk]
        """
        self.requests.append(request)
        return self._script()


def reply_with(
    usage: Usage | None, timings: Timings | None = None
) -> ChunkScript:
    """
    Make a script that answers "ok" and ends with the given figures.

    :param Usage | None usage: Usage for the final chunk.
    :param Timings | None timings: Timings for the final chunk.
    :returns: The script.
    :rtype: ChunkScript
    """

    def script() -> Iterator[ChatChunk]:
        yield ChatChunk(delta="ok", done=False)
        yield ChatChunk("", True, usage=usage, timings=timings)

    return script


def install_provider(
    monkeypatch: pytest.MonkeyPatch, provider: RecordingProvider
) -> None:
    """
    Make the command build a container around `provider`.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param RecordingProvider provider: The provider to hand over.
    :returns: Nothing.
    :rtype: None
    """
    registry = InMemoryRegistry([DEFAULT_SPEC, OTHER_SPEC])

    def build(_settings: object) -> Container:
        return Container(
            provider=provider,  # type: ignore[arg-type]
            registry=registry,
            runtime=FakeRuntime(available=[]),
            hardware=FakeHardware(HardwareProfile((), 0)),
            model_config=FakeModelConfigSource(),
        )

    monkeypatch.setattr(chat_module, "build_container", build)


@pytest.fixture(autouse=True)
def clean_settings(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """
    Keep the user's own config and CRISOL_* variables out of the tests.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: An empty directory used as the config home.
    :returns: Nothing.
    :rtype: None
    """
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    for name in ("CRISOL_CONFIG", "CRISOL_PROVIDER", "CRISOL_BASE_URL"):
        monkeypatch.delenv(name, raising=False)


def plain(text: str) -> str:
    """
    Remove colour codes from terminal output.

    :param str text: Output that may hold escape codes.
    :returns: The text without them.
    :rtype: str
    """
    return ANSI_ESCAPE.sub("", text)


def test_one_shot_prints_the_reply() -> None:
    """
    A prompt argument runs one turn and prints the provider's reply.

    :returns: Nothing. Passes when the fake's default reply is printed and
        the exit code is 0.
    :rtype: None
    """
    result = RUNNER.invoke(app, ["chat", "hi"])
    assert result.exit_code == 0
    assert "Hello from the fake provider." in plain(result.stdout)


def test_one_shot_sends_the_prompt_as_a_user_message(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    The prompt argument reaches the provider as the user's message.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. Passes when the request ends with the user prompt.
    :rtype: None
    """
    provider = RecordingProvider(reply_with(None))
    install_provider(monkeypatch, provider)
    RUNNER.invoke(app, ["chat", "what is up"])
    last = provider.requests[0].messages[-1]
    assert (last.role, last.content) == (Role.USER, "what is up")


def test_default_model_is_the_registry_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    Without --model the registry's chat default is used.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. Passes when the request names the default's id.
    :rtype: None
    """
    provider = RecordingProvider(reply_with(None))
    install_provider(monkeypatch, provider)
    RUNNER.invoke(app, ["chat", "hi"])
    assert provider.requests[0].model == "id-dense"


@pytest.mark.parametrize("flag", ["--model", "-m"])
def test_model_option_selects_that_alias(
    monkeypatch: pytest.MonkeyPatch, flag: str
) -> None:
    """
    --model (and -m) picks a registry alias for the request.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param str flag: The long or short option name.
    :returns: Nothing. Passes when the request names that alias's id.
    :rtype: None
    """
    provider = RecordingProvider(reply_with(None))
    install_provider(monkeypatch, provider)
    RUNNER.invoke(app, ["chat", flag, "other", "hi"])
    assert provider.requests[0].model == "id-other"


def test_unknown_model_alias_is_a_short_error() -> None:
    """
    An unknown alias exits non-zero with a message and no traceback.

    :returns: Nothing. Passes when the exit code is not 0 and stderr names
        the alias without a traceback.
    :rtype: None
    """
    result = RUNNER.invoke(app, ["chat", "-m", "nope", "hi"])
    assert result.exit_code != 0
    assert "nope" in result.stderr
    assert "Traceback" not in result.output


def test_unreachable_server_hints_at_doctor(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    --provider openai_compat with nothing listening fails with a hint.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. Passes when the exit code is not 0, stderr mentions
        `crisol doctor` and there is no traceback.
    :rtype: None
    """
    monkeypatch.setenv("CRISOL_BASE_URL", UNUSED_LOCAL_URL)
    result = RUNNER.invoke(app, ["chat", "--provider", "openai_compat", "hi"])
    assert result.exit_code != 0
    assert "crisol doctor" in result.stderr
    assert "Traceback" not in result.output


def test_provider_option_overrides_the_settings(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    --provider fake wins over a configured openai_compat provider.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. Passes when the fake answers although the settings
        point at an unreachable real server.
    :rtype: None
    """
    monkeypatch.setenv("CRISOL_PROVIDER", "openai_compat")
    monkeypatch.setenv("CRISOL_BASE_URL", UNUSED_LOCAL_URL)
    result = RUNNER.invoke(app, ["chat", "--provider", "fake", "hi"])
    assert result.exit_code == 0


def test_invalid_provider_value_is_rejected() -> None:
    """
    A provider other than fake or openai_compat is a usage error.

    :returns: Nothing. Passes when the exit code is not 0.
    :rtype: None
    """
    result = RUNNER.invoke(app, ["chat", "--provider", "magic", "hi"])
    assert result.exit_code != 0


def test_bad_config_is_a_short_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    A broken settings value exits non-zero with a message, no traceback.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. Passes when the exit code is not 0 and stderr has
        the message.
    :rtype: None
    """
    monkeypatch.setenv("CRISOL_PROVIDER", "magic")
    result = RUNNER.invoke(app, ["chat", "hi"])
    assert result.exit_code != 0
    assert "provider" in result.stderr
    assert "Traceback" not in result.output


def test_interactive_keeps_history_across_turns(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    The second request carries the first exchange.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. Passes when the second request holds user, assistant
        and user messages in order and the loop ends at end of input.
    :rtype: None
    """
    provider = RecordingProvider(reply_with(None))
    install_provider(monkeypatch, provider)
    result = RUNNER.invoke(app, ["chat"], input="first\nsecond\n")
    assert result.exit_code == 0
    second = provider.requests[1].messages
    assert [(m.role, m.content) for m in second] == [
        (Role.USER, "first"),
        (Role.ASSISTANT, "ok"),
        (Role.USER, "second"),
    ]


def test_interactive_stops_at_an_exit_word(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    An exit word ends the loop without sending anything.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. Passes when only the line before "exit" was sent.
    :rtype: None
    """
    provider = RecordingProvider(reply_with(None))
    install_provider(monkeypatch, provider)
    result = RUNNER.invoke(app, ["chat"], input="one\nexit\nthree\n")
    assert result.exit_code == 0
    assert len(provider.requests) == 1


def test_interactive_ignores_blank_lines(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    An empty line is not sent as a message.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. Passes when only the non-blank line was sent.
    :rtype: None
    """
    provider = RecordingProvider(reply_with(None))
    install_provider(monkeypatch, provider)
    RUNNER.invoke(app, ["chat"], input="\n   \nreal\n")
    assert len(provider.requests) == 1


def test_interactive_uses_the_chosen_model_every_turn(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    --model applies to every turn of the loop.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. Passes when both requests name the chosen id.
    :rtype: None
    """
    provider = RecordingProvider(reply_with(None))
    install_provider(monkeypatch, provider)
    RUNNER.invoke(app, ["chat", "-m", "other"], input="a\nb\n")
    assert [r.model for r in provider.requests] == ["id-other", "id-other"]


def test_footer_shows_usage_and_timings(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    After the last chunk a footer reports tokens, speed and first token.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. Passes when the output has the token counts, the
        generation speed and the time to first token.
    :rtype: None
    """
    timings = Timings(None, 42.5, timedelta(milliseconds=250))
    provider = RecordingProvider(reply_with(FINAL_USAGE, timings))
    install_provider(monkeypatch, provider)
    result = RUNNER.invoke(app, ["chat", "hi"])
    text = plain(result.stdout)
    assert "7 prompt" in text
    assert "3 completion" in text
    assert "42.5 tok/s" in text
    assert "0.25 s" in text


def test_footer_is_absent_without_figures(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    A server that reports nothing gives no footer and no crash.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. Passes when the exit code is 0 and the output is
        only the reply.
    :rtype: None
    """
    provider = RecordingProvider(reply_with(None, None))
    install_provider(monkeypatch, provider)
    result = RUNNER.invoke(app, ["chat", "hi"])
    assert result.exit_code == 0
    assert plain(result.stdout).strip() == "ok"


def test_footer_with_usage_only_omits_timings() -> None:
    """
    Missing timings leave out the speed and time, and keep the tokens.

    :returns: Nothing. Passes when the footer has tokens but neither
        "tok/s" nor "first token".
    :rtype: None
    """
    footer = format_footer(FINAL_USAGE, None)
    assert footer is not None
    assert "7 prompt" in footer
    assert "tok/s" not in footer
    assert "first token" not in footer


def test_footer_with_partial_timings_omits_the_none_values() -> None:
    """
    A timing set with None fields prints only the values it has.

    :returns: Nothing. Passes when only the time to first token appears.
    :rtype: None
    """
    footer = format_footer(None, Timings(None, None, timedelta(seconds=1)))
    assert footer is not None
    assert "1.00 s" in footer
    assert "tok/s" not in footer
    assert "None" not in footer


def test_footer_is_none_when_nothing_is_known() -> None:
    """
    With no usage and no timings there is no footer text.

    :returns: Nothing. Passes when `format_footer` returns None.
    :rtype: None
    """
    assert format_footer(None, None) is None
