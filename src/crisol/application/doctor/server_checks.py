"""Doctor checks about the inference server (plan section 7).

Each check gets only the ports it needs.
"""

import re
from collections.abc import Callable, Mapping

from crisol.application.doctor.check import FAKE_SKIPPED, CheckResult, Status
from crisol.domain.errors import ModelNotFound, ProviderError
from crisol.domain.ports import ModelRegistry, ModelRuntime

START_HINT = "docker compose -f deploy/runtime/compose.yaml up -d"
CPU_START_HINT = "docker compose -f deploy/runtime/compose.cpu.yaml up -d"
CPU_TAG_VARIABLE = "LLAMA_SWAP_CPU_TAG"
# A pinned CPU tag: llama-swap release, `cpu`, llama.cpp build.
CPU_TAG_PATTERN = r"v\d+-cpu-b\d+"
CPU_TAG_HINT = (
    "Set LLAMA_SWAP_CPU_TAG in deploy/runtime/.env to a versioned CPU tag "
    "(copy deploy/runtime/.env.example, ADR-0039)"
)
TagSource = Callable[[], Mapping[str, str] | None]


class ServerReachableCheck:
    """
    Tells whether the inference server answers.

    :ivar str name: The label of the check.
    """

    name = "Server reachable"

    def __init__(
        self, runtime: ModelRuntime, start_hint: str = START_HINT
    ) -> None:
        """
        Build the check.

        :param ModelRuntime runtime: The engine to ping.
        :param str start_hint: The command that starts the server, for
            the compose file of the backend in use.
        :returns: Nothing.
        :rtype: None
        """
        self._runtime = runtime
        self._start_hint = start_hint

    def run(self) -> CheckResult:
        """
        Ping the server.

        :returns: PASS when it answers, FAIL with the start command if not.
        :rtype: CheckResult
        """
        if self._runtime.is_reachable():
            return CheckResult(Status.PASS, "the server answers", None)
        return CheckResult(Status.FAIL, "the server is down", self._start_hint)


class DefaultModelCheck:
    """
    Tells whether the default model is registered and served.

    When the server is unreachable the check is a WARN ("skipped"), not a
    FAIL: `ServerReachableCheck` already reports that root cause.

    :ivar str name: The label of the check.
    """

    name = "Default model configured"

    def __init__(
        self,
        runtime: ModelRuntime,
        registry: ModelRegistry,
        default_alias: str,
        start_hint: str = START_HINT,
    ) -> None:
        """
        Build the check.

        :param ModelRuntime runtime: The engine that lists its models.
        :param ModelRegistry registry: Resolves the alias to a runtime id.
        :param str default_alias: The configured default model alias.
        :param str start_hint: The command that starts the server, for
            the compose file of the backend in use.
        :returns: Nothing.
        :rtype: None
        """
        self._runtime = runtime
        self._registry = registry
        self._alias = default_alias
        self._start_hint = start_hint

    def run(self) -> CheckResult:
        """
        Resolve the default alias and look for it on the server.

        :returns: PASS when the server lists the model. WARN when the
            server is unreachable. FAIL when the alias is unknown, the
            model is not served or the listing fails.
        :rtype: CheckResult
        """
        if not self._runtime.is_reachable():
            return CheckResult(
                Status.WARN, "skipped: server not reachable", None
            )
        try:
            runtime_id = self._registry.get(self._alias).runtime_id
        except ModelNotFound:
            return self._unknown_alias()
        return self._check_served(runtime_id)

    def _unknown_alias(self) -> CheckResult:
        """
        Build the result for an alias the registry does not know.

        :returns: A FAIL naming the alias.
        :rtype: CheckResult
        """
        return CheckResult(
            Status.FAIL,
            f"default model alias '{self._alias}' is not registered",
            "Set default_model to a registered alias",
        )

    def _check_served(self, runtime_id: str) -> CheckResult:
        """
        Look for the runtime id in the server's model list.

        :param str runtime_id: The id the server must list.
        :returns: PASS if listed, otherwise a FAIL.
        :rtype: CheckResult
        """
        try:
            served = self._runtime.available()
        except ProviderError as error:
            message = f"cannot list the server's models: {error}"
            return CheckResult(Status.FAIL, message, self._start_hint)
        if runtime_id in served:
            return CheckResult(Status.PASS, f"'{runtime_id}' is served", None)
        return CheckResult(
            Status.FAIL,
            f"'{runtime_id}' is not listed by the server",
            "Add it to llama-swap.yaml",
        )


class CpuImageCheck:
    """
    Tells whether the CPU compose file will start a pinned CPU image.

    It reads the `LLAMA_SWAP_CPU_TAG` value of the Compose `.env`; it does
    not ask Docker (ADR-0039). Run it only with `backend: cpu`.

    :ivar str name: The label of the check.
    """

    name = "CPU image pinned"

    def __init__(self, tags: TagSource | None) -> None:
        """
        Build the check.

        :param TagSource | None tags: Returns the values of the Compose
            `.env`, or None when the file cannot be read. A None source
            means nothing is wired (the fake runtime).
        :returns: Nothing.
        :rtype: None
        """
        self._tags = tags

    def run(self) -> CheckResult:
        """
        Look at the CPU image tag.

        :returns: PASS for a pinned tag such as `v280-cpu-b13119`. WARN when
            the tag is missing, floating or not a pinned CPU tag, or the file
            cannot be read. A "skipped" WARN with no tag source.
        :rtype: CheckResult
        """
        if self._tags is None:
            return FAKE_SKIPPED
        values = self._tags()
        if values is None:
            return CheckResult(
                Status.WARN, "cannot read deploy/runtime/.env", CPU_TAG_HINT
            )
        tag = values.get(CPU_TAG_VARIABLE, "")
        if not re.fullmatch(CPU_TAG_PATTERN, tag):
            message = (
                f"{CPU_TAG_VARIABLE} is missing, floating or not a "
                "pinned CPU tag"
            )
            return CheckResult(Status.WARN, message, CPU_TAG_HINT)
        return CheckResult(Status.PASS, f"the CPU image tag is {tag}", None)
