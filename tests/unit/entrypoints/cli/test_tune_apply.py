"""Tests for `crisol tune apply`.

They drive the command function with a hand-made `TuneTools`.

The file is ordered constants, classes, functions, then tests.
"""

from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import pytest
import typer

from crisol.application.tuning.tools import (
    ApplyPreview,
    ApplyResult,
    TuneError,
    TuneTools,
)
from crisol.domain.tuning import RunSetting
from crisol.entrypoints.cli.tune_apply import apply_command
from tests.unit.application.tuning.tool_support import unavailable_tools

FILE = Path("experiment.yaml")
CSV = Path("results/applied.csv")
PREVIEW = ApplyPreview(
    "qwen3-1.7b-q8_0:fast",
    RunSetting(("--cache-type-k q8_0",), 4096),
    ("experiment file hash abc123", "guard coding: 40 items"),
)


class FakeApply:
    """
    An apply tool pair that records its calls.

    :ivar list[tuple[Path, str]] writes: The (path, name) pairs written.
    :ivar TuneError | None preview_error: Raised by the preview, if set.
    :ivar TuneError | None write_error: Raised by the write, if set.
    """

    def __init__(
        self,
        preview_error: TuneError | None = None,
        write_error: TuneError | None = None,
    ) -> None:
        """
        Store the failures to raise.

        :param TuneError | None preview_error: For the preview.
        :param TuneError | None write_error: For the write.
        """
        self.writes: list[tuple[Path, str]] = []
        self.preview_error = preview_error
        self.write_error = write_error

    def preview(self, _path: Path, _name: str) -> ApplyPreview:
        """
        Return the preview or raise.

        :param Path _path: The experiment file.
        :param str _name: The preset name.
        :returns: The fixed preview.
        :rtype: ApplyPreview
        :raises TuneError: When configured.
        """
        if self.preview_error is not None:
            raise self.preview_error
        return PREVIEW

    def write(self, path: Path, name: str) -> ApplyResult:
        """
        Record the write or raise.

        :param Path path: The experiment file.
        :param str name: The preset name.
        :returns: The fixed result.
        :rtype: ApplyResult
        :raises TuneError: When configured.
        """
        self.writes.append((path, name))
        if self.write_error is not None:
            raise self.write_error
        return ApplyResult(PREVIEW.preset_id, CSV)


def make_tools(fake: FakeApply) -> TuneTools:
    """
    Build a bundle with only the apply tools.

    :param FakeApply fake: The apply tools.
    :returns: The bundle.
    :rtype: TuneTools
    """
    return replace(
        unavailable_tools(), apply_preview=fake.preview, apply=fake.write
    )


def answer(value: bool, questions: list[str]) -> Callable[[str], bool]:
    """
    Build an ask function that records the question.

    :param bool value: The answer to give.
    :param list[str] questions: Where the questions are recorded.
    :returns: The ask function.
    :rtype: Callable[[str], bool]
    """

    def ask(question: str) -> bool:
        """
        Record the question and answer.

        :param str question: The question.
        :returns: The fixed answer.
        :rtype: bool
        """
        questions.append(question)
        return value

    return ask


def test_shows_evidence_asks_then_writes(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """
    It previews the preset and evidence, asks, then writes.

    :param pytest.CaptureFixture[str] capsys: Captured output.
    :returns: None. A pass means id, flags, context and evidence are
        printed, one question was asked and the write happened once.
    :rtype: None
    """
    fake = FakeApply()
    questions: list[str] = []
    apply_command(
        make_tools(fake),
        FILE,
        "fast",
        False,
        answer(True, questions),
        lambda: True,
    )
    out = capsys.readouterr().out
    assert "qwen3-1.7b-q8_0:fast" in out
    assert "--cache-type-k q8_0" in out
    assert "4096" in out
    assert "file hash abc123" in out
    assert len(questions) == 1
    assert fake.writes == [(FILE, "fast")]
    assert "crisol model apply" in out


def test_declining_writes_nothing(capsys: pytest.CaptureFixture[str]) -> None:
    """
    Answering no writes nothing.

    :param pytest.CaptureFixture[str] capsys: Captured output.
    :returns: None. A pass means no write and "nothing was written".
    :rtype: None
    """
    fake = FakeApply()
    apply_command(
        make_tools(fake),
        FILE,
        "fast",
        False,
        answer(False, []),
        lambda: True,
    )
    assert fake.writes == []
    assert "nothing was written" in capsys.readouterr().out


def test_yes_skips_the_question() -> None:
    """
    `--yes` writes without asking, even without a terminal.

    :returns: None. A pass means no question and one write.
    :rtype: None
    """
    fake = FakeApply()
    questions: list[str] = []
    apply_command(
        make_tools(fake),
        FILE,
        "fast",
        True,
        answer(False, questions),
        lambda: False,
    )
    assert questions == []
    assert len(fake.writes) == 1


def test_refuses_without_terminal_unless_yes(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """
    Without a terminal and without `--yes` it refuses and writes nothing.

    :param pytest.CaptureFixture[str] capsys: Captured output.
    :returns: None. A pass means code 1, a message naming `--yes`, no
        write.
    :rtype: None
    """
    fake = FakeApply()
    with pytest.raises(typer.Exit) as raised:
        apply_command(
            make_tools(fake),
            FILE,
            "fast",
            False,
            answer(True, []),
            lambda: False,
        )
    assert raised.value.exit_code == 1
    assert "--yes" in capsys.readouterr().err
    assert fake.writes == []


def test_refuses_without_passing_confirmation(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """
    A refused preview stops before asking, even with `--yes`.

    :param pytest.CaptureFixture[str] capsys: Captured output.
    :returns: None. A pass means code 1, the reason on stderr, no question
        and no write.
    :rtype: None
    """
    fake = FakeApply(preview_error=TuneError("the confirmation did not pass"))
    questions: list[str] = []
    with pytest.raises(typer.Exit) as raised:
        apply_command(
            make_tools(fake),
            FILE,
            "fast",
            True,
            answer(True, questions),
            lambda: True,
        )
    assert raised.value.exit_code == 1
    assert "the confirmation did not pass" in capsys.readouterr().err
    assert questions == []
    assert fake.writes == []


def test_existing_preset_is_reported(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """
    A write refused because the preset exists is shown, exit code 1.

    :param pytest.CaptureFixture[str] capsys: Captured output.
    :returns: None. A pass means the tool's message is on stderr, code 1.
    :rtype: None
    """
    fake = FakeApply(write_error=TuneError("the preset already exists"))
    with pytest.raises(typer.Exit) as raised:
        apply_command(
            make_tools(fake),
            FILE,
            "fast",
            True,
            answer(True, []),
            lambda: False,
        )
    assert raised.value.exit_code == 1
    assert "the preset already exists" in capsys.readouterr().err


def test_evidence_is_listed_before_the_question(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """
    The whole evidence is on screen when the question is asked.

    :param pytest.CaptureFixture[str] capsys: Captured output.
    :returns: None. A pass means both evidence lines were printed before
        the question was asked, and the csv line is printed after the
        write.
    :rtype: None
    """
    seen: list[str] = []

    def ask(question: str) -> bool:
        del question
        seen.append(capsys.readouterr().out)
        return True

    apply_command(
        make_tools(FakeApply()), FILE, "fast", False, ask, lambda: True
    )
    before = seen[0]
    assert "evidence:\n  experiment file hash abc123\n" in before
    assert "  guard coding: 40 items\n" in before
    after = capsys.readouterr().out
    assert "evidence recorded in results/applied.csv\n" in after
