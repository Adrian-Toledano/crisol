"""Doctor checks about the inference server (plan section 7).

Each check gets only the ports it needs.
"""

from crisol.application.doctor.check import CheckResult, Status
from crisol.domain.errors import ModelNotFound, ProviderError
from crisol.domain.ports import ModelRegistry, ModelRuntime

START_HINT = "docker compose -f deploy/runtime/compose.yaml up -d"


class ServerReachableCheck:
    """
    Tells whether the inference server answers.

    :ivar str name: The label of the check.
    """

    name = "Server reachable"

    def __init__(self, runtime: ModelRuntime) -> None:
        """
        Build the check.

        :param ModelRuntime runtime: The engine to ping.
        :returns: Nothing.
        :rtype: None
        """
        self._runtime = runtime

    def run(self) -> CheckResult:
        """
        Ping the server.

        :returns: PASS when it answers, FAIL with the start command if not.
        :rtype: CheckResult
        """
        if self._runtime.is_reachable():
            return CheckResult(Status.PASS, "the server answers", None)
        return CheckResult(Status.FAIL, "the server is down", START_HINT)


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
    ) -> None:
        """
        Build the check.

        :param ModelRuntime runtime: The engine that lists its models.
        :param ModelRegistry registry: Resolves the alias to a runtime id.
        :param str default_alias: The configured default model alias.
        :returns: Nothing.
        :rtype: None
        """
        self._runtime = runtime
        self._registry = registry
        self._alias = default_alias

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
            return CheckResult(Status.FAIL, message, START_HINT)
        if runtime_id in served:
            return CheckResult(Status.PASS, f"'{runtime_id}' is served", None)
        return CheckResult(
            Status.FAIL,
            f"'{runtime_id}' is not listed by the server",
            "Add it to llama-swap.yaml",
        )
