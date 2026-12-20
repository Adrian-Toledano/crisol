"""Tests for the run store: runs.csv header and rows.

The file is ordered constants, then tests.
"""

from crisol.application.tuning.store import run_columns
from tests.unit.application.tuning.store_support import CTX, make_experiment


def test_header_holds_hash_factors_and_responses() -> None:
    """
    The header is derived from the experiment, so it is the schema.

    :returns: None. A pass means the hash column, a column per factor and
        a column per response are present, in file order.
    :rtype: None
    """
    columns = run_columns(make_experiment())

    assert columns[0] == "experiment_hash"
    assert columns.index("factor_ctx") < columns.index("factor_kv_type")
    assert "response_gen_tps" in columns
    assert "response_vram_used_mb" in columns


def test_header_changes_with_the_factors() -> None:
    """
    Another set of factors gives another header.

    :returns: None. A pass means the two headers differ.
    :rtype: None
    """
    other = make_experiment(factors=(CTX,))

    assert run_columns(other) != run_columns(make_experiment())
