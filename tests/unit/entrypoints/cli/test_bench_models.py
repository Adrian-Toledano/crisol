"""Tests for the notices of `crisol bench` in `bench_models`.

They call the functions with a console that writes into memory, and read
standard error through `capsys`.

The file is ordered constants, then tests.
"""

from io import StringIO

import pytest
from rich.console import Console

from crisol.config.settings import Settings
from crisol.entrypoints.cli.bench_models import (
    announce,
    warn_if_runtime_is_fake,
)

FAKE_RUNTIME_WARNING = (
    "warning: the provider is real but the runtime is fake, so the "
    "fingerprint is 'unknown', VRAM is not measured and models are "
    "not unloaded. Set `runtime: llamaswap` and `hardware: "
    "nvidia-smi` for a real run.\n"
)


def test_announce_prints_the_position_verbatim_without_colour() -> None:
    """
    :returns: Nothing. Passes when a markup-like id is kept as written and
        the numbers carry no colour code on a colour terminal.
    :rtype: None
    """
    buffer = StringIO()
    console = Console(
        file=buffer, force_terminal=True, color_system="standard", width=200
    )
    announce(console, "[red]id-a", 2, 3)
    assert buffer.getvalue() == "[red]id-a (2 of 3)\n"


def test_announce_is_silent_for_a_single_model() -> None:
    """
    :returns: Nothing. Passes when nothing is printed for one model.
    :rtype: None
    """
    buffer = StringIO()
    announce(Console(file=buffer), "id-a", 1, 1)
    assert buffer.getvalue() == ""


def test_the_fake_runtime_warning_has_its_exact_text(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """
    :param pytest.CaptureFixture[str] capsys: The pytest fixture.
    :returns: Nothing. Passes when standard error holds the whole warning
        and standard output nothing.
    :rtype: None
    """
    settings = Settings(provider="openai_compat", runtime="fake")
    warn_if_runtime_is_fake(settings)
    captured = capsys.readouterr()
    assert captured.err == FAKE_RUNTIME_WARNING
    assert captured.out == ""
