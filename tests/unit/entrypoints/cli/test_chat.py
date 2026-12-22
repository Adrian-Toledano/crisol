"""Tests for `crisol chat`.

They run the command through Typer's `CliRunner` on the fake provider, or on
a recording provider that the tests put in place of `build_container`.

The file is ordered constants, classes, functions, then tests.
"""

import errno
import io
import os
from collections.abc import Callable, Iterator
from datetime import timedelta
from pathlib import Path

import pytest
from rich.console import Console
from typer.testing import CliRunner

from crisol.application.chat_session import ChatSession
from crisol.bootstrap import Container
from crisol.domain.chat import (
    ChatChunk,
    ChatRequest,
    Role,
    Timings,
    Usage,
)
from crisol.domain.errors import (
    ConfigError,
    ModelNotFound,
    ProviderUnavailable,
)
from crisol.domain.hardware import HardwareProfile
from crisol.domain.models import ModelRole, ModelSpec, RunningModel
from crisol.domain.routing import RouteDecision, RoutePolicy, RouteRule
from crisol.entrypoints.cli import chat as chat_module
from crisol.entrypoints.cli.chat import (
    ReplyWriter,
    format_footer,
    open_session,
    read_line,
    show_footer,
    show_reply,
    show_route,
)
from crisol.entrypoints.cli.main import app
from crisol.infrastructure.fakes import (
    FakeHardware,
    FakeLLMProvider,
    FakeModelConfigSource,
    FakeRuntime,
    InMemoryRegistry,
)
from tests.unit.entrypoints.cli.cli_support import plain

RUNNER = CliRunner()
UNUSED_LOCAL_URL = "http://127.0.0.1:1/v1"
ALL_ROLES = frozenset(ModelRole)
DEFAULT_SPEC = ModelSpec("qwen3-8b-q4_k_m", "id-dense", ALL_ROLES, None)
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


def thinking_then_reply(thought: str, reply: str) -> ChunkScript:
    """
    Make a script that thinks in two pieces, answers, and ends.

    :param str thought: The thinking text, cut into two chunks.
    :param str reply: The reply text, one chunk. Empty means no reply chunk.
    :returns: The script.
    :rtype: ChunkScript
    """
    middle = len(thought) // 2

    def script() -> Iterator[ChatChunk]:
        yield ChatChunk("", False, reasoning=thought[:middle])
        yield ChatChunk("", False, reasoning=thought[middle:])
        if reply:
            yield ChatChunk(reply, False)
        yield ChatChunk("", True, usage=FINAL_USAGE)

    return script


def raising(error: BaseException, *deltas: str) -> ChunkScript:
    """
    Make a script that yields some deltas, then raises `error`.

    :param BaseException error: What to raise after the deltas.
    :param str deltas: Text of the chunks to yield first.
    :returns: The script.
    :rtype: ChunkScript
    """

    def script() -> Iterator[ChatChunk]:
        for delta in deltas:
            yield ChatChunk(delta=delta, done=False)
        raise error

    return script


def deltas_then_done(*deltas: str) -> ChunkScript:
    """
    Make a script that yields the deltas and then an empty final chunk.

    :param str deltas: Text of the chunks to yield first.
    :returns: The script.
    :rtype: ChunkScript
    """

    def script() -> Iterator[ChatChunk]:
        for delta in deltas:
            yield ChatChunk(delta=delta, done=False)
        yield ChatChunk("", True)

    return script


def install_provider(
    monkeypatch: pytest.MonkeyPatch,
    provider: RecordingProvider,
    specs: tuple[ModelSpec, ...] = (DEFAULT_SPEC, OTHER_SPEC),
    runtime: FakeRuntime | None = None,
) -> None:
    """
    Make the command build a container around `provider`.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param RecordingProvider provider: The provider to hand over.
    :param tuple[ModelSpec, ...] specs: The models the registry holds.
    :param FakeRuntime | None runtime: The runtime to hand over, or an
        empty one.
    :returns: Nothing.
    :rtype: None
    """
    registry = InMemoryRegistry(specs)
    fake_runtime = runtime or FakeRuntime(available=[])

    def build(_settings: object) -> Container:
        return Container(
            provider=provider,  # type: ignore[arg-type]
            registry=registry,
            runtime=fake_runtime,
            hardware=FakeHardware(HardwareProfile((), 0)),
            model_config=FakeModelConfigSource(),
        )

    monkeypatch.setattr(chat_module, "build_container", build)


def install_policy(
    monkeypatch: pytest.MonkeyPatch, policy: RoutePolicy | None
) -> None:
    """
    Make the command read `policy` as the routing block.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param RoutePolicy | None policy: The policy, or None for no block.
    :returns: Nothing.
    :rtype: None
    """
    monkeypatch.setattr(
        chat_module, "build_route_policy", lambda _settings: policy
    )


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
    names = ("CRISOL_CONFIG", "CRISOL_PROVIDER", "CRISOL_BASE_URL")
    for name in (*names, "CRISOL_THINK"):
        monkeypatch.delenv(name, raising=False)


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
    After the last chunk a footer reports tokens, speed and prompt eval.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. Passes when the output has the token counts, the
        generation speed and the prompt evaluation time.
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
        "tok/s" nor "prompt eval".
    :rtype: None
    """
    footer = format_footer(FINAL_USAGE, None)
    assert footer is not None
    assert "7 prompt" in footer
    assert "tok/s" not in footer
    assert "prompt eval" not in footer


def test_footer_with_partial_timings_omits_the_none_values() -> None:
    """
    A timing set with None fields prints only the values it has.

    :returns: Nothing. Passes when only the prompt evaluation time appears.
    :rtype: None
    """
    footer = format_footer(None, Timings(None, None, timedelta(seconds=1)))
    assert footer is not None
    assert "1.00 s" in footer
    assert "tok/s" not in footer
    assert "None" not in footer


def test_footer_lists_usage_then_speed_then_prompt_eval() -> None:
    """
    All three parts appear in that order, joined by a bar.

    :returns: Nothing. Passes when the footer text is exactly the expected
        line.
    :rtype: None
    """
    timings = Timings(None, 42.5, timedelta(milliseconds=250))
    assert format_footer(FINAL_USAGE, timings) == (
        "7 prompt + 3 completion tokens | 42.5 tok/s | 0.25 s prompt eval"
    )


def test_footer_prints_a_speed_of_zero() -> None:
    """
    A speed of 0.0 is a value, not a missing one.

    :returns: Nothing. Passes when the footer is "0.0 tok/s".
    :rtype: None
    """
    assert format_footer(None, Timings(None, 0.0, None)) == "0.0 tok/s"


def test_footer_with_speed_only_and_with_prompt_eval_only() -> None:
    """
    Each timing alone gives only its own part.

    :returns: Nothing. Passes when each footer is exactly one part.
    :rtype: None
    """
    speed = format_footer(None, Timings(None, 42.5, None))
    first = format_footer(None, Timings(None, None, timedelta(seconds=1)))
    assert speed == "42.5 tok/s"
    assert first == "1.00 s prompt eval"


def test_footer_is_none_when_nothing_is_known() -> None:
    """
    With no usage and no timings there is no footer text.

    :returns: Nothing. Passes when `format_footer` returns None.
    :rtype: None
    """
    assert format_footer(None, None) is None


def test_no_provider_option_keeps_the_configured_provider(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    Without --provider the configured provider is used.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. Passes when the configured, unreachable real server
        is tried, so the command fails with the doctor hint.
    :rtype: None
    """
    monkeypatch.setenv("CRISOL_PROVIDER", "openai_compat")
    monkeypatch.setenv("CRISOL_BASE_URL", UNUSED_LOCAL_URL)
    result = RUNNER.invoke(app, ["chat", "hi"])
    assert result.exit_code == 1
    assert "crisol doctor" in result.stderr


@pytest.mark.parametrize("word", ["exit", "quit", ":q", "EXIT", "Quit"])
def test_every_exit_word_ends_the_loop(
    monkeypatch: pytest.MonkeyPatch, word: str
) -> None:
    """
    Each exit word, in any case, ends the loop without being sent.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param str word: One exit word, from the parametrize table.
    :returns: Nothing. Passes when only the line before the word was sent.
    :rtype: None
    """
    provider = RecordingProvider(reply_with(None))
    install_provider(monkeypatch, provider)
    result = RUNNER.invoke(app, ["chat"], input=f"one\n{word}\nthree\n")
    assert result.exit_code == 0
    assert len(provider.requests) == 1


def test_an_empty_prompt_argument_is_sent_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    An empty string as the prompt is a one-shot prompt, not a conversation.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. Passes when one empty user message is sent and the
        standard input is not read.
    :rtype: None
    """
    provider = RecordingProvider(reply_with(None))
    install_provider(monkeypatch, provider)
    RUNNER.invoke(app, ["chat", ""], input="never read\n")
    assert [r.messages[-1].content for r in provider.requests] == [""]


def test_a_stream_with_no_chunks_prints_nothing_and_succeeds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    A provider that yields no chunk gives no text, no footer, no crash.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. Passes when the exit code is 0 and the output holds
        only whitespace.
    :rtype: None
    """
    provider = RecordingProvider(lambda: iter(()))
    install_provider(monkeypatch, provider)
    result = RUNNER.invoke(app, ["chat", "hi"])
    assert result.exit_code == 0
    assert result.stdout.strip() == ""


def test_deltas_are_printed_verbatim_not_as_markup(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    Square brackets in the reply are not read as rich markup.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. Passes when the output is the delta, brackets kept.
    :rtype: None
    """
    provider = RecordingProvider(deltas_then_done("[bold]x[/]"))
    install_provider(monkeypatch, provider)
    result = RUNNER.invoke(app, ["chat", "hi"])
    assert plain(result.stdout) == "[bold]x[/]\n"


def test_the_footer_starts_on_its_own_line_after_the_reply(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    A newline ends the reply before the footer is printed.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. Passes when the output is the reply line, then the
        footer line.
    :rtype: None
    """
    provider = RecordingProvider(reply_with(FINAL_USAGE))
    install_provider(monkeypatch, provider)
    result = RUNNER.invoke(app, ["chat", "hi"])
    assert plain(result.stdout).splitlines() == [
        "ok",
        "7 prompt + 3 completion tokens",
    ]


def test_no_chat_model_is_a_short_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    A registry without a chat model exits 1 with a message, no traceback.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. Passes when the exit code is 1, stderr starts with
        "error: " and there is no traceback.
    :rtype: None
    """
    provider = RecordingProvider(reply_with(None))
    code_only = ModelSpec(
        "coder", "id-code", frozenset({ModelRole.CODE}), None
    )
    install_provider(monkeypatch, provider, specs=(code_only,))
    result = RUNNER.invoke(app, ["chat", "hi"])
    assert result.exit_code == 1
    assert result.stderr.startswith("error: ")
    assert "Traceback" not in result.output
    assert provider.requests == []


def test_unavailable_error_has_the_hint_on_its_own_line(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    A down server gives the message, then the doctor hint on a new line.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. Passes when stderr is exactly the prefixed message
        and the hint line.
    :rtype: None
    """
    script = raising(ProviderUnavailable("server is down"))
    install_provider(monkeypatch, RecordingProvider(script))
    result = RUNNER.invoke(app, ["chat", "hi"])
    assert result.stderr.splitlines() == [
        "error: server is down",
        "Hint: run `crisol doctor` to check the server.",
    ]


def test_other_provider_errors_have_no_doctor_hint(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    An error that is not "unavailable" gets no doctor hint.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. Passes when the exit is 1 and stderr is the message
        alone.
    :rtype: None
    """
    script = raising(ModelNotFound("gone"))
    install_provider(monkeypatch, RecordingProvider(script))
    result = RUNNER.invoke(app, ["chat", "hi"])
    assert result.exit_code == 1
    assert "crisol doctor" not in result.stderr
    assert result.stderr.startswith("error: ")


def test_a_provider_error_ends_an_interactive_session(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    In a conversation, a provider error ends the session with exit 1.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. Passes when the second line is never sent.
    :rtype: None
    """
    provider = RecordingProvider(raising(ProviderUnavailable("down")))
    install_provider(monkeypatch, provider)
    result = RUNNER.invoke(app, ["chat"], input="a\nb\n")
    assert result.exit_code == 1
    assert len(provider.requests) == 1


def test_ctrl_c_while_streaming_exits_130_without_traceback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    Ctrl-C during a reply ends the command quietly with code 130.

    Typer already turns KeyboardInterrupt into this exit; the test keeps it
    from regressing (for example if chat_command ever catches it).

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. Passes when the exit code is 130 and it is a clean
        exit, not an uncaught exception.
    :rtype: None
    """
    script = raising(KeyboardInterrupt(), "par")
    install_provider(monkeypatch, RecordingProvider(script))
    result = RUNNER.invoke(app, ["chat", "hi"])
    assert result.exit_code == 130
    assert isinstance(result.exception, SystemExit)


def test_ctrl_c_at_the_prompt_exits_130(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    Ctrl-C while the user is typing ends the conversation with code 130.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. Passes when the exit code is 130.
    :rtype: None
    """
    install_provider(monkeypatch, RecordingProvider(reply_with(None)))

    def interrupt(_prompt: str) -> str:
        raise KeyboardInterrupt

    monkeypatch.setattr("builtins.input", interrupt)
    result = RUNNER.invoke(app, ["chat"])
    assert result.exit_code == 130


def test_a_broken_pipe_ends_the_command_without_traceback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    A closed output pipe (such as `| head`) ends the command quietly.

    Typer already handles an EPIPE OSError; the test keeps it that way.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. Passes when the exit code is 1, it is a clean exit
        and nothing is written on standard error.
    :rtype: None
    """
    script = raising(BrokenPipeError(errno.EPIPE, "Broken pipe"), "par")
    install_provider(monkeypatch, RecordingProvider(script))
    result = RUNNER.invoke(app, ["chat", "hi"])
    assert result.exit_code == 1
    assert isinstance(result.exception, SystemExit)
    assert result.stderr == ""


def test_reasoning_is_printed_before_the_reply_with_a_blank_line_between(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    The thinking comes first, then an empty line, then the reply and footer.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. Passes when the lines are thought, blank, reply,
        footer.
    :rtype: None
    """
    provider = RecordingProvider(thinking_then_reply("pondering", "ok"))
    install_provider(monkeypatch, provider)
    result = RUNNER.invoke(app, ["chat", "hi"])
    assert plain(result.stdout).splitlines() == [
        "pondering",
        "",
        "ok",
        "7 prompt + 3 completion tokens",
    ]


def test_a_reply_that_only_thinks_is_not_empty_and_has_its_footer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    When the token budget ends inside the thinking, the thinking is shown.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. Passes when the thought and the footer are printed
        on their own lines with no blank reply between them.
    :rtype: None
    """
    provider = RecordingProvider(thinking_then_reply("pondering", ""))
    install_provider(monkeypatch, provider)
    result = RUNNER.invoke(app, ["chat", "hi"])
    assert plain(result.stdout).splitlines() == [
        "pondering",
        "7 prompt + 3 completion tokens",
    ]


def test_reasoning_is_dim_italic_and_the_reply_is_not() -> None:
    """
    On a colour terminal the thinking carries the dim and italic style, and
    the reply and the brackets of the thinking are printed as plain text.

    :returns: Nothing. Passes when the thinking is wrapped in the dim italic
        escape codes, the reply is outside them, and brackets are verbatim.
    :rtype: None
    """
    out = io.StringIO()
    console = Console(file=out, force_terminal=True, color_system="standard")
    provider = FakeLLMProvider(
        known_models=("id-dense",),
        default_reply="answer",
        reasoning="[b]hmm",
        chunk_size=100,
    )
    session = ChatSession(provider, InMemoryRegistry((DEFAULT_SPEC,)))
    show_reply(session, console, "hi", None)
    dim_italic = "\x1b[2;3m"
    assert f"{dim_italic}[b]hmm\x1b[0m" in out.getvalue()
    assert "\nanswer" in out.getvalue()
    assert f"{dim_italic}answer" not in out.getvalue()


def sent_think(
    monkeypatch: pytest.MonkeyPatch, args: list[str], config: str = ""
) -> bool | None:
    """
    Run `crisol chat hi` with the arguments and read the `think` option.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param list[str] args: Extra arguments after the prompt.
    :param str config: Text of the config file, empty for none.
    :returns: The `think` option of the request the provider received.
    :rtype: bool | None
    """
    if config:
        path = Path(os.environ["XDG_CONFIG_HOME"]) / "crisol" / "config.yaml"
        path.parent.mkdir(exist_ok=True)
        path.write_text(config)
    provider = RecordingProvider(deltas_then_done("ok"))
    install_provider(monkeypatch, provider)
    result = RUNNER.invoke(app, ["chat", "hi", *args])
    assert result.exit_code == 0
    return provider.requests[0].options.think


def test_thinking_is_left_to_the_server_by_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    Without a flag or a setting, the request does not touch thinking.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. Passes when `think` is None.
    :rtype: None
    """
    assert sent_think(monkeypatch, []) is None


def test_no_think_turns_thinking_off_for_the_request(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    `--no-think` asks the provider for no thinking.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. Passes when `think` is False.
    :rtype: None
    """
    assert sent_think(monkeypatch, ["--no-think"]) is False


def test_the_setting_can_turn_thinking_off_and_the_flag_overrides_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    `think: false` in the config is the default; `--think` wins over it and
    goes back to the server default (nothing is sent).

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. Passes when the setting gives False and the flag
        gives None.
    :rtype: None
    """
    assert sent_think(monkeypatch, [], "think: false\n") is False
    assert sent_think(monkeypatch, ["--think"], "think: false\n") is None


def test_newlines_that_end_the_thinking_do_not_add_blank_lines(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    Qwen3 ends its thinking with blank lines; they must not stack on top of
    the one the command prints, while inner newlines are kept.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. Passes when the output is one blank line, not three.
    :rtype: None
    """

    def script() -> Iterator[ChatChunk]:
        yield ChatChunk("", False, reasoning="one\ntwo")
        yield ChatChunk("", False, reasoning="\n\n")
        yield ChatChunk("ok", False)
        yield ChatChunk("", True)

    install_provider(monkeypatch, RecordingProvider(script))
    result = RUNNER.invoke(app, ["chat", "hi"])
    assert plain(result.stdout).splitlines() == ["one", "two", "", "ok"]


def written_by_reply_writer(*chunks: ChatChunk) -> str:
    """
    Feed chunks to a ReplyWriter on a plain console and read the output.

    :param ChatChunk chunks: The chunks to write, in order.
    :returns: Everything printed, before `finish`.
    :rtype: str
    """
    out = io.StringIO()
    writer = ReplyWriter(Console(file=out, width=80))
    for chunk in chunks:
        writer.write(chunk)
    return out.getvalue()


def test_the_reply_after_thinking_starts_after_one_blank_line() -> None:
    """
    A reply cut in pieces follows the thinking after one blank line.

    :returns: Nothing. Passes when the output is `t`, one blank line, `abc`.
    :rtype: None
    """
    written = written_by_reply_writer(
        ChatChunk("", False, reasoning="t"),
        ChatChunk("a", False),
        ChatChunk("b", False),
        ChatChunk("c", False),
    )
    assert written == "t\n\nabc"


def test_leading_newlines_of_the_reply_after_thinking_are_dropped() -> None:
    """
    Qwen3 starts its reply with blank lines; they must not add to the one
    the command prints.

    :returns: Nothing. Passes when exactly one blank line separates the
        thinking and `ok`, also when the newlines come in their own chunk.
    :rtype: None
    """
    joined = written_by_reply_writer(
        ChatChunk("", False, reasoning="t"), ChatChunk("\n\nok", False)
    )
    apart = written_by_reply_writer(
        ChatChunk("", False, reasoning="t"),
        ChatChunk("\n\n", False),
        ChatChunk("ok", False),
    )
    assert joined == "t\n\nok"
    assert apart == "t\n\nok"


def test_leading_newlines_without_thinking_are_kept() -> None:
    """
    Only the gap after thinking is trimmed; a plain reply is verbatim.

    :returns: Nothing. Passes when the reply keeps its leading newline.
    :rtype: None
    """
    assert written_by_reply_writer(ChatChunk("\nok", False)) == "\nok"


def test_thinking_chunks_keep_their_inner_newlines() -> None:
    """
    Newlines that end one thinking chunk are printed once more text follows.

    :returns: Nothing. Passes when the chunks join exactly.
    :rtype: None
    """
    written = written_by_reply_writer(
        ChatChunk("", False, reasoning="a\n"),
        ChatChunk("", False, reasoning="b\n\n"),
        ChatChunk("", False, reasoning="c"),
    )
    assert written == "a\nb\n\nc"


def test_newline_only_thinking_chunks_are_held_and_then_printed() -> None:
    """
    Chunks made only of newlines add up and come out before the next text.

    :returns: Nothing. Passes when a blank line separates `a` and `b`.
    :rtype: None
    """
    written = written_by_reply_writer(
        ChatChunk("", False, reasoning="a"),
        ChatChunk("", False, reasoning="\n"),
        ChatChunk("", False, reasoning="\n"),
        ChatChunk("", False, reasoning="b"),
    )
    assert written == "a\n\nb"


def test_trailing_spaces_of_thinking_are_kept() -> None:
    """
    Only newlines are held back at the end of thinking, not spaces.

    :returns: Nothing. Passes when the spaces are printed.
    :rtype: None
    """
    written = written_by_reply_writer(ChatChunk("", False, reasoning="a  "))
    assert written == "a  "


def test_one_chunk_with_thinking_and_reply_prints_them_in_order() -> None:
    """
    A chunk that carries both prints the thought, a blank line, the reply.

    :returns: Nothing. Passes when the output has that order.
    :rtype: None
    """
    written = written_by_reply_writer(ChatChunk("ok", False, reasoning="t"))
    assert written == "t\n\nok"


def test_only_newlines_are_dropped_from_the_start_of_the_reply() -> None:
    """
    Spaces at the start of a reply after thinking belong to the reply.

    :returns: Nothing. Passes when the indentation is printed.
    :rtype: None
    """
    written = written_by_reply_writer(
        ChatChunk("", False, reasoning="t"), ChatChunk("\n  ok", False)
    )
    assert written == "t\n\n  ok"


FENCE = "`" * 3
AUTO_POLICY = RoutePolicy(
    "qwen3-8b-q4_k_m", True, (RouteRule(None, None, True, "other"),)
)


def test_auto_prints_the_route_line_before_each_reply(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    --model auto prints one `route:` line per turn.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. A pass means two route lines naming each model.
    :rtype: None
    """
    provider = RecordingProvider(reply_with(None))
    install_provider(monkeypatch, provider)
    install_policy(monkeypatch, AUTO_POLICY)
    result = RUNNER.invoke(
        app,
        ["chat", "-m", "auto"],
        input=f"plain\n{FENCE}x{FENCE}\n",
    )
    found = [x for x in plain(result.stdout).splitlines() if "route:" in x]
    lines = [x[x.index("route:") :] for x in found]
    assert [line.split()[1] for line in lines] == [
        "qwen3-8b-q4_k_m",
        "other",
    ]
    assert lines[0].startswith("route: qwen3-8b-q4_k_m (")
    assert lines[0].endswith(")")


def test_auto_sends_each_turn_to_its_chosen_model_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    Each turn goes to the id of its own choice, with the shared history.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. A pass means two ids and a growing history.
    :rtype: None
    """
    provider = RecordingProvider(reply_with(None))
    install_provider(monkeypatch, provider)
    install_policy(monkeypatch, AUTO_POLICY)
    RUNNER.invoke(
        app, ["chat", "-m", "auto"], input=f"plain\n{FENCE}x{FENCE}\n"
    )
    assert [r.model for r in provider.requests] == ["id-dense", "id-other"]
    assert len(provider.requests[1].messages) == 3


def test_auto_keeps_the_loaded_model_when_sticky(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    With the other model loaded, a plain turn stays on it.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. A pass means the request names the loaded id.
    :rtype: None
    """
    provider = RecordingProvider(reply_with(None))
    runtime = FakeRuntime(
        ["id-other"], [RunningModel("id-other", "ready", None)]
    )
    install_provider(monkeypatch, provider, runtime=runtime)
    install_policy(monkeypatch, AUTO_POLICY)
    RUNNER.invoke(app, ["chat", "-m", "auto", "plain"])
    assert provider.requests[0].model == "id-other"


def test_auto_without_a_routing_block_is_a_short_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    No `routing:` block: exit 1, one line naming the block, no request.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. A pass means exit 1 and no request.
    :rtype: None
    """
    provider = RecordingProvider(reply_with(None))
    install_provider(monkeypatch, provider)
    install_policy(monkeypatch, None)
    result = RUNNER.invoke(app, ["chat", "-m", "auto", "hi"])
    assert result.exit_code == 1
    assert "routing:" in result.stderr
    assert len(result.stderr.strip().splitlines()) == 1
    assert provider.requests == []


def test_a_named_model_prints_no_route_line(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    Without auto the output has no route line.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. A pass means no `route:` in the output.
    :rtype: None
    """
    provider = RecordingProvider(reply_with(None))
    install_provider(monkeypatch, provider)
    install_policy(monkeypatch, AUTO_POLICY)
    result = RUNNER.invoke(app, ["chat", "-m", "other", "hi"])
    assert "route:" not in result.stdout


DIM = "\x1b[2m"
DIM_ITALIC = "\x1b[2;3m"
HIGHLIGHT_NUMBER = "\x1b[1;36m"
RESET = "\x1b[0m"


def colour_console() -> tuple[Console, io.StringIO]:
    """
    Make a console that writes escape codes, and the buffer it writes to.

    :returns: The console and its buffer.
    :rtype: tuple[Console, io.StringIO]
    """
    out = io.StringIO()
    console = Console(file=out, force_terminal=True, color_system="standard")
    return console, out


def test_thinking_newlines_are_held_from_the_end_not_the_start() -> None:
    """
    Newlines at the start of thinking are printed; those at the end wait.

    :returns: Nothing. Passes when a leading newline is kept and the two
        trailing ones come out only before more thinking.
    :rtype: None
    """
    written = written_by_reply_writer(
        ChatChunk("", False, reasoning="\nab\n\n"),
        ChatChunk("", False, reasoning="c"),
    )
    assert written == "\nab\n\nc"


def test_thinking_chunks_follow_each_other_on_one_line() -> None:
    """
    Thinking chunks are printed with no line end of their own.

    :returns: Nothing. Passes when two chunks give `ab` and the escape
        codes show dim italic text with no line end inside it.
    :rtype: None
    """
    console, out = colour_console()
    writer = ReplyWriter(console)
    writer.write(ChatChunk("", False, reasoning="a"))
    writer.write(ChatChunk("", False, reasoning="b"))
    assert out.getvalue() == f"{DIM_ITALIC}a{RESET}{DIM_ITALIC}b{RESET}"


def test_reply_text_is_not_highlighted_or_marked_up() -> None:
    """
    The reply is printed as given: no number colouring, no line end.

    :returns: Nothing. Passes when digits and brackets come out with no
        escape code at all.
    :rtype: None
    """
    console, out = colour_console()
    writer = ReplyWriter(console)
    writer.write(ChatChunk("a 42 [b]x", False))
    writer.write(ChatChunk("y", False))
    assert out.getvalue() == "a 42 [b]xy"


def test_reply_after_thinking_is_not_highlighted_and_loses_newlines() -> None:
    """
    After thinking, the reply loses only its leading newlines, and is plain.

    :returns: Nothing. Passes when the text after the blank line is plain
        and `X` stays when it is the first character.
    :rtype: None
    """
    console, out = colour_console()
    writer = ReplyWriter(console)
    writer.write(ChatChunk("", False, reasoning="t"))
    writer.write(ChatChunk("\n\nX 7", False))
    assert out.getvalue().endswith(f"{RESET}\n\nX 7")


def test_read_line_asks_with_a_prompt_mark(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    The line is read with the `> ` prompt.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. Passes when input is called with `> ` and the line
        comes back stripped.
    :rtype: None
    """
    asked: list[str] = []

    def fake_input(prompt: str) -> str:
        asked.append(prompt)
        return "  hi  "

    monkeypatch.setattr("builtins.input", fake_input)
    assert read_line() == "hi"
    assert asked == ["> "]


class RouteStub:
    """
    A session that routes every turn to one fixed decision.

    :ivar RouteDecision decision: What `route` returns.
    """

    def __init__(self, model: str, reason: str) -> None:
        """
        Build the stub.

        :param str model: The model of the decision.
        :param str reason: The reason of the decision.
        :returns: Nothing.
        :rtype: None
        """
        self.decision = RouteDecision(model, reason)

    def route(self, _text: str) -> RouteDecision:
        """
        Return the fixed decision.

        :param str _text: Ignored.
        :returns: The decision.
        :rtype: RouteDecision
        """
        return self.decision


def test_route_line_is_dim_and_printed_verbatim() -> None:
    """
    The route line is dim, with no number colouring and no markup.

    :returns: Nothing. Passes when the line is dim, digits and brackets are
        plain, and the model name is returned.
    :rtype: None
    """
    console, out = colour_console()
    stub = RouteStub("m1", "rule 3 [b]")
    chosen = show_route(stub, console, "hi")  # type: ignore[arg-type]
    assert chosen == "m1"
    assert out.getvalue() == f"{DIM}route: m1 (rule 3 [b]){RESET}\n"


def test_footer_is_dim_and_its_numbers_are_not_highlighted() -> None:
    """
    The footer is dim and its figures carry no colour of their own.

    :returns: Nothing. Passes when only the dim code wraps the line.
    :rtype: None
    """
    console, out = colour_console()
    final = ChatChunk("", True, usage=Usage(7, 3))
    show_footer(console, final)
    text = "7 prompt + 3 completion tokens"
    assert out.getvalue() == f"{DIM}{text}{RESET}\n"


def test_a_plain_session_has_no_router(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    `open_session` routes only when asked to.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. Passes when a session opened without `auto` cannot
        route and does not read the routing block.
    :rtype: None
    """
    install_provider(monkeypatch, RecordingProvider(reply_with(None)))
    install_policy(monkeypatch, AUTO_POLICY)
    session = open_session(None, None)
    with pytest.raises(ConfigError):
        session.route("hi")


def test_auto_reads_the_routing_block_of_the_loaded_settings(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    The routing block is read from the settings the session loaded.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. Passes when the policy builder got real settings.
    :rtype: None
    """
    install_provider(monkeypatch, RecordingProvider(reply_with(None)))
    seen: list[object] = []

    def build_policy(settings: object) -> RoutePolicy:
        seen.append(settings)
        return AUTO_POLICY

    monkeypatch.setattr(chat_module, "build_route_policy", build_policy)
    open_session(None, None, auto=True)
    assert len(seen) == 1
    assert seen[0] is not None


def test_auto_error_names_the_block_and_the_models_file(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    The error for a missing routing block names the models file.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. Passes when the message is the sentence followed by
        the path of the models file.
    :rtype: None
    """
    install_provider(monkeypatch, RecordingProvider(reply_with(None)))
    install_policy(monkeypatch, None)
    result = RUNNER.invoke(app, ["chat", "-m", "auto", "hi"])
    sentence = "error: --model auto needs a routing: block in "
    assert result.stderr.strip() == f"{sentence}config/models.yaml"
