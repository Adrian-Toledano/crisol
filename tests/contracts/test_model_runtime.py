"""Contract tests for the ModelRuntime port (plan section 3, Since 0.2).

Each test states one invariant from the port docstring and runs against every
implementation in `RUNTIME_FACTORIES`.

The file is ordered constants, then tests.
"""

import pytest

from crisol.domain.errors import ModelNotFound, ProviderUnavailable
from tests.contracts.runtime_harness import RuntimeHarness

pytestmark = pytest.mark.contract

FAILING_CALLS = ("available", "running", "unload_all")


def test_reachable_runtime_reports_true(
    runtime_harness: RuntimeHarness,
) -> None:
    """
    A runtime whose engine answers is reachable.

    :param RuntimeHarness runtime_harness: The implementation under test.
    :returns: Nothing. Passes when is_reachable() is True.
    :rtype: None
    """
    assert runtime_harness.runtime.is_reachable() is True


def test_unreachable_runtime_reports_false_and_never_raises(
    runtime_harness: RuntimeHarness,
) -> None:
    """
    is_reachable() answers False when the engine is down, never raising.

    :param RuntimeHarness runtime_harness: The implementation under test.
    :returns: Nothing. Passes when is_reachable() is False.
    :rtype: None
    """
    assert runtime_harness.make_unreachable().is_reachable() is False


def test_available_lists_the_known_models(
    runtime_harness: RuntimeHarness,
) -> None:
    """
    available() contains the running model and the idle one.

    :param RuntimeHarness runtime_harness: The implementation under test.
    :returns: Nothing. Passes when both ids are listed.
    :rtype: None
    """
    available = runtime_harness.runtime.available()
    assert runtime_harness.loaded_model in available
    assert runtime_harness.idle_model in available


def test_running_is_a_subset_of_available(
    runtime_harness: RuntimeHarness,
) -> None:
    """
    Every running model is also available, and the loaded one is running.

    :param RuntimeHarness runtime_harness: The implementation under test.
    :returns: Nothing. Passes when the running ids are within available().
    :rtype: None
    """
    runtime = runtime_harness.runtime
    running_ids = [model.id for model in runtime.running()]
    assert runtime_harness.loaded_model in running_ids
    assert set(running_ids) <= set(runtime.available())


def test_unload_stops_the_model_and_is_idempotent(
    runtime_harness: RuntimeHarness,
) -> None:
    """
    Unloading a model twice is fine, and it is no longer running.

    :param RuntimeHarness runtime_harness: The implementation under test.
    :returns: Nothing. Passes when the second unload does not raise and
        running() no longer lists the model.
    :rtype: None
    """
    runtime = runtime_harness.runtime
    runtime.unload(runtime_harness.loaded_model)
    runtime.unload(runtime_harness.loaded_model)
    running_ids = [model.id for model in runtime.running()]
    assert runtime_harness.loaded_model not in running_ids


def test_unload_of_an_idle_model_is_a_no_op(
    runtime_harness: RuntimeHarness,
) -> None:
    """
    Unloading a known model that is not running does not raise and
    leaves the running models as they were.

    :param RuntimeHarness runtime_harness: The implementation under test.
    :returns: Nothing. Passes when the call returns normally and running()
        lists the same models before and after.
    :rtype: None
    """
    runtime = runtime_harness.runtime
    before = [model.id for model in runtime.running()]
    runtime.unload(runtime_harness.idle_model)
    assert [model.id for model in runtime.running()] == before


def test_unload_of_an_unknown_model_raises_model_not_found(
    runtime_harness: RuntimeHarness,
) -> None:
    """
    An id the engine does not know is an error, as for LLMProvider.

    :param RuntimeHarness runtime_harness: The implementation under test.
    :returns: Nothing. Passes when ModelNotFound names the id.
    :rtype: None
    """
    with pytest.raises(ModelNotFound) as caught:
        runtime_harness.runtime.unload(runtime_harness.unknown_model)
    assert caught.value.model == runtime_harness.unknown_model


def test_unload_all_empties_running_and_is_idempotent(
    runtime_harness: RuntimeHarness,
) -> None:
    """
    After unload_all(), nothing runs, and doing it again is fine.

    :param RuntimeHarness runtime_harness: The implementation under test.
    :returns: Nothing. Passes when running() is [] after two calls.
    :rtype: None
    """
    runtime = runtime_harness.runtime
    runtime.unload_all()
    runtime.unload_all()
    assert runtime.running() == []


@pytest.mark.parametrize("call", FAILING_CALLS)
def test_unreachable_engine_raises_provider_unavailable(
    runtime_harness: RuntimeHarness, call: str
) -> None:
    """
    Methods other than is_reachable() raise the domain error, not httpx's.

    :param RuntimeHarness runtime_harness: The implementation under test.
    :param str call: The method name, from the parametrize table.
    :returns: Nothing. Passes when ProviderUnavailable is raised.
    :rtype: None
    """
    runtime = runtime_harness.make_unreachable()
    with pytest.raises(ProviderUnavailable):
        getattr(runtime, call)()


def test_unload_on_an_unreachable_engine_raises_provider_unavailable(
    runtime_harness: RuntimeHarness,
) -> None:
    """
    unload(id) on a dead engine raises ProviderUnavailable.

    :param RuntimeHarness runtime_harness: The implementation under test.
    :returns: Nothing. Passes when ProviderUnavailable is raised.
    :rtype: None
    """
    runtime = runtime_harness.make_unreachable()
    with pytest.raises(ProviderUnavailable):
        runtime.unload(runtime_harness.loaded_model)


def test_available_and_running_return_copies(
    runtime_harness: RuntimeHarness,
) -> None:
    """
    Changing a returned list does not change what the runtime reports.

    :param RuntimeHarness runtime_harness: The implementation under test.
    :returns: Nothing. Passes when a second call is unaffected by edits to
        the first result.
    :rtype: None
    """
    runtime = runtime_harness.runtime
    runtime.available().clear()
    runtime.running().clear()
    assert runtime_harness.loaded_model in runtime.available()
    assert [m.id for m in runtime.running()] == [runtime_harness.loaded_model]


@pytest.mark.parametrize("model_id", ["", "   "])
def test_unload_of_a_blank_id_raises_model_not_found(
    runtime_harness: RuntimeHarness, model_id: str
) -> None:
    """
    A blank id names no model, so it is ModelNotFound.

    :param RuntimeHarness runtime_harness: The implementation under test.
    :param str model_id: The blank id, from the parametrize table.
    :returns: Nothing. Passes when ModelNotFound is raised.
    :rtype: None
    """
    with pytest.raises(ModelNotFound):
        runtime_harness.runtime.unload(model_id)
