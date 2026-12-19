"""Tests for FakeServedModels."""

import pytest

from crisol.domain.errors import ProviderUnavailable
from crisol.domain.models import ServedModel
from crisol.infrastructure.fakes.served_models import FakeServedModels


def test_returns_the_entries_given() -> None:
    """
    Call the fake as the checks will.

    :returns: None. A pass means a copy of the entries comes back.
    :rtype: None
    """
    entry = ServedModel("m", frozenset(), None)
    fake = FakeServedModels([entry])
    assert fake() == [entry]
    assert fake() is not fake()


def test_down_fake_raises_provider_unavailable() -> None:
    """
    Play a server that is down.

    :returns: None. A pass means the call raises ProviderUnavailable.
    :rtype: None
    """
    with pytest.raises(ProviderUnavailable):
        FakeServedModels(reachable=False)()


def test_blank_id_is_rejected() -> None:
    """
    Reject a ServedModel with a blank id.

    :returns: None. A pass means ValueError is raised.
    :rtype: None
    """
    with pytest.raises(ValueError, match="id"):
        ServedModel(" ", frozenset(), None)
