"""The model id separator is defined once, in the domain."""

from crisol.application import model_names
from crisol.domain import model_ids, models
from crisol.entrypoints.cli import bench_models, completion

CONSUMERS = (model_names, bench_models, completion)


def test_separator_is_defined_only_in_model_ids() -> None:
    """
    Check that no module keeps its own separator constant.

    :returns: None; a pass means the consumers import the one
        ``ID_SEPARATOR`` and ``models`` defines no copy.
    :rtype: None
    """
    assert not hasattr(models, "PRESET_SEPARATOR")
    for module in CONSUMERS:
        assert module.ID_SEPARATOR is model_ids.ID_SEPARATOR
        assert not hasattr(module, "PRESET_SEPARATOR")
