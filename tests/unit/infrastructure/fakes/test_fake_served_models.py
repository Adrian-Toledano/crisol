"""Tests for FakeServedModels."""

import httpx
import pytest
import respx

from crisol.domain.errors import ProviderUnavailable
from crisol.domain.models import ServedModel
from crisol.infrastructure.fakes.served_models import FakeServedModels
from crisol.infrastructure.llamaswap.served_models import read_served_models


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


@respx.mock
def test_the_fake_has_the_shape_of_the_real_reader() -> None:
    """
    Read one entry with the real reader and with the fake.

    :returns: None. A pass means both return a list of equal `ServedModel`
        values, so the fake cannot drift from the reader.
    :rtype: None
    """
    url = "http://stub.test:8080/v1/models"
    entry = {
        "id": "m",
        "capabilities": {"function_calling": True},
        "context_length": 4096,
    }
    respx.get(url).respond(json={"data": [entry]})
    with httpx.Client(trust_env=False) as client:
        real = read_served_models("http://stub.test:8080", client)
    fake = FakeServedModels(
        [ServedModel("m", frozenset({"function_calling"}), 4096)]
    )
    assert type(real) is type(fake())
    assert real == fake()
