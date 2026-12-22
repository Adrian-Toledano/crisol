"""Tests for `crisol model route`, the router dry run.

They write a models file in a temporary directory and read the bundled
eval suites from the checkout. Nothing calls a server or a model.

The file is ordered constants, functions, then tests.
"""

import subprocess
import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner

from crisol.config.settings import Settings
from crisol.entrypoints.cli import model_route as route_module
from crisol.entrypoints.cli.main import app

RUNNER = CliRunner()
ROOT = Path(__file__).resolve().parents[4]
BENCH_PROMPTS = ROOT / "config" / "bench" / "prompts.yaml"
SMALL = "small-model"
BIG = "big-model"
FENCE = "`" * 3
SUITE_TOTALS = {"ifeval": 97, "gsm8k": 50, "bfcl": 40}
MODELS = """\
models:
  - {alias: small-model, id: small-model, roles: [chat]}
  - {alias: big-model, id: big-model, roles: [chat]}
"""
ROUTING = """\
routing:
  default: small-model
  sticky: true
  rules:
    - when: {prompt_chars_over: 300}
      use: big-model
    - when: {code_fence: true}
      use: big-model
"""


def use_models(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, text: str
) -> None:
    """
    Point the command at a models file with `text` in it.

    :param pytest.MonkeyPatch monkeypatch: The fixture that undoes it.
    :param Path tmp_path: An empty directory.
    :param str text: The content of the models file.
    :returns: Nothing.
    :rtype: None
    """
    models = tmp_path / "models.yaml"
    models.write_text(text)
    settings = Settings(
        registry="yaml", models_file=models, bench_prompts=BENCH_PROMPTS
    )
    monkeypatch.setattr(route_module, "load_settings", lambda: settings)


def test_one_text_prints_the_model_and_the_reason(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    A text with a code fence goes to the big model.

    :param pytest.MonkeyPatch monkeypatch: The fixture that undoes it.
    :param Path tmp_path: An empty directory.
    :returns: Nothing. A pass means exit 0 and the two lines.
    :rtype: None
    """
    use_models(monkeypatch, tmp_path, MODELS + ROUTING)
    result = RUNNER.invoke(app, ["model", "route", f"{FENCE}x{FENCE}"])
    assert result.exit_code == 0
    assert result.stdout == ("model: big-model\nreason: rule 2: code fence\n")


def test_loaded_flag_shows_the_sticky_choice(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    With the small model loaded, a soft rule keeps it.

    :param pytest.MonkeyPatch monkeypatch: The fixture that undoes it.
    :param Path tmp_path: An empty directory.
    :returns: Nothing. A pass means the small model is kept, and the
        reason says why.
    :rtype: None
    """
    use_models(monkeypatch, tmp_path, MODELS + ROUTING)
    args = ["model", "route", f"{FENCE}x{FENCE}", "--loaded", SMALL]
    result = RUNNER.invoke(app, args)
    assert result.exit_code == 0
    assert result.stdout.startswith("model: small-model\n")
    assert "kept small-model" in result.stdout


def test_without_a_routing_block_it_says_so_and_fails(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    A models file without `routing:` is reported in one line.

    :param pytest.MonkeyPatch monkeypatch: The fixture that undoes it.
    :param Path tmp_path: An empty directory.
    :returns: Nothing. A pass means exit 1 and one plain line.
    :rtype: None
    """
    use_models(monkeypatch, tmp_path, MODELS)
    result = RUNNER.invoke(app, ["model", "route", "hello"])
    assert result.exit_code == 1
    assert result.stderr.strip().count("\n") == 0
    assert "no routing" in result.stderr


def test_an_invalid_routing_block_is_an_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    An unknown alias in the block stops the command with exit 1.

    :param pytest.MonkeyPatch monkeypatch: The fixture that undoes it.
    :param Path tmp_path: An empty directory.
    :returns: Nothing. A pass means exit 1 and the alias in the message.
    :rtype: None
    """
    bad = MODELS + "routing:\n  default: nope\n"
    use_models(monkeypatch, tmp_path, bad)
    result = RUNNER.invoke(app, ["model", "route", "hello"])
    assert result.exit_code == 1
    assert "nope" in result.stderr


def test_text_and_eval_together_or_neither_is_a_usage_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    The command takes one text or `--eval`, not both and not neither.

    :param pytest.MonkeyPatch monkeypatch: The fixture that undoes it.
    :param Path tmp_path: An empty directory.
    :returns: Nothing. A pass means exit 1 for each.
    :rtype: None
    """
    use_models(monkeypatch, tmp_path, MODELS + ROUTING)
    both = RUNNER.invoke(app, ["model", "route", "hi", "--eval"])
    neither = RUNNER.invoke(app, ["model", "route"])
    assert both.exit_code == 1
    assert neither.exit_code == 1


def test_eval_counts_every_bundled_question(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    Every suite is read and counted, and the total is 187.

    :param pytest.MonkeyPatch monkeypatch: The fixture that undoes it.
    :param Path tmp_path: An empty directory.
    :returns: Nothing. A pass means one heading per suite with its size,
        a total heading, and per-suite counts that add up to the size.
    :rtype: None
    """
    use_models(monkeypatch, tmp_path, MODELS + ROUTING)
    result = RUNNER.invoke(app, ["model", "route", "--eval"])
    assert result.exit_code == 0
    lines = result.stdout.splitlines()
    for suite, size in SUITE_TOTALS.items():
        assert f"{suite} ({size})" in lines
    assert "total (187)" in lines
    total = lines.index("total (187)")
    counts = [int(line.split()[-1]) for line in lines[total + 1 :]]
    assert sum(counts) == 187


def test_eval_uses_the_loaded_model_for_every_question(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    With a big model loaded, sticky routing keeps it on soft rules.

    :param pytest.MonkeyPatch monkeypatch: The fixture that undoes it.
    :param Path tmp_path: An empty directory.
    :returns: Nothing. A pass means the split printed with `--loaded` is
        not the split printed without it.
    :rtype: None
    """
    use_models(monkeypatch, tmp_path, MODELS + ROUTING)
    plain = RUNNER.invoke(app, ["model", "route", "--eval"])
    args = ["model", "route", "--eval", "--loaded", BIG]
    loaded = RUNNER.invoke(app, args)
    assert loaded.exit_code == 0
    assert loaded.stdout != plain.stdout


def test_eval_show_lists_each_question_with_its_model(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    `--show` adds one line per question before the counts.

    :param pytest.MonkeyPatch monkeypatch: The fixture that undoes it.
    :param Path tmp_path: An empty directory.
    :returns: Nothing. A pass means 187 `suite/id  model` lines.
    :rtype: None
    """
    use_models(monkeypatch, tmp_path, MODELS + ROUTING)
    result = RUNNER.invoke(app, ["model", "route", "--eval", "--show"])
    assert result.exit_code == 0
    shown = [
        line
        for line in result.stdout.splitlines()
        if line.split("  ")[-1] in {SMALL, BIG} and "/" in line
    ]
    assert len(shown) == 187


def test_eval_without_a_routing_block_fails(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    The eval form needs the block too.

    :param pytest.MonkeyPatch monkeypatch: The fixture that undoes it.
    :param Path tmp_path: An empty directory.
    :returns: Nothing. A pass means exit 1 and nothing on standard output.
    :rtype: None
    """
    use_models(monkeypatch, tmp_path, MODELS)
    result = RUNNER.invoke(app, ["model", "route", "--eval"])
    assert result.exit_code == 1
    assert result.stdout == ""


def test_eval_with_a_missing_items_file_is_an_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    A bench folder without the suites stops with exit 1.

    :param pytest.MonkeyPatch monkeypatch: The fixture that undoes it.
    :param Path tmp_path: An empty directory.
    :returns: Nothing. A pass means exit 1 and a message.
    :rtype: None
    """
    use_models(monkeypatch, tmp_path, MODELS + ROUTING)
    models = tmp_path / "models.yaml"
    empty = tmp_path / "bench" / "prompts.yaml"
    settings = Settings(
        registry="yaml", models_file=models, bench_prompts=empty
    )
    monkeypatch.setattr(route_module, "load_settings", lambda: settings)
    result = RUNNER.invoke(app, ["model", "route", "--eval"])
    assert result.exit_code == 1
    assert result.stderr.startswith("error:")


def test_show_without_eval_is_a_usage_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    `--show` only makes sense with `--eval`.

    :param pytest.MonkeyPatch monkeypatch: The fixture that undoes it.
    :param Path tmp_path: An empty directory.
    :returns: Nothing. A pass means exit 1 and the flag named.
    :rtype: None
    """
    use_models(monkeypatch, tmp_path, MODELS + ROUTING)
    result = RUNNER.invoke(app, ["model", "route", "hi", "--show"])
    assert result.exit_code == 1
    assert "--show" in result.stderr


def test_importing_the_model_cli_does_not_load_the_eval_loader() -> None:
    """
    Import the model CLI in a fresh interpreter and list loaded modules.

    :returns: ``None``; a pass means ``bench_eval`` and ``eval_items``
        are not imported, so ``crisol model list`` does not pay for the
        eval import chain.
    :rtype: None
    """
    eval_modules = (
        "crisol.entrypoints.cli.bench_eval",
        "crisol.entrypoints.cli.eval_items",
    )
    code = (
        "import sys\n"
        "import crisol.entrypoints.cli.model\n"
        f"print([name in sys.modules for name in {eval_modules!r}])\n"
    )
    result = subprocess.run(
        [sys.executable, "-I", "-c", code],
        capture_output=True,
        text=True,
        check=True,
        timeout=60,
    )
    assert result.stdout.strip() == "[False, False]"


def test_an_unknown_loaded_alias_is_an_error_naming_the_known_ones(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    `--loaded` must be a registered alias.

    :param pytest.MonkeyPatch monkeypatch: The fixture that undoes it.
    :param Path tmp_path: An empty directory.
    :returns: Nothing. A pass means exit 1 and one error line that names
        the bad alias and both known aliases.
    :rtype: None
    """
    use_models(monkeypatch, tmp_path, MODELS + ROUTING)
    args = ["model", "route", "hi", "--loaded", "nope"]
    result = RUNNER.invoke(app, args)
    assert result.exit_code == 1
    lines = result.stderr.strip().splitlines()
    assert len(lines) == 1
    assert "nope" in lines[0]
    assert SMALL in lines[0]
    assert BIG in lines[0]


def test_tools_flag_routes_the_text_as_a_request_with_tools(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    `--tools` makes a `has_tools` rule match one text.

    :param pytest.MonkeyPatch monkeypatch: The fixture that undoes it.
    :param Path tmp_path: An empty directory.
    :returns: ``None``; a pass means the big model with and the small
        model without the flag.
    :rtype: None
    """
    block = (
        "routing:\n  default: small-model\n  rules:\n"
        "    - {when: {has_tools: true}, use: big-model}\n"
    )
    use_models(monkeypatch, tmp_path, MODELS + block)
    plain = RUNNER.invoke(app, ["model", "route", "hi"])
    tools = RUNNER.invoke(app, ["model", "route", "hi", "--tools"])
    assert plain.stdout.startswith("model: small-model")
    assert tools.stdout == "model: big-model\nreason: rule 1: has tools\n"


def test_tools_flag_with_eval_is_a_usage_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    `--tools` describes one text; `--eval` reads tools from the items.

    :param pytest.MonkeyPatch monkeypatch: The fixture that undoes it.
    :param Path tmp_path: An empty directory.
    :returns: ``None``; a pass means exit 1 and a message naming `--tools`.
    :rtype: None
    """
    use_models(monkeypatch, tmp_path, MODELS + ROUTING)
    result = RUNNER.invoke(app, ["model", "route", "--eval", "--tools"])
    assert result.exit_code == 1
    assert "--tools" in result.output


def test_eval_routes_the_bfcl_questions_by_their_tools(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    A `has_tools` rule sends exactly the 40 BFCL questions to the big model.

    :param pytest.MonkeyPatch monkeypatch: The fixture that undoes it.
    :param Path tmp_path: An empty directory.
    :returns: ``None``; a pass means the bfcl suite counts 40 for the big
        model and the other suites count 0.
    :rtype: None
    """
    block = (
        "routing:\n  default: small-model\n  rules:\n"
        "    - {when: {has_tools: true}, use: big-model}\n"
    )
    use_models(monkeypatch, tmp_path, MODELS + block)
    result = RUNNER.invoke(app, ["model", "route", "--eval"])
    lines = result.stdout.splitlines()
    start = lines.index("bfcl (40)")
    assert lines[start + 1 :][:2] == ["  small-model  0", "  big-model  40"]
    assert lines[lines.index("total (187)") + 2].split()[-1] == "40"
