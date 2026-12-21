"""A tune tool bundle in which every tool refuses to run.

Tests replace the tools they need. The file is ordered constants, then
functions.
"""

from collections.abc import Callable
from typing import NoReturn

from crisol.application.tuning.tools import TuneError, TuneTools


def unavailable_tools() -> TuneTools:
    """
    Build a bundle in which every tool refuses to run.

    :returns: A bundle whose callables raise `TuneError` naming the tool.
        Tests and the first wiring replace the tools they need.
    :rtype: TuneTools
    """
    return TuneTools(
        plan=refuse("plan"),
        estimate_run=refuse("estimate_run"),
        run_block=refuse("run_block"),
        estimate_noise=refuse("estimate_noise"),
        run_noise=refuse("run_noise"),
        report=refuse("report"),
        choose=refuse("choose"),
        estimate_confirm=refuse("estimate_confirm"),
        confirm=refuse("confirm"),
        apply_preview=refuse("apply_preview"),
        apply=refuse("apply"),
    )


def refuse(name: str) -> Callable[..., NoReturn]:
    """
    Build a tool that always fails.

    :param str name: The tool name for the message.
    :returns: A callable that raises `TuneError`.
    :rtype: Callable[..., NoReturn]
    """

    def tool(*args: object) -> NoReturn:
        """
        Fail because the tool is not wired.

        :param object args: Ignored.
        :returns: Never returns.
        :rtype: NoReturn
        :raises TuneError: Always.
        """
        del args
        raise TuneError(f"{name} is not available in this build")

    return tool
