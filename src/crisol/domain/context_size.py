"""The context size the server really allocates (spike S5, S7).

llama-server rounds the `--ctx-size` it is given up to a multiple of 256,
so memory estimates and reload checks use the rounded size.

The file is ordered constants, then functions.
"""

CONTEXT_PADDING = 256
CONTEXT_FLAGS = ("--ctx-size", "-c")


def padded_context(size: int) -> int:
    """
    Round a context size up the way llama-server allocates it.

    :param int size: The size asked for with `--ctx-size`.
    :returns: The size rounded up to a multiple of 256.
    :rtype: int
    """
    return -(-size // CONTEXT_PADDING) * CONTEXT_PADDING
