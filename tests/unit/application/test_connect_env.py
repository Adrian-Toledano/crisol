"""Tests for the shell environment text of `crisol connect env`.

A pure function: values in, text out. No registry and no I/O.

The file is ordered constants, functions, then tests.
"""

import shlex

from crisol.application.connect_env import KEY_PLACEHOLDER, env_text

URL = "http://127.0.0.1:8080/v1"
DEFAULT = "qwen3-8b-q4_k_m"
IDS = (DEFAULT, "qwen3-8b-q4_k_m:long")


def exports(text: str) -> dict[str, str]:
    """
    Read the `export NAME=value` lines the way a shell does.

    :param str text: The text under test.
    :returns: Variable name to unquoted value.
    :rtype: dict[str, str]
    """
    found: dict[str, str] = {}
    for line in text.splitlines():
        if line.startswith("export "):
            name, _, value = line.removeprefix("export ").partition("=")
            found[name] = shlex.split(value)[0]
    return found


def test_exports_url_key_placeholder_and_default_model() -> None:
    """
    The three variables a client needs are exported.

    :returns: None. A pass means the shell reads back the URL, the
        placeholder and the default id.
    :rtype: None
    """
    values = exports(env_text(URL, DEFAULT, IDS))
    assert values == {
        "OPENAI_BASE_URL": URL,
        "OPENAI_API_KEY": KEY_PLACEHOLDER,
        "OPENAI_MODEL": DEFAULT,
    }


def test_lists_every_model_id_as_a_comment() -> None:
    """
    Each id appears on a comment line, so sourcing ignores it.

    :returns: None. A pass means one `# id` line per id.
    :rtype: None
    """
    lines = env_text(URL, DEFAULT, IDS).splitlines()
    for model_id in IDS:
        assert f"#   {model_id}" in lines


def test_quotes_values_for_a_shell() -> None:
    """
    A value with a space or a quote survives a shell read.

    :returns: None. A pass means the value reads back unchanged.
    :rtype: None
    """
    odd = "http://host/v1?a=b c'd"
    assert exports(env_text(odd, DEFAULT, IDS))["OPENAI_BASE_URL"] == odd


def test_ends_with_a_newline() -> None:
    """
    The text ends with one newline.

    :returns: None. A pass means it ends with exactly one.
    :rtype: None
    """
    text = env_text(URL, DEFAULT, IDS)
    assert text.endswith("\n")
    assert not text.endswith("\n\n")


def test_exact_text_for_a_fixed_input() -> None:
    """
    The whole text is pinned: placeholder, header and line order.

    :returns: None. A pass means the text equals the golden string.
    :rtype: None
    """
    expected = (
        "export OPENAI_BASE_URL=http://127.0.0.1:8080/v1\n"
        "export OPENAI_API_KEY=unused\n"
        "export OPENAI_MODEL=qwen3-8b-q4_k_m\n"
        "# Models served:\n"
        "#   qwen3-8b-q4_k_m\n"
        "#   qwen3-8b-q4_k_m:long\n"
    )
    assert env_text(URL, DEFAULT, IDS) == expected
