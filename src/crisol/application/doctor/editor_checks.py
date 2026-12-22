"""Doctor checks about the editor integrations (plan section 7, Phase 5).

All read `GET /v1/models` through a plain function (`ServedSource`), never
load a model and never look at generated text. `bootstrap` supplies the
real reader and the tests supply `FakeServedModels`. No port is needed
(plan 4, commit 81).

The ids, tool use and context window to expect come from `editor_entries`
with presets included, because the llama-swap config generator expands
every preset too.

The file is ordered constants, classes, then functions.
"""

from collections.abc import Callable, Sequence

from crisol.application.agent_context import (
    AGENT_HINT,
    agent_context_gap,
    describe_gap,
    describe_ready,
)
from crisol.application.doctor.check import FAKE_SKIPPED, CheckResult, Status
from crisol.application.editor_entries import EditorSource, editor_entries
from crisol.domain.editors import EditorEntry
from crisol.domain.errors import ProviderError, ProviderUnauthorized
from crisol.domain.models import ModelCapability, ServedModel

ServedSource = Callable[[], list[ServedModel]]

FUNCTION_CALLING = "function_calling"
NOT_READ = CheckResult(
    Status.WARN, "skipped: the model list was not read", None
)
UP_HINT = "docker compose -f deploy/runtime/compose.yaml up -d"
DOCTOR_APPLY_HINT = (
    "crisol model apply, then check that llama-swap loaded the new "
    "config (docker compose logs llama-swap)"
)
CAPABILITY_HINT = (
    "Editors may not offer tools for this model. The capability key name "
    "is UNVERIFIED, so llama-swap may simply not advertise it (see "
    "docs/editor.md)"
)
CONTEXT_HINT = (
    "Compare the model's --ctx-size in config/models.yaml with what "
    "llama-swap advertises; run crisol model apply if they differ"
)
KEY_HINT = (
    "This stack sets no API key: remove apiKeys from the llama-swap "
    "config, or send the key (not supported by crisol yet)"
)


class EditorEndpointCheck:
    """
    Tells whether `/v1/models` answers.

    A 401 counts as an answer: the key check reports it.

    :ivar str name: The label of the check.
    """

    name = "Editor endpoint answers"

    def __init__(
        self, served: ServedSource | None, start_hint: str = UP_HINT
    ) -> None:
        """
        Build the check.

        :param ServedSource | None served: Reads the entries. None means
            nothing is wired (the fake runtime).
        :param str start_hint: The command that starts the server, for the
            hint of a FAIL.
        :returns: Nothing.
        :rtype: None
        """
        self._served = served
        self._start_hint = start_hint

    def run(self) -> CheckResult:
        """
        Read the entries.

        :returns: PASS when they are read (or the server answers 401),
            FAIL with the start command when not, a "skipped" WARN with no
            reader.
        :rtype: CheckResult
        """
        if self._served is None:
            return FAKE_SKIPPED
        try:
            entries = self._served()
        except ProviderUnauthorized:
            return CheckResult(Status.PASS, "answers (HTTP 401)", None)
        except ProviderError as error:
            return CheckResult(Status.FAIL, str(error), self._start_hint)
        message = f"/v1/models lists {len(entries)} models"
        return CheckResult(Status.PASS, message, None)


class EditorKeyCheck:
    """
    Tells whether the key setting matches the server.

    Crisol sends no key, so the server must accept none: a 401 is a key
    problem.

    :ivar str name: The label of the check.
    """

    name = "Editor key consistent"

    def __init__(self, served: ServedSource | None) -> None:
        """
        Build the check.

        :param ServedSource | None served: Reads the entries. None means
            nothing is wired (the fake runtime).
        :returns: Nothing.
        :rtype: None
        """
        self._served = served

    def run(self) -> CheckResult:
        """
        Read the entries without a key.

        :returns: PASS on a reply, FAIL on a 401, WARN when the server
            cannot be reached (nothing to judge) or no reader is wired.
        :rtype: CheckResult
        """
        if self._served is None:
            return FAKE_SKIPPED
        try:
            self._served()
        except ProviderUnauthorized:
            message = "the server answered 401: it requires a key"
            return CheckResult(Status.FAIL, message, KEY_HINT)
        except ProviderError:
            return NOT_READ
        return CheckResult(Status.PASS, "no key needed: HTTP 200", None)


class ListedEntriesCheck:
    """
    A base for checks that compare the generated config with the list.

    A subclass sets `name` and writes `judge`.

    :ivar str name: The label of the check.
    """

    name = "Editor entries"

    def __init__(
        self, served: ServedSource | None, source: EditorSource
    ) -> None:
        """
        Build the check.

        :param ServedSource | None served: Reads the entries. None means
            nothing is wired (the fake runtime).
        :param EditorSource source: What the generated config comes from.
        :returns: Nothing.
        :rtype: None
        """
        self._served = served
        self._source = source

    def run(self) -> CheckResult:
        """
        Read both sides and judge them.

        :returns: The judgment, or a WARN when a side cannot be read.
        :rtype: CheckResult
        """
        if self._served is None:
            return FAKE_SKIPPED
        try:
            served = self._served()
        except ProviderError:
            return NOT_READ
        try:
            expected = editor_entries(
                self._source.registry,
                self._source.shared,
                include_presets=True,
            )
        except ValueError as error:
            message = f"cannot list the generated models: {error}"
            return CheckResult(Status.WARN, message, None)
        by_id = {entry.id: entry for entry in served}
        return self.judge(expected, by_id)

    def judge(
        self,
        expected: Sequence[EditorEntry],
        served: dict[str, ServedModel],
    ) -> CheckResult:
        """
        Compare what the config generates with what the server lists.

        :param Sequence[EditorEntry] expected: The generated entries.
        :param dict[str, ServedModel] served: The server's entries by id.
        :returns: What was found.
        :rtype: CheckResult
        """
        raise NotImplementedError


class EditorModelsListedCheck(ListedEntriesCheck):
    """
    Tells whether every generated id is listed by the server.

    :ivar str name: The label of the check.
    """

    name = "Editor models listed"

    def judge(
        self,
        expected: Sequence[EditorEntry],
        served: dict[str, ServedModel],
    ) -> CheckResult:
        """
        Look for ids the server does not list.

        :param Sequence[EditorEntry] expected: The generated entries.
        :param dict[str, ServedModel] served: The server's entries by id.
        :returns: PASS, or FAIL naming the missing ids.
        :rtype: CheckResult
        """
        missing = [e.model_id for e in expected if e.model_id not in served]
        if missing:
            message = f"not listed by /v1/models: {', '.join(missing)}"
            return CheckResult(Status.FAIL, message, DOCTOR_APPLY_HINT)
        message = f"all {len(expected)} generated ids are listed"
        return CheckResult(Status.PASS, message, None)


class EditorToolCallingCheck(ListedEntriesCheck):
    """
    Tells whether tool-use models advertise `function_calling`.

    The key name is unverified, so a gap is a WARN.

    :ivar str name: The label of the check.
    """

    name = "Editor tool calling advertised"

    def judge(
        self,
        expected: Sequence[EditorEntry],
        served: dict[str, ServedModel],
    ) -> CheckResult:
        """
        Look for tool-use models that do not advertise the capability.

        :param Sequence[EditorEntry] expected: The generated entries.
        :param dict[str, ServedModel] served: The server's entries by id.
        :returns: PASS, or WARN naming the models.
        :rtype: CheckResult
        """
        lacking = [
            entry.model_id
            for entry in expected
            if ModelCapability.TOOL_USE in entry.capabilities
            and entry.model_id in served
            and FUNCTION_CALLING not in served[entry.model_id].capabilities
        ]
        if lacking:
            message = (
                f"{FUNCTION_CALLING} not advertised: {', '.join(lacking)}"
            )
            return CheckResult(Status.WARN, message, CAPABILITY_HINT)
        return CheckResult(Status.PASS, "tool-use models advertise it", None)


class EditorContextCheck(ListedEntriesCheck):
    """
    Tells whether the advertised window covers the configured one.

    :ivar str name: The label of the check.
    """

    name = "Editor context length"

    def judge(
        self,
        expected: Sequence[EditorEntry],
        served: dict[str, ServedModel],
    ) -> CheckResult:
        """
        Compare each advertised window with the configured one.

        Ids the server does not list are left to the listed check.

        :param Sequence[EditorEntry] expected: The generated entries.
        :param dict[str, ServedModel] served: The server's entries by id.
        :returns: FAIL naming models below the window, else WARN naming
            models with none, else PASS.
        :rtype: CheckResult
        """
        listed = [e for e in expected if e.model_id in served]
        below = [
            entry.model_id
            for entry in listed
            if is_below(served[entry.model_id], entry)
        ]
        if below:
            message = f"context_length below the window: {', '.join(below)}"
            return CheckResult(Status.FAIL, message, CONTEXT_HINT)
        unknown = [
            entry.model_id
            for entry in listed
            if served[entry.model_id].context_length is None
        ]
        if unknown:
            message = f"context_length not advertised: {', '.join(unknown)}"
            return CheckResult(Status.WARN, message, CONTEXT_HINT)
        return CheckResult(Status.PASS, "advertised windows cover it", None)


class EditorAgentContextCheck(ListedEntriesCheck):
    """
    Tells whether some tool-capable entry has a window big enough for
    agent mode.

    It reads the generated entries only, never the server, and is advice:
    a WARN, never a FAIL.

    :ivar str name: The label of the check.
    """

    name = "Editor agent context"

    def run(self) -> CheckResult:
        """
        Judge the generated entries, presets included.

        :returns: PASS when one tool-capable entry (a base or a preset)
            reaches the agent window, naming the tool-capable bases that
            do not as information, or when none is tool-capable; WARN
            naming the models and the largest window when none reaches
            it, or when the entries cannot be listed; a "skipped" WARN
            with no reader wired (the fake runtime).
        :rtype: CheckResult
        """
        if self._served is None:
            return FAKE_SKIPPED
        try:
            expected = editor_entries(
                self._source.registry,
                self._source.shared,
                include_presets=True,
            )
        except ValueError as error:
            message = f"cannot list the generated models: {error}"
            return CheckResult(Status.WARN, message, None)
        gap = agent_context_gap(expected)
        if gap is None:
            message = describe_ready(expected)
            return CheckResult(Status.PASS, message, None)
        return CheckResult(Status.WARN, describe_gap(gap), AGENT_HINT)


def is_below(model: ServedModel, entry: EditorEntry) -> bool:
    """
    Tell whether an advertised window is smaller than the configured one.

    :param ServedModel model: What the server advertises.
    :param EditorEntry entry: What the config generates.
    :returns: True when a window is advertised and is smaller.
    :rtype: bool
    """
    advertised = model.context_length
    return advertised is not None and advertised < entry.context_length
