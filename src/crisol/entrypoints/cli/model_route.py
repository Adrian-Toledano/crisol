"""`crisol model route`: show which model the routing rules would pick.

It is a dry run: no request, no server, no GPU. It reads the `routing:`
block of the models file and routes one text, or every question of the
three bundled eval suites (ADR-0038).

The file is ordered constants, then functions.
"""

from typing import Annotated

import typer

from crisol.application.model_route import (
    render_decision,
    render_split,
    route_items,
)
from crisol.application.model_router import choose_model
from crisol.bootstrap.models import build_route_policy
from crisol.bootstrap.ports import build_registry
from crisol.config.settings import Settings, load_settings
from crisol.domain.chat import Message, Role
from crisol.domain.errors import ConfigError
from crisol.domain.routing import RoutePolicy
from crisol.entrypoints.cli.common import (
    SuiteChoice,
    exit_with_error,
    require_route_policy,
)
from crisol.entrypoints.cli.completion import complete_model


def route_command(
    text: Annotated[
        str | None,
        typer.Argument(help="The text to route. Leave out with --eval."),
    ] = None,
    eval_questions: Annotated[
        bool,
        typer.Option(
            "--eval",
            help="Route every question of the bundled eval suites and "
            "print how many go to each model.",
        ),
    ] = False,
    show: Annotated[
        bool,
        typer.Option(
            "--show", help="With --eval, also list each question's model."
        ),
    ] = False,
    tools: Annotated[
        bool,
        typer.Option(
            "--tools",
            help="Route the text as a request that carries tools. "
            "With --eval the tools come from the questions.",
        ),
    ] = False,
    loaded: Annotated[
        str | None,
        typer.Option(
            "--loaded",
            help="Pretend this alias is loaded, to see the sticky choice. "
            "Default: no model is loaded.",
            autocompletion=complete_model,
        ),
    ] = None,
) -> None:
    """
    Show which model the routing rules pick, without sending anything.

    :param str | None text: The text to route, or None with `--eval`.
    :param bool eval_questions: Route the 187 bundled eval questions.
    :param bool show: With `--eval`, list every question and its model.
    :param bool tools: Route the text as a request with tools.
    :param str | None loaded: The model assumed loaded, or None.
    :returns: Nothing. Prints the decision, or the split per suite and in
        total; on a problem writes a message to standard error and exits
        with code 1.
    :rtype: None
    :raises typer.Exit: With code 1 when the call gives both or neither of
        a text and `--eval`, `--show` is given without `--eval`, `--tools`
        is given with `--eval`, the
        settings, the models file or an eval file are invalid, the file
        has no `routing:` block, or `--loaded` is not a registered alias.
    """
    check_form(text, eval_questions, show, tools)
    try:
        settings = load_settings()
        policy = require_route_policy(
            build_route_policy(settings),
            settings,
            "no routing: block in {models_file}, nothing to route",
        )
        check_loaded(settings, loaded)
        print_route(settings, policy, text, (show, tools), loaded)
    except (ConfigError, OSError) as error:
        exit_with_error(str(error))


def check_form(
    text: str | None, eval_questions: bool, show: bool, tools: bool
) -> None:
    """
    Check that the call asks for one thing.

    :param str | None text: The text argument.
    :param bool eval_questions: Whether `--eval` is set.
    :param bool show: Whether `--show` is set.
    :param bool tools: Whether `--tools` is set.
    :returns: Nothing.
    :rtype: None
    :raises typer.Exit: With code 1 for a bad combination.
    """
    if (text is not None) == eval_questions:
        exit_with_error("give one text or --eval, not both and not neither")
    if show and not eval_questions:
        exit_with_error("--show only works with --eval")
    if tools and eval_questions:
        exit_with_error("--tools only works with one text, not --eval")


def check_loaded(settings: Settings, loaded: str | None) -> None:
    """
    Check that `--loaded` names a registered alias.

    :param Settings settings: Supplies the registry.
    :param str | None loaded: The alias given, or None.
    :returns: Nothing.
    :rtype: None
    :raises ConfigError: If the alias is not registered; the message
        lists the known aliases.
    """
    if loaded is None:
        return
    aliases = [spec.alias for spec in build_registry(settings).list()]
    if loaded not in aliases:
        raise ConfigError(
            f"unknown model '{loaded}' for --loaded; "
            f"known aliases: {', '.join(aliases)}"
        )


def print_route(
    settings: Settings,
    policy: RoutePolicy,
    text: str | None,
    flags: tuple[bool, bool],
    loaded: str | None,
) -> None:
    """
    Print the decision for the text, or the split of the eval questions.

    :param Settings settings: Supplies the eval files.
    :param RoutePolicy policy: The routing policy.
    :param str | None text: The text, or None to route the eval questions.
    :param tuple[bool, bool] flags: `--show` (list each eval question)
        and `--tools` (the text carries tools).
    :param str | None loaded: The model assumed loaded, or None.
    :returns: Nothing. Prints the result.
    :rtype: None
    :raises ConfigError: If an eval items file is invalid.
    :raises OSError: If an eval items file cannot be read.
    """
    show, tools = flags
    if text is not None:
        messages = (Message(Role.USER, text),)
        decision = choose_model(policy, messages, loaded, has_tools=tools)
        typer.echo(render_decision(decision))
        return
    from crisol.entrypoints.cli.eval_items import load_items

    items = load_items(settings, tuple(SuiteChoice), None)
    routed = route_items(policy, items, loaded)
    typer.echo(render_split(policy, routed, show))
