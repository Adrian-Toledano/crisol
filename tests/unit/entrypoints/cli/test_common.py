"""Tests for the pieces the CLI commands share.

The file is ordered constants, then tests.
"""

from pathlib import Path

import pytest
import typer

from crisol.config.settings import Settings
from crisol.domain.errors import ConfigError
from crisol.entrypoints.cli.common import (
    ProviderChoice,
    apply_provider,
    docstring_summary,
    exit_with_error,
    require_route_policy,
    summarize_help,
)


def test_no_override_returns_the_same_settings() -> None:
    """
    Without a provider choice the settings object is returned untouched.

    :returns: Nothing. Passes when the result is the very same object, so a
        configured provider is kept.
    :rtype: None
    """
    settings = Settings(provider="openai_compat")
    assert apply_provider(settings, None) is settings


@pytest.mark.parametrize("choice", list(ProviderChoice))
def test_override_replaces_only_the_provider(choice: ProviderChoice) -> None:
    """
    A provider choice changes the provider and nothing else.

    :param ProviderChoice choice: One value, from the parametrize table.
    :returns: Nothing. Passes when the copy has the choice, the original is
        unchanged and another field is kept.
    :rtype: None
    """
    settings = Settings(provider="fake", default_model="my-alias")
    result = apply_provider(settings, choice)
    assert result.provider == choice.value
    assert result.default_model == "my-alias"
    assert settings.provider == "fake"


def test_exit_with_error_prints_on_stderr_and_exits_1(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """
    The message goes to standard error with an "error: " prefix.

    :param pytest.CaptureFixture[str] capsys: The pytest fixture.
    :returns: Nothing. Passes when Exit has code 1, stderr has the prefixed
        message and stdout is empty.
    :rtype: None
    """
    with pytest.raises(typer.Exit) as caught:
        exit_with_error("it broke")
    captured = capsys.readouterr()
    assert caught.value.exit_code == 1
    assert captured.err == "error: it broke\n"
    assert captured.out == ""


def test_docstring_summary_keeps_only_the_first_paragraph() -> None:
    """
    The summary joins the first paragraph and drops the field list.

    :returns: Nothing. Passes when the two summary lines are joined and
        the later paragraph is absent.
    :rtype: None
    """

    def sample() -> None:
        """
        First line
        second line.

        :returns: Nothing.
        """

    assert docstring_summary(sample) == "First line second line."


def test_a_missing_policy_names_the_models_file() -> None:
    """
    The `{models_file}` placeholder is replaced by the real path.

    :returns: Nothing. Passes when ConfigError carries the path of the
        models file and not the literal placeholder.
    :rtype: None
    """
    settings = Settings(models_file=Path("/srv/crisol/models.yaml"))
    with pytest.raises(ConfigError) as caught:
        require_route_policy(None, settings, "no rules in {models_file}")
    assert str(caught.value) == "no rules in /srv/crisol/models.yaml"
    assert "{models_file}" not in str(caught.value)


def test_summarize_help_sets_only_missing_help_in_app_and_sub_apps() -> None:
    """
    Commands without `help=` get their docstring summary, in sub-apps too;
    an explicit help text is kept.

    :returns: None; a pass means the two summaries and the explicit text.
    :rtype: None
    """
    app = typer.Typer()
    sub = typer.Typer()

    @app.command()
    def top() -> None:
        """
        Top summary.

        :returns: Nothing.
        :rtype: None
        """

    @app.command(help="kept")
    def explicit() -> None:
        """
        Not used.
        """

    @sub.command()
    def inner() -> None:
        """
        Inner summary.
        """

    app.add_typer(sub, name="sub")
    summarize_help(app)
    helps = [command.help for command in app.registered_commands]
    assert helps == ["Top summary.", "kept"]
    (group,) = app.registered_groups
    assert group.typer_instance is sub
    assert sub.registered_commands[0].help == "Inner summary."
