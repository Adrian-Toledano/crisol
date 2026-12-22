"""Reader of the optional `routing:` block of `config/models.yaml`
(Phase 12, ADR-0038).

The block holds `default` (a registered alias), optionally `sticky` (a
bool) and `rules`, a list of `{when, use, hard}`. `when` takes any of
`prompt_chars_over`, `prompt_chars_under` (integers), `code_fence` (a
bool), `prompt_contains` (a non-empty list of non-blank phrases) and
`has_tools` (a bool). Every alias must be registered, and none may be
`auto`. An absent block means no policy.

The file is ordered constants, then functions.
"""

from pathlib import Path
from typing import Any

from crisol.domain.errors import ConfigError
from crisol.domain.routing import RoutePolicy, RouteRule
from crisol.infrastructure.registry.fields import check_keys, parse_int
from crisol.infrastructure.registry.yaml_registry import (
    build_specs,
    read_document,
)

BLOCK_KEYS = frozenset({"default", "sticky", "rules"})
RULE_KEYS = frozenset({"when", "use", "hard"})
WHEN_KEYS = frozenset(
    {
        "prompt_chars_over",
        "prompt_chars_under",
        "code_fence",
        "prompt_contains",
        "has_tools",
    }
)


def read_route_policy(path: Path) -> RoutePolicy | None:
    """
    Read the routing policy from the models file.

    :param Path path: The models file.
    :returns: The policy, or None when the file has no `routing:` block.
    :rtype: RoutePolicy | None
    :raises ConfigError: If the file is invalid, or the block has an
        unknown key, a wrong type, a rule without conditions, `auto` as an
        alias, or an alias that is not registered.
    """
    document = read_document(path)
    raw = document.get("routing")
    if raw is None:
        return None
    where = f"{path}: routing"
    aliases = frozenset(spec.alias for spec in build_specs(path, document))
    policy = build_policy(where, raw)
    check_registered(where, policy, aliases)
    return policy


def build_policy(where: str, raw: Any) -> RoutePolicy:
    """
    Build the policy from the raw block, before checking the aliases.

    :param str where: The file and block, for messages.
    :param Any raw: The value of `routing`.
    :returns: The policy.
    :rtype: RoutePolicy
    :raises ConfigError: If the block is malformed or the domain rejects it.
    """
    if not isinstance(raw, dict):
        raise ConfigError(f"{where} must be a mapping")
    check_keys(where, raw, BLOCK_KEYS)
    default = raw.get("default")
    if not isinstance(default, str):
        raise ConfigError(f"{where}: default must be text")
    rules = parse_rules(where, raw.get("rules"))
    sticky = parse_flag(where, "sticky", raw.get("sticky"))
    try:
        return RoutePolicy(default, sticky, rules)
    except ValueError as error:
        raise ConfigError(f"{where}: {error}") from error


def parse_rules(where: str, raw: Any) -> tuple[RouteRule, ...]:
    """
    Build the rules, in order.

    :param str where: The file and block, for messages.
    :param Any raw: The value of `rules`, or None when absent.
    :returns: The rules.
    :rtype: tuple[RouteRule, ...]
    :raises ConfigError: If it is not a list or a rule is invalid.
    """
    if raw is None:
        return ()
    if not isinstance(raw, list):
        raise ConfigError(f"{where}: rules must be a list")
    return tuple(
        parse_rule(f"{where} rule {position}", item)
        for position, item in enumerate(raw, start=1)
    )


def parse_rule(where: str, raw: Any) -> RouteRule:
    """
    Build one rule.

    :param str where: The file, block and rule position, for messages.
    :param Any raw: One item of `rules`.
    :returns: The rule.
    :rtype: RouteRule
    :raises ConfigError: If it is malformed or has no condition.
    """
    if not isinstance(raw, dict):
        raise ConfigError(f"{where} must be a mapping")
    check_keys(where, raw, RULE_KEYS)
    when = raw.get("when") or {}
    if not isinstance(when, dict):
        raise ConfigError(f"{where}: when must be a mapping")
    check_keys(where, when, WHEN_KEYS)
    use = raw.get("use")
    if not isinstance(use, str):
        raise ConfigError(f"{where}: use must be text")
    try:
        return RouteRule(
            parse_int(
                where, "prompt_chars_over", when.get("prompt_chars_over")
            ),
            parse_int(
                where, "prompt_chars_under", when.get("prompt_chars_under")
            ),
            parse_optional_flag(where, "code_fence", when.get("code_fence")),
            use,
            hard=parse_flag(where, "hard", raw.get("hard")),
            prompt_contains=parse_phrases(where, when.get("prompt_contains")),
            has_tools=parse_optional_flag(
                where, "has_tools", when.get("has_tools")
            ),
        )
    except ValueError as error:
        raise ConfigError(f"{where}: {error}") from error


def parse_phrases(where: str, raw: Any) -> tuple[str, ...] | None:
    """
    Check the optional list of phrases of `prompt_contains`.

    :param str where: The file and place, for messages.
    :param Any raw: The value, or None when absent.
    :returns: The phrases in order, or None when absent.
    :rtype: tuple[str, ...] | None
    :raises ConfigError: If it is present and not a list of text.
    """
    if raw is None:
        return None
    if not isinstance(raw, list) or not all(isinstance(p, str) for p in raw):
        raise ConfigError(f"{where}: prompt_contains must be a list of text")
    return tuple(raw)


def parse_flag(where: str, name: str, raw: Any) -> bool:
    """
    Check an optional true/false value that defaults to False.

    :param str where: The file and place, for messages.
    :param str name: The key, for messages.
    :param Any raw: The value, or None when absent.
    :returns: The value, False when absent.
    :rtype: bool
    :raises ConfigError: If it is present and not a bool.
    """
    return bool(parse_optional_flag(where, name, raw))


def parse_optional_flag(where: str, name: str, raw: Any) -> bool | None:
    """
    Check an optional true/false value.

    :param str where: The file and place, for messages.
    :param str name: The key, for messages.
    :param Any raw: The value, or None when absent.
    :returns: The value, or None when absent.
    :rtype: bool | None
    :raises ConfigError: If it is present and not a bool.
    """
    if raw is None:
        return None
    if not isinstance(raw, bool):
        raise ConfigError(f"{where}: {name} must be true or false")
    return raw


def check_registered(
    where: str, policy: RoutePolicy, aliases: frozenset[str]
) -> None:
    """
    Check that the default and every `use` is a registered alias.

    :param str where: The file and block, for messages.
    :param RoutePolicy policy: The policy to check.
    :param frozenset[str] aliases: The registered aliases.
    :returns: Nothing.
    :rtype: None
    :raises ConfigError: At the first alias that is not registered.
    """
    named = (
        ("default", policy.default),
        *(("use", rule.use) for rule in policy.rules),
    )
    for name, alias in named:
        if alias not in aliases:
            raise ConfigError(
                f"{where}: {name} '{alias}' is not a registered model alias"
            )
