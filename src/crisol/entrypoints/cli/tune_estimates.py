"""The estimate lines printed after `crisol tune run`.

After a block, the command asks the report tool for the analysis of the
runs recorded so far and prints one plain line per response: the main
effects (the numbers `tune report` shows) and the effect bar. Nothing is
computed here; when the analysis cannot be made yet, one line says why.

The file is ordered constants, then functions.
"""

from pathlib import Path

from crisol.application.tuning.tools import (
    ResponseAnalysis,
    TuneError,
    TuneTools,
)
from crisol.entrypoints.cli.tune_report import HIDDEN_TERMS, INTERACTION_MARK


def estimate_lines(tools: TuneTools, path: Path) -> list[str]:
    """
    Write the estimates of the runs recorded so far.

    :param TuneTools tools: The tune tools.
    :param Path path: The experiment file.
    :returns: One line per analysed response, or one line saying the
        estimates are not available yet.
    :rtype: list[str]
    """
    try:
        report = tools.report(path)
    except (TuneError, OSError) as error:
        return [f"estimates not available yet: {error}"]
    return [estimate_line(item) for item in report.analyses]


def estimate_line(item: ResponseAnalysis) -> str:
    """
    Describe the estimates of one response on one line.

    :param ResponseAnalysis item: The analysis.
    :returns: Text such as "estimate gen_tps: flash_attn +3.20; effect bar
        1.25 (8 runs)"; an effect is twice its coefficient.
    :rtype: str
    """
    model = item.model
    effects = ", ".join(
        f"{c.term} {c.estimate * 2:+.2f}"
        for c in model.coefficients
        if c.term not in HIDDEN_TERMS and INTERACTION_MARK not in c.term
    )
    effects = effects or "no main effects"
    return (
        f"estimate {model.response}: {effects}; "
        f"{bar_text(model.effect_bar)} ({model.run_count} runs)"
    )


def bar_text(effect_bar: float | None) -> str:
    """
    Write the effect bar.

    :param float | None effect_bar: The bar, or None without repeats.
    :returns: `effect bar N`, or that it is unknown.
    :rtype: str
    """
    if effect_bar is None:
        return "effect bar unknown, no repeated runs"
    return f"effect bar {effect_bar:g}"
