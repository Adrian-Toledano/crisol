"""Shell environment text for any OpenAI-compatible client.

A pure function: the base URL, the default model id and the model ids in,
a text a shell can `source` out. No I/O.

The file is ordered constants, then functions.
"""

import shlex

KEY_PLACEHOLDER = "unused"


def env_text(
    base_url: str, default_model: str, model_ids: tuple[str, ...]
) -> str:
    """
    Build the `export` lines and the model list as comments.

    :param str base_url: The server root, ending in `/v1`.
    :param str default_model: The model id for `OPENAI_MODEL`.
    :param tuple[str, ...] model_ids: The ids to list as comments.
    :returns: The text, ending in one newline. Every value is quoted for
        a POSIX shell. The endpoint needs no key, so the key is
        `KEY_PLACEHOLDER`.
    :rtype: str
    """
    pairs = (
        ("OPENAI_BASE_URL", base_url),
        ("OPENAI_API_KEY", KEY_PLACEHOLDER),
        ("OPENAI_MODEL", default_model),
    )
    lines = [f"export {name}={shlex.quote(value)}" for name, value in pairs]
    lines.append("# Models served:")
    lines.extend(f"#   {model_id}" for model_id in model_ids)
    return "\n".join(lines) + "\n"
