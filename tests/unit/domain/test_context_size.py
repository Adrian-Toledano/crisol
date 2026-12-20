"""Tests for the context size llama-server allocates.

The file is ordered constants, then tests.
"""

import pytest

from crisol.domain.context_size import padded_context

ROUNDING = (
    (0, 0),
    (1, 256),
    (255, 256),
    (256, 256),
    (257, 512),
    (2896, 3072),
    (4096, 4096),
)


@pytest.mark.parametrize(("asked", "allocated"), ROUNDING)
def test_the_context_rounds_up_to_a_multiple_of_256(
    asked: int, allocated: int
) -> None:
    """
    Specify the padding rule of the server (spike S5, S7).

    :param int asked: The size passed with `--ctx-size`.
    :param int allocated: The size the server allocates.
    :returns: None when a pass means a multiple stays and any other size
        goes up to the next multiple.
    :rtype: None
    """
    assert padded_context(asked) == allocated
