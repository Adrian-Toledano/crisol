"""Tests for the reader of the optional `routing:` block (ADR-0038).

Each test writes a small models file under `tmp_path`.

The file is ordered constants, functions, then tests.
"""

from pathlib import Path

import pytest

from crisol.domain.errors import ConfigError
from crisol.domain.routing import RoutePolicy, RouteRule
from crisol.infrastructure.registry.routing_reader import read_route_policy
from crisol.infrastructure.registry.yaml_registry import YamlModelRegistry

MODELS = """\
models:
  - {alias: small, id: id-small, roles: [chat]}
  - {alias: big, id: id-big, roles: [chat]}
"""
FULL_ROUTING = """\
routing:
  default: small
  sticky: true
  rules:
    - when: {prompt_chars_over: 6000}
      use: big
      hard: true
    - when: {code_fence: true}
      use: big
    - when: {prompt_chars_under: 400}
      use: small
"""


BAD_BLOCKS = {
    "block not a mapping": ("routing: [a]\n", "routing must be a mapping"),
    "missing default": (
        "routing:\n  sticky: true\n",
        "default must be text",
    ),
    "unknown block key": (
        "routing:\n  default: small\n  color: red\n",
        "unknown key 'color'",
    ),
    "sticky not a bool": (
        "routing:\n  default: small\n  sticky: 1\n",
        "sticky must be true or false",
    ),
    "rules not a list": (
        "routing:\n  default: small\n  rules: x\n",
        "rules must be a list",
    ),
    "rule not a mapping": (
        "routing:\n  default: small\n  rules: [x]\n",
        "rule 1 must be a mapping",
    ),
    "unknown rule key": (
        "routing:\n  default: small\n  rules:\n"
        "    - {when: {code_fence: true}, use: big, why: x}\n",
        "unknown key 'why'",
    ),
    "unknown condition": (
        "routing:\n  default: small\n  rules:\n"
        "    - {when: {words_over: 3}, use: big}\n",
        "unknown key 'words_over'",
    ),
    "threshold not an int": (
        "routing:\n  default: small\n  rules:\n"
        "    - {when: {prompt_chars_over: many}, use: big}\n",
        "prompt_chars_over must be int",
    ),
    "when not a mapping": (
        "routing:\n  default: small\n  rules:\n    - {when: [a], use: big}\n",
        "routing rule 1: when must be a mapping",
    ),
    "under not an int": (
        "routing:\n  default: small\n  rules:\n"
        "    - {when: {prompt_chars_under: few}, use: big}\n",
        "routing rule 1: prompt_chars_under must be int",
    ),
    "over not positive": (
        "routing:\n  default: small\n  rules:\n"
        "    - {when: {prompt_chars_over: -5}, use: big}\n",
        "routing rule 1: prompt_chars_over must be positive",
    ),
    "under not positive": (
        "routing:\n  default: small\n  rules:\n"
        "    - {when: {prompt_chars_under: 0}, use: big}\n",
        "routing rule 1: prompt_chars_under must be positive",
    ),
    "code_fence not a bool": (
        "routing:\n  default: small\n  rules:\n"
        "    - {when: {code_fence: 1}, use: big}\n",
        "code_fence must be true or false",
    ),
    "hard not a bool": (
        "routing:\n  default: small\n  rules:\n"
        "    - {when: {code_fence: true}, use: big, hard: 1}\n",
        "hard must be true or false",
    ),
    "phrases not a list": (
        "routing:\n  default: small\n  rules:\n"
        "    - {when: {prompt_contains: exactly}, use: big}\n",
        "prompt_contains must be a list of text",
    ),
    "phrase not text": (
        "routing:\n  default: small\n  rules:\n"
        "    - {when: {prompt_contains: [3]}, use: big}\n",
        "prompt_contains must be a list of text",
    ),
    "phrases empty": (
        "routing:\n  default: small\n  rules:\n"
        "    - {when: {prompt_contains: []}, use: big}\n",
        "routing rule 1: prompt_contains must list at least one phrase",
    ),
    "phrase blank": (
        "routing:\n  default: small\n  rules:\n"
        "    - {when: {prompt_contains: ['a', ' ']}, use: big}\n",
        "routing rule 1: prompt_contains must not hold a blank phrase",
    ),
    "has_tools not a bool": (
        "routing:\n  default: small\n  rules:\n"
        "    - {when: {has_tools: yes please}, use: big}\n",
        "has_tools must be true or false",
    ),
    "use missing": (
        "routing:\n  default: small\n  rules:\n"
        "    - {when: {code_fence: true}}\n",
        "use must be text",
    ),
    "rule without conditions": (
        "routing:\n  default: small\n  rules:\n    - {when: {}, use: big}\n",
        "rule 1: a rule must set at least one condition",
    ),
    "rule without when": (
        "routing:\n  default: small\n  rules:\n    - {use: big}\n",
        "rule 1: a rule must set at least one condition",
    ),
    "range that can never match": (
        "routing:\n  default: small\n  rules:\n"
        "    - {when: {prompt_chars_over: 500, prompt_chars_under: 100},"
        " use: big}\n",
        "routing rule 1: prompt_chars_over (500) must be below "
        "prompt_chars_under (100)",
    ),
    "default not registered": (
        "routing:\n  default: nope\n",
        "default 'nope' is not a registered model alias",
    ),
    "use not registered": (
        "routing:\n  default: small\n  rules:\n"
        "    - {when: {code_fence: true}, use: nope}\n",
        "use 'nope' is not a registered model alias",
    ),
    "auto as default": (
        "routing:\n  default: auto\n",
        "default must not be 'auto'",
    ),
    "auto as use": (
        "routing:\n  default: small\n  rules:\n"
        "    - {when: {code_fence: true}, use: auto}\n",
        "use must not be 'auto'",
    ),
}


def write_models(directory: Path, routing: str) -> Path:
    """
    Write a models file with two models and the given routing text.

    :param Path directory: Where to write `models.yaml`.
    :param str routing: Text appended after the models.
    :returns: The file path.
    :rtype: Path
    """
    path = directory / "models.yaml"
    path.write_text(MODELS + routing)
    return path


def test_no_routing_block_means_no_policy(tmp_path: Path) -> None:
    """
    A file without `routing:` has no policy.

    :param Path tmp_path: A scratch folder.
    :returns: Nothing. Passes when the result is None.
    :rtype: None
    """
    assert read_route_policy(write_models(tmp_path, "")) is None


def test_the_registry_accepts_a_file_with_a_routing_block(
    tmp_path: Path,
) -> None:
    """
    The model registry does not reject the new top-level key.

    :param Path tmp_path: A scratch folder.
    :returns: Nothing. Passes when both models are still listed.
    :rtype: None
    """
    registry = YamlModelRegistry(write_models(tmp_path, FULL_ROUTING))
    assert [spec.alias for spec in registry.list()] == ["small", "big"]


def test_a_full_block_builds_the_policy(tmp_path: Path) -> None:
    """
    Default, sticky and the rules, in order, become a RoutePolicy.

    :param Path tmp_path: A scratch folder.
    :returns: Nothing. Passes when the policy equals the expected one.
    :rtype: None
    """
    policy = read_route_policy(write_models(tmp_path, FULL_ROUTING))
    assert policy == RoutePolicy(
        default="small",
        sticky=True,
        rules=(
            RouteRule(6000, None, None, "big", hard=True),
            RouteRule(None, None, True, "big"),
            RouteRule(None, 400, None, "small"),
        ),
    )


def test_a_phrase_list_builds_a_rule(tmp_path: Path) -> None:
    """
    `prompt_contains` becomes a tuple of phrases, with other conditions.

    :param Path tmp_path: A scratch folder.
    :returns: ``None``; a pass means the rule carries the phrases in order.
    :rtype: None
    """
    block = (
        "routing:\n  default: small\n  rules:\n"
        "    - {when: {prompt_contains: [at least, exactly],"
        " prompt_chars_over: 50}, use: big}\n"
    )
    policy = read_route_policy(write_models(tmp_path, block))
    assert policy is not None
    assert policy.rules == (
        RouteRule(
            50, None, None, "big", prompt_contains=("at least", "exactly")
        ),
    )


def test_has_tools_builds_a_rule_for_true_and_false(tmp_path: Path) -> None:
    """
    `has_tools` keeps both values, so false is a condition too.

    :param Path tmp_path: A scratch folder.
    :returns: ``None``; a pass means the two rules carry True and False.
    :rtype: None
    """
    block = (
        "routing:\n  default: small\n  rules:\n"
        "    - {when: {has_tools: true}, use: big}\n"
        "    - {when: {has_tools: false}, use: small}\n"
    )
    policy = read_route_policy(write_models(tmp_path, block))
    assert policy is not None
    assert [rule.has_tools for rule in policy.rules] == [True, False]


def test_sticky_and_rules_are_optional(tmp_path: Path) -> None:
    """
    Only `default` is required; sticky is False and rules are empty.

    :param Path tmp_path: A scratch folder.
    :returns: Nothing. Passes when the defaults are applied.
    :rtype: None
    """
    policy = read_route_policy(
        write_models(tmp_path, "routing:\n  default: big\n")
    )
    assert policy == RoutePolicy(default="big", sticky=False, rules=())


@pytest.mark.parametrize(("routing", "message"), BAD_BLOCKS.values())
def test_a_bad_block_is_a_config_error(
    tmp_path: Path, routing: str, message: str
) -> None:
    """
    Each kind of mistake raises ConfigError with a short plain message.

    :param Path tmp_path: A scratch folder.
    :param str routing: The routing text under test.
    :param str message: Text the error must contain.
    :returns: Nothing. Passes when ConfigError names the file and message.
    :rtype: None
    """
    path = write_models(tmp_path, routing)
    with pytest.raises(ConfigError) as caught:
        read_route_policy(path)
    assert str(path) in str(caught.value)
    assert message in str(caught.value)


def test_a_bad_model_entry_error_names_the_models_file(
    tmp_path: Path,
) -> None:
    """
    A mistake in the models list is reported with the file path.

    :param Path tmp_path: A scratch folder.
    :returns: Nothing. Passes when ConfigError names the file.
    :rtype: None
    """
    path = tmp_path / "models.yaml"
    path.write_text(
        "models:\n  - {alias: small, roles: [chat]}\n"
        "routing:\n  default: small\n"
    )
    with pytest.raises(ConfigError) as caught:
        read_route_policy(path)
    assert str(path) in str(caught.value)
